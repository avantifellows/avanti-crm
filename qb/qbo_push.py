#!/usr/bin/env python3
"""Push the AF USA giving ledger into QuickBooks Online via the REST API.

Phase 1 of the live sync (see the internal CRM-QBO-SYNC doc, not in this repo): the donor-attributed gifts
become QBO SalesReceipts. Bottom-up and idempotent — safe to re-run; it queries before
it creates, so nothing duplicates. Reuses build_import.py's CRM→QBO mapping (the single
source of truth for income-account + restriction).

Object layers (see the internal QBO-API-DEEP-DIVE doc, not in this repo):
  Accounts (income 4010–4050 + Undeposited Funds) → Items (one per income account) →
  Classes (Unrestricted/Restricted) → Customers (donors) → SalesReceipts (gifts).

Auth: a token bundle JSON {client_id, client_secret, realm_id, refresh_token, env}.
The refresh token rotates on every use, so we persist it back after each refresh.

Usage:
  python3 qb/qbo_push.py --token <path> --setup            # accounts + classes + items
  python3 qb/qbo_push.py --token <path> --customers        # upsert donors
  python3 qb/qbo_push.py --token <path> --receipts [--limit N]
  python3 qb/qbo_push.py --token <path> --reconcile        # income-by-account vs CRM
  python3 qb/qbo_push.py --token <path> --all
Default DB = data/local/crm.sqlite (refresh with ./pull_snapshot.sh).
"""
import argparse, base64, json, sqlite3, sys, time
from pathlib import Path
import requests

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "qb"))
import build_import as bi   # reuse income_account(), build_restriction_map(), GIVING_TAGS

MINOR = "75"
DONATION_ITEMS = {           # income account (name as it'll be in QBO) -> Item name
    "4010 Foundation & Institutional Grants": "Donation - Foundation/Institutional",
    "4020 Individual Contributions":          "Donation - Individual",
    "4030 Corporate Contributions":           "Donation - Corporate",
    "4040 Online Giving":                     "Donation - Online Giving",
    "4050 Matching Gifts":                    "Donation - Workplace Match",
}
INCOME_ACCT_TYPE = {  # AcctNum -> (AccountType, AccountSubType) for the income accounts we post to
    "4010": ("Income", "OtherPrimaryIncome"), "4020": ("Income", "OtherPrimaryIncome"),
    "4030": ("Income", "OtherPrimaryIncome"), "4040": ("Income", "OtherPrimaryIncome"),
    "4050": ("Income", "OtherPrimaryIncome"),
}


class QBO:
    def __init__(self, token_path):
        self.tp = Path(token_path)
        self.tok = json.loads(self.tp.read_text())
        self.base = ("https://sandbox-quickbooks.api.intuit.com" if self.tok.get("env") == "sandbox"
                     else "https://quickbooks.api.intuit.com") + f"/v3/company/{self.tok['realm_id']}"
        self.at = self._refresh()

    def _refresh(self):
        r = requests.post("https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer",
                          headers={"Authorization": "Basic " + base64.b64encode(
                              f"{self.tok['client_id']}:{self.tok['client_secret']}".encode()).decode(),
                              "Accept": "application/json"},
                          data={"grant_type": "refresh_token", "refresh_token": self.tok["refresh_token"]})
        r.raise_for_status()
        t = r.json()
        if t.get("refresh_token") and t["refresh_token"] != self.tok["refresh_token"]:
            self.tok["refresh_token"] = t["refresh_token"]
            self.tp.write_text(json.dumps(self.tok, indent=1))
        return t["access_token"]

    def _hdr(self):
        return {"Authorization": f"Bearer {self.at}", "Accept": "application/json",
                "Content-Type": "application/json"}

    def query(self, q):
        r = requests.get(f"{self.base}/query", headers=self._hdr(),
                         params={"query": q, "minorversion": MINOR})
        r.raise_for_status()
        return r.json().get("QueryResponse", {})

    def create(self, entity, body):
        r = requests.post(f"{self.base}/{entity.lower()}", headers=self._hdr(),
                          params={"minorversion": MINOR}, json=body)
        if r.status_code >= 400:
            raise RuntimeError(f"{entity} create failed {r.status_code}: {r.text[:300]}")
        return r.json().get(entity)

    def query_all(self, entity, fields="*"):
        """Page through ALL rows of an entity (QBO caps MAXRESULTS at 1000). Essential
        once the company has >1000 of something — otherwise idempotency goes blind."""
        out, pos = [], 1
        while True:
            q = f"SELECT {fields} FROM {entity} STARTPOSITION {pos} MAXRESULTS 1000"
            chunk = self.query(q).get(entity, [])
            out += chunk
            if len(chunk) < 1000:
                return out
            pos += 1000

    def batch(self, items):
        out = []
        for i in range(0, len(items), 30):                       # ≤30 ops per batch call
            chunk = items[i:i + 30]
            r = requests.post(f"{self.base}/batch", headers=self._hdr(),
                              params={"minorversion": MINOR},
                              json={"BatchItemRequest": chunk})
            r.raise_for_status()
            out += r.json().get("BatchItemResponse", [])
            time.sleep(0.3)
        return out


def ensure_accounts(q):
    have = {a.get("AcctNum"): a for a in q.query("SELECT * FROM Account").get("Account", [])}
    ids = {}
    for num, (atype, sub) in INCOME_ACCT_TYPE.items():
        name = next(n for n in DONATION_ITEMS if n.startswith(num))
        if num in have:
            ids[num] = have[num]["Id"]; print(f"  account {num} exists")
        else:
            a = q.create("Account", {"Name": name, "AcctNum": num, "AccountType": atype, "AccountSubType": sub})
            ids[num] = a["Id"]; print(f"  + account {name}")
    # Deposit giving straight to the operating bank for that ERA, not Undeposited Funds
    # (else every receipt piles up in UF and the bank never shows inflows). The operating
    # account changed over time: pre-2021 the old QBO books used acct 1005; 2021+ is 1001
    # (FRB-2194 / Chase). Both are created by the GL loaders. Map by gift date in
    # post_receipts. Fall back to Undeposited Funds only if neither bank exists yet.
    banks = {a.get("AcctNum"): a["Id"] for a in q.query("SELECT * FROM Account WHERE AccountType='Bank'").get("Account", [])}
    uf = next((a for a in q.query("SELECT * FROM Account WHERE AccountSubType='UndepositedFunds'").get("Account", [])), None)
    ids["BANK_PRE2021"] = banks.get("1005") or banks.get("1001") or (uf and uf["Id"])
    ids["BANK_2021PLUS"] = banks.get("1001") or banks.get("1005") or (uf and uf["Id"])
    return ids


def ensure_classes(q):
    have = {c["Name"]: c["Id"] for c in q.query("SELECT * FROM Class").get("Class", [])}
    ids = {}
    for nm in ("Unrestricted", "Restricted"):
        ids[nm] = have.get(nm) or q.create("Class", {"Name": nm})["Id"]
        print(f"  class {nm} {'exists' if nm in have else '+created'}")
    return ids


def ensure_items(q, acct_ids):
    have = {i["Name"]: i["Id"] for i in q.query("SELECT * FROM Item").get("Item", [])}
    ids = {}
    for acct_name, item_name in DONATION_ITEMS.items():
        num = acct_name[:4]
        if item_name in have:
            ids[acct_name] = have[item_name]; print(f"  item '{item_name}' exists")
        else:
            it = q.create("Item", {"Name": item_name, "Type": "Service",
                                   "IncomeAccountRef": {"value": acct_ids[num]}})
            ids[acct_name] = it["Id"]; print(f"  + item {item_name}")
    return ids


def _giving_rows(db):
    c = sqlite3.connect(db); cur = c.cursor()
    restr = bi.build_restriction_map(cur)
    # Rule: a gift not mapped to a donor account in the CRM posts to "Anonymous" in QBO
    # (ignore any raw bank-ref text in account_name/donor_name). Null those out when
    # there's no account_id so the `accname or dn or "Anonymous"` fallback applies.
    rows = cur.execute(f"""
        SELECT d.donation_id, a.type,
               CASE WHEN COALESCE(d.account_id,'')='' THEN NULL ELSE d.account_name END,
               CASE WHEN COALESCE(d.account_id,'')='' THEN NULL ELSE d.donor_name END,
               d.tag_type, d.platform, d.date, d.amount_usd, d.donor_email
        FROM donations d LEFT JOIN accounts a ON a.account_id=d.account_id
        WHERE d.entity='AF USA' AND d.tag_type IN {bi.GIVING_TAGS} AND d.amount_usd>0
        ORDER BY d.date""").fetchall()
    # account_id is NOT required: a couple of real bank credits are giving without an
    # attributed donor (e.g. a UBS wire, a "Remote Online Deposit"). The GL/FSS counts
    # them as income, so QBO must too — they post under a generic Unidentified Donor.
    return rows, restr


def _esc(s):
    return s.replace("'", "\\'")


def upsert_customers(q, db):
    rows, _ = _giving_rows(db)
    names = []
    for _, at, accname, dn, tag, *_r in rows:
        nm = (accname or dn or "Anonymous").strip()
        if nm not in names: names.append(nm)
    have = {c["DisplayName"]: c["Id"] for c in q.query_all("Customer", "Id, DisplayName")}

    def find(dn):  # an existing Customer by exact DisplayName (active or not)
        hit = q.query(f"SELECT * FROM Customer WHERE DisplayName = '{_esc(dn)}'").get("Customer", [])
        return hit[0]["Id"] if hit else None

    def mk(dn):    # create, or reuse if the name already exists as a Customer
        try:
            return q.create("Customer", {"DisplayName": dn})["Id"], True
        except RuntimeError as e:
            if "6240" not in str(e):
                raise
            cid = find(dn)
            return (cid, False) if cid else (None, False)

    made = 0
    for nm in names:
        bare, suf = nm[:100], nm[:90] + " (Donor)"
        if nm in have:                       # already mapped this exact name
            continue
        if suf in have:                       # created earlier under the disambiguated name
            have[nm] = have[suf]; continue
        cid, created = mk(bare)               # try the bare name (reuse a Customer if it exists)
        if cid is None:                        # bare name owned by a Vendor/Employee → use the (Donor) form
            cid, created = mk(suf)
            if cid is None:                    # suffixed already exists too → reuse it
                cid = find(suf)
            have[suf] = cid
        have[nm] = cid; made += created
    print(f"customers: {len(names)} donors, {made} created, {len(names)-made} existed")
    return have


def post_receipts(q, db, item_ids, class_ids, acct_ids, cust, limit=None):
    rows, restr = _giving_rows(db)
    # already-posted donation_ids (idempotency via PrivateNote)
    posted = set()
    sr = q.query("SELECT PrivateNote FROM SalesReceipt MAXRESULTS 1000").get("SalesReceipt", [])
    for s in sr:
        pn = s.get("PrivateNote", "")
        if pn: posted.add(pn.strip())
    todo = [r for r in rows if r[0] not in posted]
    if limit: todo = todo[:limit]
    items = []
    for did, at, accname, dn, tag, plat, date, amt, em in todo:
        cstn = (accname or dn or "Anonymous").strip()
        inc = bi.income_account(tag, at, plat)
        cls = restr.get(cstn, "Unrestricted")
        bank = acct_ids["BANK_PRE2021"] if str(date)[:10] < "2021-01-01" else acct_ids["BANK_2021PLUS"]
        items.append({"bId": did, "operation": "create", "SalesReceipt": {
            "CustomerRef": {"value": cust[cstn]},
            "TxnDate": str(date)[:10],
            "PrivateNote": did,
            "ClassRef": {"value": class_ids[cls]},
            **({"DepositToAccountRef": {"value": bank}} if bank else {}),
            "Line": [{"DetailType": "SalesItemLineDetail", "Amount": round(float(amt), 2),
                      "SalesItemLineDetail": {"ItemRef": {"value": item_ids[inc]}}}]}})
    print(f"receipts: {len(rows)} giving, {len(posted)} already posted, posting {len(items)}…")
    res = q.batch(items)
    ok = sum(1 for r in res if "SalesReceipt" in r)
    err = [(r.get("bId"), r.get("Fault", {})) for r in res if "Fault" in r]
    print(f"  posted {ok}, errors {len(err)}")
    for bid, f in err[:10]:
        print("   ERR", bid, json.dumps(f)[:200])
    return ok


def reconcile(q, db):
    # QBO income by account vs CRM build_import totals
    print("\n=== reconcile: QBO SalesReceipt totals vs CRM ===")
    sr = q.query("SELECT * FROM SalesReceipt MAXRESULTS 1000").get("SalesReceipt", [])
    qbo_total = sum(float(s.get("TotalAmt", 0)) for s in sr)
    rows, _ = _giving_rows(db)
    crm_total = sum(float(r[7]) for r in rows)
    print(f"  QBO sales receipts: {len(sr)} = ${qbo_total:,.2f}")
    print(f"  CRM giving ledger : {len(rows)} = ${crm_total:,.2f}")
    print(f"  diff: ${qbo_total-crm_total:,.2f}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--db", default=str(REPO / "data/local/crm.sqlite"))
    ap.add_argument("--setup", action="store_true")
    ap.add_argument("--customers", action="store_true")
    ap.add_argument("--receipts", action="store_true")
    ap.add_argument("--reconcile", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    q = QBO(a.token)
    if a.setup or a.all:
        print("setup:"); acct = ensure_accounts(q); cls = ensure_classes(q); item = ensure_items(q, acct)
    if a.customers or a.all:
        upsert_customers(q, a.db)
    if a.receipts or a.all:
        acct = ensure_accounts(q); cls = ensure_classes(q); item = ensure_items(q, acct)
        cust = upsert_customers(q, a.db)
        post_receipts(q, a.db, item, cls, acct, cust, limit=a.limit)
    if a.reconcile or a.all:
        reconcile(q, a.db)


if __name__ == "__main__":
    main()
