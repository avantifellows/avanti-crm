#!/usr/bin/env python3
"""Post reconstructed journal entries from a year's accountant GL into QuickBooks Online.

Pairs with gl_to_je.py (parse + reconstruct) and qbo_push.py (the QBO REST client).
Giving is excluded here (it loads donor-level via qbo_push SalesReceipts). For the
non-giving side this:
  1. ensures the accountant's chart of accounts exists in QBO (type inferred by the
     leading account-number digit),
  2. posts each reconstructed cash/operating transaction as a balanced JournalEntry
     (idempotent on DocNumber = a stable hash of the group),
  3. posts ONE "<year> accrual true-up" JE that books each account's residual
     (GL net − replayed net) so every non-giving account ties to the GL exactly —
     this absorbs the month-end accrual/adjusting entries per the TB.

Usage: python3 qb/qbo_je.py --token <path> --gl <gl.xlsx> --year 2024 [--limit N]
"""
import argparse, collections, hashlib, re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gl_to_je as G
from qbo_push import QBO, MINOR   # reuse the OAuth/REST client

# QBO AccountType (+ a safe SubType) by leading digit / known codes.
def acct_type(acct):
    code = acct.split("·")[0].strip().split()[0] if acct else ""
    d = code[:1]
    if code[:3] == "100":   # 1000-1009 = the bank/cash accounts (1000 Bank, 1001 FRB/Chase,
        return ("Bank", "Checking")   # 1002 Brex, 1003 Stripe, 1005 old operating) — by number, not name
    if "1100" in code: return ("Accounts Receivable", "AccountsReceivable")
    if d == "1" and code[:2] in ("16",): return ("Fixed Asset", "MachineryAndEquipment")
    if d == "1": return ("Other Current Asset", "OtherCurrentAssets")
    if "2000" in code: return ("Accounts Payable", "AccountsPayable")
    if "2101" in code or "Credit Card" in acct: return ("Credit Card", "CreditCard")
    if d == "2": return ("Other Current Liability", "OtherCurrentLiabilities")
    if d == "3": return ("Equity", "OpeningBalanceEquity")
    if d == "4": return ("Income", "OtherPrimaryIncome")
    return ("Expense", "OtherMiscellaneousServiceCost")


def split_acct(acct):
    """Split a GL account label into (code, name), robust to BOTH separators the GLs use:
    '1005 · Business Economy Chk' (quarterly GLs) and '1005 Business Economy Chk' (old QBO
    export — space, no middot). A leading run of digits is the account number; the rest is
    the name. Without this, the space-separated form keeps the number in the name and sets
    no AcctNum, so the same account is created twice (number-in-name vs clean+AcctNum) and
    never dedupes across runs."""
    m = re.match(r"\s*(\d+)\s*(?:·\s*)?(.*)$", acct)
    if m:
        return m.group(1), (m.group(2).strip() or m.group(1))
    return "", acct.strip()


def ensure_accounts(q, accts):
    have = {a.get("AcctNum"): a["Id"] for a in q.query_all("Account") if a.get("AcctNum")}
    have_name = {a["Name"]: a["Id"] for a in q.query_all("Account")}
    ids = {}
    for acct in sorted(accts):
        code, nm = split_acct(acct)
        nm = nm.replace(":", " - ").replace("\t", " ").strip() or code   # QBO bans colons/tabs in names
        if code in have:
            ids[acct] = have[code]; continue
        if nm in have_name:
            ids[acct] = have_name[nm]; continue
        at, sub = acct_type(acct)
        body = {"Name": nm[:100], "AccountType": at, "AccountSubType": sub}
        if code and code.isdigit(): body["AcctNum"] = code
        try:
            ids[acct] = q.create("Account", body)["Id"]; print(f"  + account {code} {nm[:30]} [{at}]")
        except RuntimeError as e:
            if "6240" in str(e):   # name/number exists → reuse by name
                hit = q.query(f"SELECT * FROM Account WHERE Name = '{nm[:90].replace(chr(39),chr(92)+chr(39))}'").get("Account", [])
                ids[acct] = hit[0]["Id"] if hit else None
            elif "6000" in str(e) or "detail type" in str(e):
                # "only one account of this detail type" (e.g. several equity/net-asset
                # accounts). Reuse any existing account of the same AccountType.
                same = q.query(f"SELECT * FROM Account WHERE AccountType = '{at}'").get("Account", [])
                ids[acct] = same[0]["Id"] if same else None
                print(f"  ~ account {code} {nm[:24]} reused existing [{at}]")
            else:
                raise
    return ids


def docnum(year, key, ls):
    sig = f"{year}|{key}|" + "|".join(f"{x['account']}:{x['debit']}:{x['credit']}" for x in ls)
    return "GL" + hashlib.sha1(sig.encode()).hexdigest()[:8].upper()


def is_ap(acct):
    return "2000" in (acct.split("·")[0] if "·" in acct else acct)


def ensure_vendors(q, names):
    have = {v["DisplayName"]: v["Id"] for v in q.query_all("Vendor")}
    def vquery(dn):
        hit = q.query(f"SELECT * FROM Vendor WHERE DisplayName = '{dn.replace(chr(39), chr(39)+chr(39))}'").get("Vendor", [])
        return hit[0]["Id"] if hit else None
    for nm in names:
        if not nm or nm in have:
            continue
        for cand in (nm[:100], nm[:88] + " (Vendor)"):   # bare name, then a vendor-disambiguated name
            vid = have.get(cand) or vquery(cand)
            if vid:
                have[nm] = vid; break
            try:
                have[nm] = q.create("Vendor", {"DisplayName": cand})["Id"]; break
            except RuntimeError as e:
                if "6240" not in str(e):
                    raise
                # name taken (by a Customer/other) → re-query, else try the next candidate
                vid = vquery(cand)
                if vid:
                    have[nm] = vid; break
    return have


def je_body(acct_ids, key, ls, vendors=None):
    vendors = vendors or {}
    lines = []
    for x in ls:
        amt = x["debit"] - x["credit"]
        if abs(amt) < 0.005:
            continue
        det = {"PostingType": "Debit" if amt > 0 else "Credit",
               "AccountRef": {"value": acct_ids[x["account"]]}}
        if is_ap(x["account"]):   # QBO requires a vendor Entity on AP lines
            vid = vendors.get(x["name"]) or vendors.get("__generic__")
            if vid:
                det["Entity"] = {"Type": "Vendor", "EntityRef": {"value": vid}}
        lines.append({"DetailType": "JournalEntryLineDetail", "Amount": round(abs(amt), 2),
                      "Description": (x["name"] or x["memo"] or "")[:100],
                      "JournalEntryLineDetail": det})
    return {"DocNumber": docnum(key[0][:4] if key else "", str(key), ls)[:21],
            "TxnDate": ls[0]["date"], "PrivateNote": f"GL replay {ls[0]['date']} {ls[0]['type']}",
            "Line": lines}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--token", required=True)
    ap.add_argument("--gl", action="append", required=True, help="GL xlsx (repeatable; legs deduped)")
    ap.add_argument("--year", required=True, help="label for the true-up / DocNumbers")
    ap.add_argument("--from", dest="dfrom"); ap.add_argument("--to", dest="dto")
    ap.add_argument("--limit", type=int)
    a = ap.parse_args()
    dfrom = a.dfrom or f"{a.year}-01-01"; dto = a.dto or f"{a.year}-12-31"
    # concatenate the GL files, keep only legs in [from,to], dedupe identical legs
    # (trailing GLs overlap; an identical leg in two files is the same transaction)
    seen, legs = set(), []
    for path in a.gl:
        for l in G.parse(path):
            if not (dfrom <= l["date"] <= dto):
                continue
            sig = (l["date"], l["type"], l["name"], l["account"], l["split"], l["debit"], l["credit"])
            if sig in seen:
                continue
            seen.add(sig); legs.append(l)
    ng, bal, unbal = G.reconstruct(legs)
    print(f"{a.year}: {len(legs)} legs | non-giving {len(ng)} | balanced JEs {len(bal)} | unbalanced groups {len(unbal)}")

    q = QBO(a.token)
    accts = {x["account"] for _, ls, _, _ in bal for x in ls}
    # residual accounts (true-up) also need to exist
    je_net = collections.defaultdict(float); gl_net = collections.defaultdict(float)
    for _, ls, _, _ in bal:
        for x in ls: je_net[x["account"]] += x["debit"] - x["credit"]
    for l in ng: gl_net[l["account"]] += l["debit"] - l["credit"]
    resid = {acc: round(gl_net[acc] - je_net[acc], 2) for acc in gl_net if abs(gl_net[acc] - je_net[acc]) >= 0.01}
    accts |= set(resid)
    print(f"ensuring {len(accts)} accounts…")
    acct_ids = ensure_accounts(q, accts)
    # vendors for AP lines (QBO requires an Entity on Accounts-Payable JE lines)
    vnames = {x["name"] for _, ls, _, _ in bal for x in ls if is_ap(x["account"]) and x["name"]}
    vendors = ensure_vendors(q, vnames | {"AF USA Vendor"})
    vendors["__generic__"] = vendors.get("AF USA Vendor")
    print(f"ensured {len(vnames)} AP vendors")

    # already-posted (idempotency via DocNumber prefix GL*)
    posted = {j.get("DocNumber") for j in q.query_all("JournalEntry", "DocNumber") if j.get("DocNumber")}
    items = []
    for key, ls, _, _ in bal:
        body = je_body(acct_ids, key, ls, vendors)
        if not body["Line"] or body["DocNumber"] in posted:   # all-zero legs or already posted
            continue
        items.append({"bId": body["DocNumber"], "operation": "create", "JournalEntry": body})
    if a.limit: items = items[:a.limit]
    print(f"posting {len(items)} transaction JEs ({len(posted)} already posted)…")
    res = q.batch(items)
    ok = sum(1 for r in res if "JournalEntry" in r)
    errs = [(r.get("bId"), r.get("Fault")) for r in res if "Fault" in r]
    print(f"  posted {ok}, errors {len(errs)}")
    for b, f in errs[:8]: print("   ERR", b, str(f)[:160])

    # true-up JE for the accrual residual (balanced via a dedicated equity plug account)
    if resid and not a.limit:
        tu_dn = f"GLTRUEUP{a.year}"
        if tu_dn not in posted:
            # reuse an existing equity account for the plug (QBO allows only one of each
            # equity subtype, so don't create a new one)
            eqs = q.query("SELECT * FROM Account WHERE AccountType='Equity'").get("Account", [])
            eq_id = next((e["Id"] for e in eqs if "Opening" in e["Name"]), None) or (eqs[0]["Id"] if eqs else None)
            r2 = {acc: round(v, 2) for acc, v in resid.items()}
            plug = -round(sum(r2.values()), 2)
            lines = []
            for acc, amt in r2.items():
                if abs(amt) < 0.005: continue
                det = {"PostingType": "Debit" if amt > 0 else "Credit", "AccountRef": {"value": acct_ids[acc]}}
                if is_ap(acc) and vendors.get("__generic__"):   # AP lines need a vendor Entity
                    det["Entity"] = {"Type": "Vendor", "EntityRef": {"value": vendors["__generic__"]}}
                lines.append({"DetailType": "JournalEntryLineDetail", "Amount": abs(amt),
                              "Description": f"{a.year} accrual/adjusting true-up to GL",
                              "JournalEntryLineDetail": det})
            if abs(plug) >= 0.005:
                lines.append({"DetailType": "JournalEntryLineDetail", "Amount": abs(plug),
                              "Description": f"{a.year} true-up plug → equity",
                              "JournalEntryLineDetail": {"PostingType": "Debit" if plug > 0 else "Credit",
                                                         "AccountRef": {"value": eq_id}}})
            q.create("JournalEntry", {"DocNumber": tu_dn, "TxnDate": f"{a.year}-12-31",
                                      "PrivateNote": f"{a.year} accrual true-up (TB)", "Line": lines})
            print(f"  + true-up JE {tu_dn}: {len(lines)} lines, plug ${plug:,.2f}")
        else:
            print(f"  true-up {tu_dn} already posted")


if __name__ == "__main__":
    main()
