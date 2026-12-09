#!/usr/bin/env python3
"""Apply the receipt renames in qb/receipt_renames.csv to the live Finance Drive.

Renaming changes only the file's display name; the Drive file ID is unchanged, so
any CRM receipt_link (which stores the file URL/ID) keeps working.

Reversible: every successful rename is logged old<->new to qb/receipt_rename_log.csv.
Re-run with `--revert` to restore the original names from that log. Idempotent: a file
already at its target name is skipped.

Usage:
  python3 qb/receipt_rename_apply.py --apply     # do the renames
  python3 qb/receipt_rename_apply.py --revert    # undo from the log
"""
import csv, sys
from pathlib import Path
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

REPO = Path(__file__).resolve().parent.parent
SA = REPO / "service_account.json"
PLAN = REPO / "qb/receipt_renames.csv"
LOG = REPO / "qb/receipt_rename_log.csv"
SCOPES = ["https://www.googleapis.com/auth/drive"]   # write scope for rename


def drive():
    creds = service_account.Credentials.from_service_account_file(str(SA), scopes=SCOPES)
    return build("drive", "v3", credentials=creds)


def current_name(d, fid):
    return d.files().get(fileId=fid, fields="name", supportsAllDrives=True).execute()["name"]


def rename(d, fid, new):
    d.files().update(fileId=fid, body={"name": new}, supportsAllDrives=True).execute()


def apply():
    d = drive()
    rows = list(csv.DictReader(open(PLAN)))
    done = []
    for i, r in enumerate(rows, 1):
        fid, old, new = r["file_id"], r["old_name"], r["new_name"]
        try:
            cur = current_name(d, fid)
            if cur == new:
                print(f"[{i}/{len(rows)}] skip (already named) {new}")
                continue
            rename(d, fid, new)
            done.append({"file_id": fid, "from": cur, "to": new})
            print(f"[{i}/{len(rows)}] {cur[:42]:42s} -> {new}")
        except HttpError as e:
            print(f"[{i}/{len(rows)}] ERR {fid}: {e}")
    with open(LOG, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file_id", "from", "to"])
        w.writeheader(); w.writerows(done)
    print(f"\nrenamed {len(done)} -> log {LOG}")


def revert():
    d = drive()
    rows = list(csv.DictReader(open(LOG)))
    for i, r in enumerate(rows, 1):
        try:
            rename(d, r["file_id"], r["from"])
            print(f"[{i}/{len(rows)}] {r['to'][:42]:42s} -> {r['from']}")
        except HttpError as e:
            print(f"[{i}/{len(rows)}] ERR {r['file_id']}: {e}")
    print(f"\nreverted {len(rows)} names")


if __name__ == "__main__":
    if "--revert" in sys.argv:
        revert()
    elif "--apply" in sys.argv:
        apply()
    else:
        sys.exit("pass --apply or --revert")
