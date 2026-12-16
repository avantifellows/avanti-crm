"""Import a Give Freely (via Our Change Foundation) payout CSV.

Give Freely is a browser-extension donor platform that pools small
contributions from web shoppers and pays charities via Our Change
Foundation. The Chase deposit shows as 'Orig CO Name:Ourchangefoundat'
~1-2 weeks after the Give Freely period close.

CSV columns: Amount, Currency, Donor, Date, Donor provided id
Each row is one payout (the donor column always reads 'Give Freely';
individual shoppers stay anonymous to the charity).

Mapping:
  donation_id   = "DON-GIVEFREELY-" + slug(date,amount)
  platform/ent  = Give-Freely / AF USA
  amount        = Amount
  date          = Date (UTC → ISO date)
  donor_name    = ""  (anonymous pool — actual web shoppers)
  account       = payout_account(): the org-config `givefreely_account_id` account, else
                  "Give Freely" (special account, mints if absent)
  legal_entity  = "Our Change Foundation"
  bank_ref      = "Our Change Foundation"
  source        = "csv:givefreely:<filename>"  → survives nightly re-ingest
  period_end    = Date  (the payout-close date; reconciler picks the next
                  Chase Ourchangefoundat deposit on/after this date)
  tag_type      = "Individual" (aggregated individual donations)
"""
from __future__ import annotations

import csv
import io
import os
import re
import sys
from datetime import datetime, timezone

import org_config
import webdb


GIVE_FREELY_ACCT_ID   = "ACC-GIVEFREELY"
GIVE_FREELY_ACCT_NAME = "Give Freely"


def _s(v): return "" if v is None else str(v).strip()


def _num(v):
    s = re.sub(r"[^\d.\-]", "", _s(v))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def _parse_date(s):
    s = _s(s)
    if not s:
        return "", ""
    # Give Freely uses '2026-04-28 20:09:20 UTC' or similar
    s_clean = re.sub(r"\s+UTC$", "", s)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ",
                "%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y"):
        try:
            d = datetime.strptime(s_clean.split(" UTC")[0], fmt)
            return d.strftime("%Y-%m-%d"), str(d.year)
        except ValueError:
            continue
    m = re.search(r"(20\d{2})", s)
    return ("", m.group(1)) if m else ("", "")


def _ensure_give_freely_account():
    """Idempotent: create ACC-GIVEFREELY if missing."""
    accts = {a["account_id"] for a in webdb.rows("accounts")}
    if GIVE_FREELY_ACCT_ID in accts:
        return
    with webdb._conn() as c:
        c.execute(
            "INSERT INTO accounts (account_id, account_name, type, "
            "fr_poc, board_poc, fc_nfc, engagement_level, domain, notes, "
            "created_by, created_at, discord_channel, summary, next_steps) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (GIVE_FREELY_ACCT_ID, GIVE_FREELY_ACCT_NAME, "Platform",
             "", "", "", "", "",
             "Give Freely browser-extension donor pool, paid via Our Change "
             "Foundation. Individual donors stay anonymous to the charity.",
             "givefreely", webdb.now_iso(), "", "", ""))


def payout_account() -> tuple[str, str]:
    """(account_id, account_name) that Give Freely payouts are credited to: the account named
    by the org-config key `givefreely_account_id`, else the built-in Give Freely account.
    The bank feed (stripe_fc_import) uses it too, so a payout lands on the same donor
    whichever way it arrives. A configured account that doesn't exist raises LookupError."""
    aid = _s(org_config.get("givefreely_account_id", "")) or GIVE_FREELY_ACCT_ID
    if aid == GIVE_FREELY_ACCT_ID:
        _ensure_give_freely_account()
    acct = webdb.one("accounts", "account_id", aid)
    if not acct:
        raise LookupError(f"org config givefreely_account_id: no account {aid}")
    return aid, _s(acct.get("account_name"))


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    out = []
    for r in reader:
        amt = _num(r.get("Amount"))
        if amt <= 0:
            continue
        date_iso, year = _parse_date(r.get("Date"))
        out.append({
            "amount": amt,
            "currency": _s(r.get("Currency")) or "USD",
            "donor_provided_id": _s(r.get("Donor provided id")),
            "date": date_iso, "year": year,
        })
    return out


def import_csv(text: str, filename: str = "", skip_reconcile: bool = False) -> dict:
    parsed = parse_csv(text)
    src = f"csv:givefreely:{filename}" if filename else "csv:givefreely"
    src_tab = f"Give Freely {filename}" if filename else "Give Freely CSV"
    now = webdb.now_iso()
    acct_id, acct_name = payout_account()
    from donations_ingest import persist_import
    rows = []
    for i, r in enumerate(parsed, start=2):
        # Stable id from date + cents — re-uploads with same data dedupe.
        rid = f"DON-GIVEFREELY-{r['date'].replace('-','')}-{int(round(r['amount']*100)):010d}"
        rows.append({
            "donation_id": rid, "platform": "Give-Freely", "entity": "AF USA",
            "date": r["date"], "year": r["year"],
            "currency": r["currency"],
            "amount": r["amount"],
            "amount_usd": r["amount"] if r["currency"] == "USD" else 0.0,
            "donor_name": "",
            "donor_email": "", "donor_phone": "",
            "company": "",
            "bank_ref": "Our Change Foundation",
            "payment_method": "Give Freely",
            "account_name": acct_name,
            "account_id": acct_id,
            "legal_entity": "Our Change Foundation",
            "tag_type": "Individual",
            "match_amount": 0.0, "fees": 0.0, "net_amount": r["amount"],
            "source_link": "",
            "source_tab": src_tab, "source_row": i, "poc": "",
            "notes": "Give Freely browser-extension pool"
                     + (f" · ext_id={r['donor_provided_id']}" if r['donor_provided_id'] else ""),
            "ingested_at": now,
            "source": src,
            "period_end": r["date"],
        })
    return persist_import(src, rows, skip_reconcile=skip_reconcile, rows_in_csv=len(parsed))


if __name__ == "__main__":
    skip = "--skip-reconcile" in sys.argv
    paths = [a for a in sys.argv[1:] if not a.startswith("--")]
    for p in paths:
        with open(p) as f:
            print(p, "→", import_csv(f.read(), os.path.basename(p),
                                      skip_reconcile=skip))
