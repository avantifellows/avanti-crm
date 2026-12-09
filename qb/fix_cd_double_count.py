#!/usr/bin/env python3
"""Fix the CD double-count introduced by the Chase bank feed (Q2 2026).

THE PROBLEM
-----------
Connecting the Chase feed auto-created 3 new CD accounts (Bank type) and booked each
one's balance as an "Opening Balance from Bank" **Deposit against Opening Balance Equity**
(2026-06-26). That:
  1. duplicates the CD money already carried in the loaded `1006 Chase CD` (1,160,107.37,
     the accountant's Q1 position), and
  2. injects it as phantom equity instead of recording it as a TRANSFER out of Chase
     checking — so checking (1001) was never reduced.
Net: assets and equity overstated by the CD total.

THE FIX
-------
The 3 feed CDs are the *current real* CD holdings. So:
  A. Delete the 3 opening-balance Deposits (they wrongly credit Opening Balance Equity).
  B. Post ONE balanced reclassification JE ("CDROLL2026") that funds the 3 real CDs from
     the accounts the money actually came from:
        Debit  CD 4 MONTHS   664,445.87
        Debit  CD 6 MONTHS   500,000.00
        Debit  CD 60-89 DAYS 352,300.33   (= 1,516,746.20 total)
        Credit 1006 Chase CD 1,160,107.37 (the old CD rolled into the new ones → 1006 to 0)
        Credit 1001 Chase    356,638.83   (the incremental funding that left checking)
This removes the double-count, kills the phantom equity, and reduces checking by the
amount that actually moved to CDs. 1006 nets to 0.

ASSUMPTION (confirm with the bank reality before --apply):
  the 3 new CDs = the matured 1006 CD ($1,160,107.37) re-invested, PLUS $356,638.83 of
  fresh funding from Chase checking. If the split differs, adjust CREDITS below.

Small leftover renewal accounts 1352 ($6,911.93) and 1354 ($638.04) are NOT touched here
— flagged for review.

Usage:
    python3 qb/fix_cd_double_count.py              # dry run (default) — prints the plan
    python3 qb/fix_cd_double_count.py --apply      # execute against live QBO
"""
import sys, argparse
sys.path.insert(0, "qb")
from qbo_push import QBO
import requests

MINOR = "75"

# The 3 opening-balance Deposits to delete (Id, SyncToken as read; re-read live before delete)
OPENING_DEPOSITS = ["2", "3", "4"]

# Reclassification JE: (AcctNum-or-Name, debit, credit)
JE_DOC = "CDROLL2026"
DEBITS = [
    ("CD 4 MONTHS (2706) - 1",   664445.87),
    ("CD 6 MONTHS (6242) - 1",   500000.00),
    ("CD 60-89 DAYS (0559) - 1", 352300.33),
]
CREDITS = [
    ("1006", 1160107.37),   # Chase CD (loaded) → rolled out to 0
    ("1001",  356638.83),   # Chase checking → incremental CD funding
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="execute (default: dry run)")
    a = ap.parse_args()
    import os
    q = QBO(os.path.expanduser("~/qb_prod_token.json"))

    accts = q.query_all("Account", "Id,Name,AcctNum")
    by_num  = {x.get("AcctNum"): x for x in accts if x.get("AcctNum")}
    by_name = {x["Name"]: x for x in accts}
    def resolve(key):
        return (by_num.get(key) or by_name.get(key))["Id"]

    tot_d = round(sum(d for _, d in DEBITS), 2)
    tot_c = round(sum(c for _, c in CREDITS), 2)
    assert abs(tot_d - tot_c) < 0.01, f"JE unbalanced: {tot_d} vs {tot_c}"

    print(f"{'DRY RUN' if not a.apply else 'APPLY'} — CD double-count fix\n")
    print("A. delete opening-balance deposits:")
    for did in OPENING_DEPOSITS:
        d = q.query(f"SELECT * FROM Deposit WHERE Id = '{did}'").get("Deposit", [])
        if not d:
            print(f"   Deposit {did}: not found (already deleted?)")
            continue
        d = d[0]
        print(f"   Deposit {did} amt={d.get('TotalAmt')} → {d.get('DepositToAccountRef',{}).get('name')}")
        if a.apply:
            r = requests.post(f"{q.base}/deposit", headers=q._hdr(),
                              params={"operation": "delete", "minorversion": MINOR},
                              json={"Id": d["Id"], "SyncToken": d["SyncToken"]})
            print(f"      deleted: {r.status_code}")

    print(f"\nB. post reclassification JE {JE_DOC} (balanced {tot_d:,.2f}):")
    lines = []
    for key, amt in DEBITS:
        print(f"   Debit  {key:26} {amt:>14,.2f}")
        lines.append({"DetailType": "JournalEntryLineDetail", "Amount": round(amt, 2),
                      "Description": "CD reclass — real balance from bank feed",
                      "JournalEntryLineDetail": {"PostingType": "Debit",
                                                 "AccountRef": {"value": resolve(key)}}})
    for key, amt in CREDITS:
        nm = by_num.get(key, {}).get("Name", key)
        print(f"   Credit {nm:26} {amt:>14,.2f}")
        lines.append({"DetailType": "JournalEntryLineDetail", "Amount": round(amt, 2),
                      "Description": "CD reclass — source of CD funding",
                      "JournalEntryLineDetail": {"PostingType": "Credit",
                                                 "AccountRef": {"value": resolve(key)}}})
    if a.apply:
        # idempotent: skip if the JE already exists
        exists = [j for j in q.query_all("JournalEntry", "Id,DocNumber")
                  if j.get("DocNumber") == JE_DOC]
        if exists:
            print(f"   {JE_DOC} already posted — skipping")
        else:
            body = {"DocNumber": JE_DOC, "TxnDate": "2026-06-26",
                    "PrivateNote": "Reclass CD opening-balances (feed) as transfers; kill phantom equity",
                    "Line": lines}
            r = q.create("JournalEntry", body)
            print(f"   posted JE Id={r.get('Id')}")

    # C. Correct the accrued-interest source. The bank shows only the 3 CDs (all issued 2026), so the
    # old CDs 1352/1354 matured and their accrued interest ($6,911.93 + $638.04) rolled into the new
    # CD principals. CDROLL2026 sourced the CDs from 1006 + $356,638.83 checking, ignoring 1352/1354 —
    # over-crediting checking by exactly $7,549.97. This zeroes 1352/1354 and gives checking that back,
    # so the true fresh-from-checking funding is $349,088.86.
    INT_DOC = "CDINT2026"
    INT_DEBITS  = [("1001", 7549.97)]                    # give back the checking over-credit
    INT_CREDITS = [("1352", 6911.93), ("1354", 638.04)]  # matured CD accrued interest → 0
    itd = round(sum(x for _, x in INT_DEBITS), 2)
    itc = round(sum(x for _, x in INT_CREDITS), 2)
    assert abs(itd - itc) < 0.01, f"CDINT unbalanced: {itd} vs {itc}"
    print(f"\nC. post accrued-interest correction JE {INT_DOC} (balanced {itd:,.2f}):")
    ilines = []
    for key, amt in INT_DEBITS:
        nm = by_num.get(key, {}).get("Name", key)
        print(f"   Debit  {nm:26} {amt:>14,.2f}")
        ilines.append({"DetailType": "JournalEntryLineDetail", "Amount": round(amt, 2),
                       "Description": "CD accrued-interest rolled into new CDs, not fresh checking",
                       "JournalEntryLineDetail": {"PostingType": "Debit",
                                                  "AccountRef": {"value": resolve(key)}}})
    for key, amt in INT_CREDITS:
        nm = by_num.get(key, {}).get("Name", key)
        print(f"   Credit {nm:26} {amt:>14,.2f}")
        ilines.append({"DetailType": "JournalEntryLineDetail", "Amount": round(amt, 2),
                       "Description": "matured CD accrued interest → 0",
                       "JournalEntryLineDetail": {"PostingType": "Credit",
                                                  "AccountRef": {"value": resolve(key)}}})
    if a.apply:
        exists = [j for j in q.query_all("JournalEntry", "Id,DocNumber")
                  if j.get("DocNumber") == INT_DOC]
        if exists:
            print(f"   {INT_DOC} already posted — skipping")
        else:
            body = {"DocNumber": INT_DOC, "TxnDate": "2026-06-26",
                    "PrivateNote": "Zero matured-CD accrued interest (1352/1354); correct CDROLL2026 checking over-credit",
                    "Line": ilines}
            r = q.create("JournalEntry", body)
            print(f"   posted JE Id={r.get('Id')}")

    print("\nDone." if a.apply else "\n(dry run — re-run with --apply to execute)")


if __name__ == "__main__":
    main()
