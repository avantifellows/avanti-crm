#!/usr/bin/env python3
"""Apply REVIEWED donor-file type changes from a CSV.

For decisions a human approved that the deterministic classifier cannot reach. Reading the
descriptions of all 488 agreement rows produced 75 retypes, and only 8 of them are reproducible
by phrase rules — "Organization Information Form for Equivalency Determinations" is Due
Diligence, and no keyword gets you there. Those verdicts are data, not logic.

Writes `type_section` only, and logs the changelog action **reviewed-backfill**, which
`donor_file_classify._human_edited_ids` treats as an approved human decision — so the next
reclassify pass leaves these rows alone. That protection is the whole point: an earlier
backfill logged an unlisted action and had 8 of its 20 decisions reverted six hours later.

CSV needs `file_id` and `new_type`; any other columns are ignored. Rows whose stored type
already matches are skipped, so re-running is a no-op.

  ./venv/bin/python donor_file_retype.py --csv reviewed.csv           # dry run
  ./venv/bin/python donor_file_retype.py --csv reviewed.csv --apply
"""
from __future__ import annotations

import argparse
import csv
import sys

import webdb

ACTION = "reviewed-backfill"


def plan(rows: list[dict], valid: set[str]) -> tuple[list[dict], list[str]]:
    changes, errors = [], []
    for r in rows:
        fid = (r.get("file_id") or "").strip()
        new = (r.get("new_type") or "").strip()
        if not fid or not new:
            continue
        cur = webdb.one("donor_files", "file_id", fid)
        if not cur:
            errors.append(f"{fid}: not in donor_files")
            continue
        if new not in valid:
            errors.append(f"{fid}: {new!r} is not in the donor_file_type list")
            continue
        old = (cur.get("type_section") or "").strip()
        if old == new:
            continue
        changes.append({"file_id": fid, "name": cur.get("name") or "",
                        "donor": cur.get("donor") or "", "old": old, "new": new})
    return changes, errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--csv", required=True)
    ap.add_argument("--apply", action="store_true")
    import org_config   # acting user for the changelog: org config `cli_user`
    ap.add_argument("--user", default=org_config.get("cli_user", "cli") or "cli")
    a = ap.parse_args()

    webdb.ensure_schema()
    import list_admin
    valid = {o["value"] for o in list_admin.options("donor_file_type")}
    if not valid:
        print("REFUSING — the donor_file_type list is empty; deploy before backfilling.")
        return 2

    with open(a.csv, newline="", encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    changes, errors = plan(rows, valid)

    if errors:
        print(f"REFUSING — {len(errors)} bad rows:")
        for e in errors[:20]:
            print("   " + e)
        return 2

    print(f"input rows   : {len(rows)}")
    print(f"type changes : {len(changes)}")
    for c in changes:
        print(f"   {c['donor'][:22]:<22} {c['name'][:42]:<42} {c['old'] or '(blank)'} -> {c['new']}")

    if not a.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0

    for c in changes:
        webdb.update_fields("donor_files", "file_id", c["file_id"], {"type_section": c["new"]})
        webdb.log("donor_files", c["file_id"], ACTION,
                  f"type_section: {c['old'] or '(blank)'} -> {c['new']}", a.user)
    print(f"\napplied {len(changes)} type changes (protected as {ACTION})")
    print(f"parquet snapshot refreshed ({webdb.export_donor_files_to_parquet(push=True)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
