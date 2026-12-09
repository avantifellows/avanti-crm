#!/usr/bin/env python3
"""Undo the Jul-2026 CRM → Mailchimp bulk import.

Why: push_all_contacts created 2,784 members on the Master audience carrying only
FNAME (and a partial LNAME). Organization / City / Country were mostly blank and the
two POC merge fields were never mapped at all, so comms cannot segment any of them.
Cleaner to remove the cohort and re-import once the core fields are populated.

What it does: ARCHIVES every member tagged 'CRM Import Jul 2026' on the Master
audience. Archive (DELETE /lists/{id}/members/{hash}) removes them from the audience
and drops the billable count, but keeps the contact in Mailchimp's archive and leaves
the address re-importable. It is NOT the permanent delete
(POST /members/{hash}/actions/delete-permanent) — that one is irreversible AND
permanently blocks the address from ever being re-added, which would sabotage the
clean re-import. This script never calls it.

Safety rails:
  * dry-run by default; --apply required to write.
  * SKIPS any member who has picked up a tag beyond 'CRM Import Jul 2026' /
    'All Contacts' — a real segment means comms has since curated them by hand.
  * SKIPS anyone not 'subscribed' (an unsubscribe/clean is a suppression record and
    stays put, so we can never re-mail someone who opted out).
  * Dumps every member's full payload to a restore file BEFORE archiving, so the
    cohort can be rebuilt field-for-field.
  * Resumable: re-running skips whatever is already gone.

Usage:
    ./venv/bin/python scripts/undo_mailchimp_import.py            # dry run
    ./venv/bin/python scripts/undo_mailchimp_import.py --apply
"""
from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mailchimp_api as mc  # noqa: E402

KEEP_TAGS = {mc.IMPORT_TAG, mc.ALL_CONTACTS_TAG}


def collect(key: str) -> tuple[list[dict], list[dict], list[dict]]:
    """(to_archive, spared_curated, spared_suppressed) for the import cohort."""
    archive, curated, suppressed = [], [], []
    for m in mc.iter_members(
            mc.MASTER_AUDIENCE, key=key,
            fields="members.email_address,members.id,members.status,members.tags,"
                   "members.merge_fields,members.timestamp_opt,members.last_changed,"
                   "total_items"):
        tags = {t["name"] for t in m.get("tags", [])}
        if mc.IMPORT_TAG not in tags:
            continue
        if tags - KEEP_TAGS:
            curated.append(m)
        elif m.get("status") != "subscribed":
            suppressed.append(m)
        else:
            archive.append(m)
    return archive, curated, suppressed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="actually archive (default: dry run)")
    ap.add_argument("--restore-file", default="mailchimp_import_undo_restore.json")
    ap.add_argument("--limit", type=int, default=None, help="cap writes (smoke test)")
    args = ap.parse_args()

    key = mc._load_key()
    archive, curated, suppressed = collect(key)
    print(f"cohort tagged {mc.IMPORT_TAG!r}: "
          f"{len(archive) + len(curated) + len(suppressed)}")
    print(f"  to archive          : {len(archive)}")
    print(f"  spared (curated)    : {len(curated)}")
    for m in curated:
        print(f"      {m['email_address']}  "
              f"{sorted({t['name'] for t in m['tags']} - KEEP_TAGS)}")
    print(f"  spared (suppressed) : {len(suppressed)}")

    if not args.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0

    with open(args.restore_file, "w") as f:
        json.dump(archive, f, indent=1)
    print(f"\nrestore dump → {args.restore_file} ({len(archive)} members)")

    done = failed = 0
    errs: list[str] = []
    for m in (archive[:args.limit] if args.limit else archive):
        email = m["email_address"]
        try:
            # DELETE = archive. Deliberately not the delete-permanent action.
            mc._req("DELETE", f"/lists/{mc.MASTER_AUDIENCE}/members/"
                              f"{mc.subscriber_hash(email)}", key=key)
            done += 1
            if done % 200 == 0:
                print(f"  archived {done}…")
        except Exception as e:  # noqa: BLE001
            failed += 1
            if len(errs) < 10:
                errs.append(f"{email}: {str(e)[:140]}")
    print(f"\narchived {done}, failed {failed}")
    for e in errs:
        print("  ERR", e)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
