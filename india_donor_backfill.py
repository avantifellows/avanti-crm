#!/usr/bin/env python3
"""One-shot: give AF India its receipt history.

WHY. The CRM has never held AF India giving. Of the 24 largest India donors that already
have accounts -- the large corporate, foundation and bilateral funders -- not one had a single AF India donation row on
2026-08-31. All the money sat in `grants`, which are commitments, not receipts. So the
"Giving to date" figure (donations-only, server._giving_maps) read zero for every India
donor, and the Giving page's historical view was wrong by crores in BOTH directions:
FY22 understated by 7.91 cr, FY21 overstated by 1.41 cr.

WHAT. Inserts one donation row per donor per audited fiscal year, from the AF India
AUDITED financials -- cash that demonstrably arrived, not commitments. Mints the 24 donor
accounts that did not exist.

The receipts come from `india_donors_by_year.csv` in avanti-overview-document, the file
donor_ledger.py reads into `audited_receipt_inr`. NOT from audited_project_grant_balances.csv,
which is unspent balances and movements -- a different thing that would give wrong answers.

DELIBERATELY EXCLUDED, each for a checked reason:
  * Avanti Fellows USA -- the intra-group transfer is ALREADY logged, as USD Bank-Wire rows
    with source='afusa_india_transfer' covering FY24-FY27. Adding INR rows double-counts.
  * The audited aggregate lines -- "<a named company> and other corporate project grants"
    (7.41 cr), "Other corporate project-grant donors" (2.85 cr), "Other small general
    donors", "Other non-corporate retail/general donors". These are balancing buckets in
    the audit, not donors. An account for them would be a fiction.
  * "Multiple Donations during Launch in Mumbai" -- an unnamed FY11 aggregate.

The worklist CSV is deliberately NOT in git: it carries individual donor names against
amounts, which is PII. Keep it outside the repo and pass it with --csv.

Idempotent. Every donation_id is a pure function of (donor, FY, amount), so a re-run
inserts nothing. Writes mirror saveRecord defaults (blank TEXT, never 0) and emit one
changelog row per insert.

  ./venv/bin/python india_donor_backfill.py --csv worklist.csv              # dry run
  ./venv/bin/python india_donor_backfill.py --csv worklist.csv --apply
"""
from __future__ import annotations

import argparse
import csv
import os
import re
import sqlite3
import sys

import webdb

ACTION = "india-donor-backfill"
SOURCE = "audited_india_backfill"

def slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", s or "").upper()[:22]


def mint_account_id(name: str, kind: str, taken: set) -> str:
    base = ("ACC-IND-" if kind == "Individual" else "ACC-") + slug(name)
    aid, n = base, 1
    while aid in taken:
        n += 1
        aid = f"{base}-{n}"
    return aid


def _fy_end(iso: str) -> int:
    """Indian FY end year of a date: 2026-07-06 → 2027, 2027-03-31 → 2027. 0 if unparseable."""
    try:
        y, m = int(iso[:4]), int(iso[5:7])
    except ValueError:
        return 0
    return y + 1 if m >= 4 else y


def donation_id(donor: str, fy: str, amount: int, seq: int) -> str:
    """Stable and unique. `seq` disambiguates genuinely separate receipts of the SAME
    amount from the SAME donor in the SAME year -- one donor had two of Rs 50,00,000 in
    FY20, and without this the second silently vanished (caught in dry run)."""
    base = f"DON-AUDIND-{fy}-{slug(donor)}-{amount}"
    return base if seq == 1 else f"{base}-{seq}"


def plan(rows: list[dict]) -> tuple[list[dict], list[dict], list[str]]:
    """(new accounts, new donations, blocking errors)."""
    errors: list[str] = []
    accounts = {a["account_id"]: a for a in webdb.rows("accounts")}
    by_name = {(a.get("account_name") or "").strip().lower(): a["account_id"]
               for a in accounts.values()}
    all_don = webdb.rows("donations")
    have_don = {d["donation_id"] for d in all_don}
    # (account_id, FY end year) already covered by per-gift 80G receipts (india_80g_receipts.py).
    # The audited total for that year is the same money, so it is skipped, never added on top.
    receipted = {(d.get("account_id"), _fy_end(d.get("date") or "")) for d in all_don
                 if d.get("platform") == "80G Receipts" and d.get("account_id")}
    taken = set(accounts)
    now = webdb.now_iso()

    new_accounts: dict[str, dict] = {}
    new_donations: list[dict] = []
    resolved: dict[str, str] = {}          # mint_name -> account_id
    seen_key: dict[tuple, int] = {}        # (donor, fy, amount) -> times seen

    for r in rows:
        name, kind = r["mint_name"].strip(), r["acct_type"].strip()
        given = (r.get("account_id") or "").strip()
        if given:
            if given not in accounts:
                errors.append(f"{name}: account_id {given} is not in the CRM")
                continue
            aid = given
        elif name in resolved:
            aid = resolved[name]
        elif name.lower() in by_name:
            aid = by_name[name.lower()]    # appeared since the worklist was built
        else:
            aid = mint_account_id(name, kind, taken)
            taken.add(aid)
            new_accounts[aid] = {
                "account_id": aid, "account_name": name, "type": kind,
                "fr_poc": "", "board_poc": "", "fc_nfc": "", "engagement_level": "",
                "domain": "", "created_by": ACTION, "created_at": now,
                "discord_channel": "", "summary": "", "next_steps": "", "archived": "",
                "notes": f"Backfilled from the AF India audited financials "
                         f"({r['source_file']}). Audited donor name: {r['audited_name']}.",
            }
        resolved[name] = aid

        amount = int(r["amount_inr"])
        key = (name, r["fy"], amount)
        seen_key[key] = seen_key.get(key, 0) + 1
        did = donation_id(name, r["fy"], amount, seen_key[key])
        if did in have_don:
            continue                        # already applied
        if (aid, _fy_end(r["date"])) in receipted:
            continue                        # that year is already in, gift by gift
        corpus = (r.get("is_corpus") or "").strip()
        note = (f"Audited AF India receipt, {r['fy']}. Audited donor name: "
                f"{r['audited_name']}. Source: {r['source_file']}.")
        if corpus:
            note += (" CORPUS donation - the audit excludes this from I&E donation income; "
                     "do not sum it into ordinary giving without saying so.")
        new_donations.append({
            "donation_id": did, "account_id": aid, "account_name": name,
            "donor_name": r["audited_name"], "date": r["date"], "year": r["fy"],
            "currency": "INR", "amount": float(amount), "amount_usd": "",
            "entity": "AF India", "legal_entity": "AF India",
            "tag_type": "Individual" if kind == "Individual" else "Institution",
            "platform": "Audited-Financials", "source": SOURCE,
            "notes": note, "ingested_at": now, "tagged_by": ACTION, "tagged_at": now,
            "contact_id": "", "bank_deposit_id": "", "parent_donation_id": "",
            "donor_email": "", "donor_phone": "", "company": "", "bank_ref": "",
            "payment_method": "", "poc": "", "receipt_no": "", "receipt_link": "",
            "receipt_sent_at": "",
        })
        have_don.add(did)

    return list(new_accounts.values()), new_donations, errors


def _changelog(c, ts, table, row_id, field, old, new):
    c.execute('INSERT INTO changelog (ts,"user",table_name,row_id,action,field,old,new) '
              "VALUES (?,?,?,?,?,?,?,?)", (ts, "system", table, row_id, ACTION, field, old, new))


def apply(accts, dons) -> None:
    bak = webdb.DB_PATH + ".pre-indiabackfill"
    if not os.path.exists(bak):
        b = sqlite3.connect(webdb.DB_PATH)
        b.execute(f"VACUUM INTO '{bak}'")
        b.close()
        print(f"  backup → {bak}")
    ts = webdb.now_iso()
    for a in accts:
        webdb.insert("accounts", a)
    for d in dons:
        webdb.insert("donations", d)
    with webdb._conn() as conn:
        for a in accts:
            _changelog(conn, ts, "accounts", a["account_id"], "account_name", "", a["account_name"])
        for d in dons:
            _changelog(conn, ts, "donations", d["donation_id"], "amount", "", str(d["amount"]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    with open(a.csv, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    accts, dons, errors = plan(rows)

    if errors:
        print("BLOCKING — nothing written:")
        for e in errors:
            print("  " + e)
        sys.exit(1)

    total = sum(d["amount"] for d in dons)
    print(f"accounts to create : {len(accts)}")
    print(f"donations to insert: {len(dons)}   ₹{total:,.0f}  ({total/1e7:,.2f} cr)")
    if not a.apply:
        print("\n-- new accounts --")
        for x in sorted(accts, key=lambda z: z["account_name"]):
            print(f"  {x['account_id']:<32} {x['type']:<12} {x['account_name']}")
        print("\nDry run. Nothing written. Pass --apply to write.")
        return
    apply(accts, dons)
    print("applied.")


if __name__ == "__main__":
    main()
