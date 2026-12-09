#!/usr/bin/env python3
"""Re-import every Benevity disbursement already in the DB through the fixed
importer, applying both corrections to existing data:

  1. Match-only rows (employer match disbursed separately) reclassified from
     'Individual' -> 'Workplace-Match', still on the individual's account.
  2. Benevity fees expensed on the donation leg (net = gross - fees), Stripe-style.

Manual tags (tag_source manual_*/alias_*) are preserved; auto-matched rows are
re-derived deterministically. Idempotent.

Source CSVs are read from the repo folders. Each DB disbursement (source
'csv:<ID>') is matched to a CSV whose header Disbursement ID == ID and
re-imported once with skip_reconcile; the reconciler + contact backfill run once
at the end.

Usage:
    python scripts/reimport_benevity.py            # dry run — list what it would do
    python scripts/reimport_benevity.py --apply    # execute

Run against whatever AVANTI_SQLITE_PATH points at. PROD: confirm audit numbers
against prod first (local != prod).
"""
from __future__ import annotations

import glob
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CSV_DIRS = ["Benevity USA Reports", "Benevity India"]


def _csv_by_disbursement():
    """Map disbursement_id -> CSV path by reading each file's header."""
    import benevity_csv_import
    out = {}
    for d in CSV_DIRS:
        for path in sorted(glob.glob(os.path.join(d, "*.csv"))):
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
                did = benevity_csv_import.parse_csv(text).get("disbursement_id", "")
            except Exception:
                continue
            if did and did not in out:
                out[did] = path
    return out


def main(apply: bool) -> int:
    import benevity_csv_import
    import webdb

    db_disb = sorted({(d.get("source") or "")[4:]
                      for d in webdb.rows("donations")
                      if (d.get("source") or "").startswith("csv:")})
    csv_map = _csv_by_disbursement()

    have = [x for x in db_disb if x in csv_map]
    missing = [x for x in db_disb if x not in csv_map]
    print(f"{len(db_disb)} Benevity disbursements in DB; "
          f"{len(have)} have a source CSV, {len(missing)} do not.")
    if missing:
        print("  no CSV (skipped):", ", ".join(missing))

    if not apply:
        print("\nDRY RUN — would re-import:")
        for did in have:
            print(f"  {did}  <-  {csv_map[did]}")
        print("\nRe-run with --apply to execute.")
        return 0

    total = 0
    for did in have:
        text = open(csv_map[did], encoding="utf-8", errors="replace").read()
        res = benevity_csv_import.import_csv(text, filename=os.path.basename(csv_map[did]),
                                             skip_reconcile=True)
        total += res.get("rows_inserted", 0)
        print(f"  {did}: {res.get('rows_inserted', 0)} rows")
    print(f"\nRe-imported {total} rows across {len(have)} disbursements.")

    # Reconcile + backfill once over the whole table.
    from donations_ingest import reconcile_bank_deposits
    all_rows = webdb.rows("donations")
    rec = reconcile_bank_deposits(all_rows)
    with webdb._conn() as c:
        for r in all_rows:
            c.execute("UPDATE donations SET bank_deposit_id=?, tag_type=? WHERE donation_id=?",
                      (r.get("bank_deposit_id"), r.get("tag_type"), r["donation_id"]))
    webdb.backfill_contact_ids(source_like="csv:")
    print(f"Reconciled: {rec.get('reconciled', rec)}")
    return 0


if __name__ == "__main__":
    sys.exit(main("--apply" in sys.argv[1:]))
