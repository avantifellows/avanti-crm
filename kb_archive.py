"""One-shot: retire the donor knowledge base (KB) without losing what it held (Dec 2026).

The KB page, its gate and its donor report are gone from the app. This script does the data side,
and does it through the app's own write paths, never raw SQL:

  1. **Merge.** Each account's KB summary (`donor_kb.facts`) becomes a note on that account,
     written with `server.addNote`, the path the Notes box uses. The note is change-logged, shows in
     the account's Notes, and the AI account summary reads it on its next run. An account that
     already carries the marker note is skipped, so a second run adds nothing.
  2. **Close the gate's tasks.** Open "KB cleanup: …" tasks are closed as Not needed, with a note,
     through `flag_tasks.closeTask`.
  3. **Archive.** `donor_kb`, `donor_kb_sources`, `donor_chat`, and the retired columns
     (`accounts.kb_status`, `accounts.report` / `report_at`, `grants.review_status`) are written as
     JSON to `gs://$AVANTI_GCS_BUCKET/archive/donor-kb-2026-12/`, with a `manifest.json` giving the
     row count and sha256 of each file. Nothing is deleted from the database: the tables and columns
     stay where they are, unread.

Dry run by default: it prints what it would do and writes nothing.

  ./venv/bin/python kb_archive.py --user <editor email>            # dry run
  ./venv/bin/python kb_archive.py --user <editor email> --apply

Run it on the VM, after the deploy that retires the KB, with the prod environment loaded (the bucket
is read from AVANTI_GCS_BUCKET). Once it has run on prod, delete this file in a follow-up PR: its
record is the changelog and the archive's manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

import webdb

MARKER = "Knowledge base summary (archived 21 Dec 2026)"
TASK_PREFIX = "KB cleanup:"
PREFIX = "archive/donor-kb-2026-12/"
TABLES = ("donor_kb", "donor_kb_sources", "donor_chat")


def _has_marker(aid: str) -> bool:
    return any((n.get("note") or "").startswith(MARKER)
               for n in webdb.rows("donor_notes", "account_id=?", (aid,)))


def merge_plan() -> list[dict]:
    """One entry per account whose KB summary should become a note."""
    live = {a["account_id"]: a for a in webdb.rows("accounts")}
    plan = []
    for r in webdb.rows("donor_kb"):
        facts = (r.get("facts") or "").strip()
        aid = r.get("account_id") or ""
        if not facts:
            continue
        if aid not in live:
            plan.append({"account_id": aid, "skip": "no such account"})
            continue
        if _has_marker(aid):
            plan.append({"account_id": aid, "skip": "already merged"})
            continue
        when = str(r.get("facts_updated_at") or "")[:10] or "unknown date"
        note = (f"{MARKER}. The KB page was retired; this is its last summary, refreshed {when}.\n\n"
                + facts)
        plan.append({"account_id": aid, "note": note, "chars": len(facts)})
    return plan


def open_gap_tasks() -> list[dict]:
    return [t for t in webdb.rows("tasks")
            if (t.get("title") or "").startswith(TASK_PREFIX) and (t.get("status") or "") == "Open"]


def archive_payload() -> dict[str, str]:
    """{file name: JSON text} for the archive, manifest last."""
    out = {}
    for t in TABLES:
        out[f"{t}.json"] = json.dumps(webdb.rows(t), ensure_ascii=False, indent=1, default=str)
    out["accounts_retired_columns.json"] = json.dumps(
        [{k: a.get(k) or "" for k in ("account_id", "kb_status", "report", "report_at")}
         for a in webdb.rows("accounts")
         if any((a.get(k) or "") for k in ("kb_status", "report", "report_at"))],
        ensure_ascii=False, indent=1)
    out["grants_retired_columns.json"] = json.dumps(
        [{"grant_id": g.get("grant_id"), "review_status": g.get("review_status")}
         for g in webdb.rows("grants") if (g.get("review_status") or "")],
        ensure_ascii=False, indent=1)
    manifest = {"what": "Retired donor knowledge base: tables and columns as they stood at retirement",
                "generated_at": webdb.now_iso(),
                "files": {name: {"rows": len(json.loads(text)),
                                 "sha256": hashlib.sha256(text.encode()).hexdigest()}
                          for name, text in out.items()}}
    out["manifest.json"] = json.dumps(manifest, indent=1)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--user", required=True, help="the editor the notes, task closes and log rows are written as")
    ap.add_argument("--apply", action="store_true", help="write (default: dry run)")
    a = ap.parse_args(argv)

    plan = merge_plan()
    tasks = open_gap_tasks()
    files = archive_payload()
    todo = [p for p in plan if "note" in p]
    print(f"merge: {len(todo)} KB summaries to notes"
          f" ({sum(p['chars'] for p in todo)} chars); skipped {len(plan) - len(todo)}")
    for p in plan:
        print(f"  {p['account_id']}: " + (f"skip ({p['skip']})" if "skip" in p else f"{p['chars']} chars"))
    print(f"tasks: {len(tasks)} open '{TASK_PREFIX}' tasks to close as Not needed")
    for name, text in files.items():
        print(f"archive: {PREFIX}{name}  {len(text)} bytes")
    if not a.apply:
        print("\nDry run: nothing written. Re-run with --apply.")
        return 0

    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        print("AVANTI_GCS_BUCKET is not set: refusing to apply without somewhere to archive to.", file=sys.stderr)
        return 2

    import gcs_sync
    # Archive first: if the upload fails, nothing else changes.
    for name, text in files.items():
        if not gcs_sync.push_text(PREFIX + name, text, content_type="application/json"):
            print(f"archive upload of {name} FAILED: stopping before any write.", file=sys.stderr)
            return 1
    print(f"archived {len(files)} files to gs://{bucket}/{PREFIX}")

    import flag_tasks
    import server
    for p in todo:
        server.addNote(a.user, "Donor_Profile", "account_id", p["account_id"], p["note"])
    print(f"merged {len(todo)} KB summaries into account notes")
    for t in tasks:
        flag_tasks.closeTask(a.user, t["task_id"], "not_needed",
                             "The donor KB and its readiness gate were retired in Dec 2026. "
                             "The grant page's Documents box tracks these documents now.")
    print(f"closed {len(tasks)} KB cleanup tasks")
    return 0


if __name__ == "__main__":
    sys.exit(main())
