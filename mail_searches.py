"""Searches of staff mailboxes for money and grant paperwork. Each runs only when an admin presses it.

Until Dec 2026 these ran from cron, two to four times a day or nightly, over every connected inbox.
The owner's rule since then: a search of people's mail for receipts, cheques and the like is
something a person starts, not a timer. The scheduled jobs that used them carry on with what is
already in Drive or the CRM (scanned cheques, filed receipts, classified files); none opens a mailbox.
"Verify sends" (receipt_queue.startReceiptEmailCheck) is also only by button; it reads just the CRM's own
sending mailbox.

One search runs at a time, in a niced child process (`python -m mail_searches KEY`), because the
cheque sweep takes minutes and the web app shares the machine. Each run is a job_runs row (job
`mail_search`, step = the key), which is what the page shows and what the next run's window starts from.
"""
from __future__ import annotations

import contextlib
import io
import os
import re
import subprocess
import sys
from datetime import datetime, timezone

from apierrors import Forbidden, UserError

JOB = "mail_search"
FIRST_DAYS = 90          # how far back a search looks the first time it is pressed
MAX_DAYS = 365
OVERLAP_DAYS = 3         # re-read a little: every search skips what it has already filed
_PROCS: dict[str, subprocess.Popen] = {}


def _mailbox_failures(bad: list[str], done: str) -> None:
    if bad:
        raise RuntimeError(f"{done}. Could not read: {', '.join(bad)}")


def _not_connected(labels) -> list[str]:
    """The mailboxes a search needs that nobody has connected. Without this it would report "0 found"
    for mail it never looked at. Raises when it could read none of them."""
    import email_common
    wanted = [x for x in labels if x]
    have = {label for _, label in email_common.discover_user_tokens("token")}
    missing = [x for x in wanted if x not in have]
    if len(missing) == len(wanted):
        raise RuntimeError("Nothing was searched: " + (f"{', '.join(missing)} is not connected" if missing
                                                       else "no mailbox is set for it"))
    return missing


def _receipts_80g(days: int) -> str:
    import india_80g_receipts
    import org_config
    _not_connected([org_config.get("india_80g_mailbox", "")])
    r = india_80g_receipts.run(apply_changes=True, mail=True)
    return f"{r['receipts']} receipts found in email and Drive, {r['inserted']} new gifts added, {r['filed']} PDFs filed"


def _cheques(days: int) -> str:
    import virtual_office
    import virtual_office_archive
    r = virtual_office_archive.run(upload=True, since_days=days)
    if not r["mailboxes"]:
        raise RuntimeError("No mailbox could be read, so nothing was filed")
    matched = virtual_office.run(apply=True, max_new_ocr=500)["stats"].get("applied", 0)
    done = f"{len(r['new_files'])} new cheques and documents filed, {matched} gifts given their payer or scan"
    _mailbox_failures([e.get("mailbox") or e.get("file", "") for e in r["errors"]], done)
    return done


def _fidelity(days: int) -> str:
    import fidelity_email_import
    r = fidelity_email_import.run(days=days, reconcile=True)
    if r.get("error"):
        raise RuntimeError(r["error"])
    more = f". {r['waiting']} more to read: run it again" if r["waiting"] else ""
    return f"{len(r['imported'])} new reports read, {r['inserted']} new gifts added{more}"


def _donation_report(days: int) -> str:
    import donor_hints
    missing = _not_connected(donor_hints._mailbox_labels())
    s = donor_hints.run(apply=True)["stats"]
    done = f"{s['report_rows']} report lines read, a likely donor for {s['hinted']} of {s['untagged']} untagged credits"
    _mailbox_failures(missing, done)
    return done


def _grant_documents(days: int) -> str:
    """doc_sweep's gather, through its own command line, so its limits and its screen for personal
    papers apply exactly as they did from cron."""
    import doc_sweep
    out, argv = io.StringIO(), sys.argv
    sys.argv = ["doc_sweep.py", "--gather", "--apply", "--rescan", "--since-days", str(days), "--limit", "40"]
    try:
        with contextlib.redirect_stdout(out):
            doc_sweep.main()
    finally:
        sys.argv = argv
        print(out.getvalue(), flush=True)        # the full account stays in the service log
    text = out.getvalue()
    n = re.search(r"SCREEN: (\d+) of (\d+)", text)
    done = f"{n[1]} of {n[2]} new attachments were donor paperwork and went to Drive" if n else "Nothing new to file"
    _mailbox_failures(re.findall(r"^\[(\S+)\] FAILED", text, re.M), done)
    return done


# key: (name, what it looks for, whose mail, shortest window in days or 0 = not by window, the search)
SEARCHES = {
    "receipts_80g": ("India 80G receipts", "PDFs on emails from our own domain with “80G” in the subject",
                     "One mailbox: the one copied on every receipt", 0, _receipts_80g),
    "cheques": ("US cheque scans", "Attachments on threads with Numera or the MyStartupCFO virtual office",
                "Every connected mailbox: scans reach different people", 14, _cheques),
    "fidelity": ("Fidelity grant reports", "Fidelity Charitable’s “Grant Details Report” emails, one report per run",
                 "One mailbox: the AF USA one", 45, _fidelity),
    "donation_report": ("Weekly US donation report", "The accountant’s “Donation receipt report” emails",
                        "The mailboxes the report is sent to", 0, _donation_report),
    "grant_documents": ("Grant documents", "Attachments to or from a donor whose grant is missing its agreement, "
                        "proposal, budget or reports", "Every connected mailbox", 3, _grant_documents),
}


def _require_admin(user) -> None:
    import server
    if not server._is_admin(user):
        raise Forbidden("Only an admin can search mailboxes")


def _runs(key: str, status: str = "") -> dict | None:
    """The newest run of one search, or the newest with that status."""
    import webdb
    rows = webdb.rows("job_runs", "job=? AND step=?" + (" AND status=?" if status else ""),
                      (JOB, key, status) if status else (JOB, key))
    return max(rows, key=lambda r: r["started_at"], default=None)


def window_days(key: str, now: datetime | None = None) -> int:
    """Back to the last run that worked, plus an overlap, so a long gap between presses misses nothing."""
    least = SEARCHES[key][3]
    if not least:
        return 0
    last = _runs(key, "ok")
    if not last:
        return FIRST_DAYS
    gap = ((now or datetime.now(timezone.utc)) - datetime.fromisoformat(last["started_at"])).days
    return min(MAX_DAYS, max(least, gap + 1 + OVERLAP_DAYS))


def _running() -> str:
    return next((k for k, p in _PROCS.items() if p.poll() is None), "")


def listMailSearches(user):
    """Every search, what it reads and how its last run went. Admins only."""
    _require_admin(user)
    import job_runs
    job_runs._conn().close()                     # creates the table on a new database
    live, out = _running(), []
    for key, (name, looks_for, whose, _, _fn) in SEARCHES.items():
        r = _runs(key) or {}
        status = "running" if key == live else r.get("status", "")
        if status == "running" and key != live:  # its process went with a restart of the web app
            status = "stopped"
        out.append({"key": key, "name": name, "looks_for": looks_for, "whose": whose, "status": status,
                    "at": r.get("started_at", ""), "days": window_days(key),
                    "result": (r.get("error") if status == "failed" else r.get("summary")) or ""})
    return {"searches": out, "running": live}


def runMailSearch(user, key):
    """Start one search in the background; listMailSearches says how it went. Admins only."""
    _require_admin(user)
    import gcs_sync
    import webdb
    if key not in SEARCHES:
        raise UserError("There is no such search")
    if gcs_sync._read_only():
        raise UserError("Staging never searches mailboxes")
    live = _running()
    if live:
        raise UserError(f"{SEARCHES[live][0]} is still running. Wait for it to finish")
    webdb.log("mail_searches", key, "run", SEARCHES[key][0], user)
    _PROCS[key] = subprocess.Popen(["nice", "-n", "15", sys.executable, "-m", "mail_searches", key],
                                   cwd=os.path.dirname(os.path.abspath(__file__)))
    return {"started": key}


def run(key: str) -> int:
    """The child process: one search, recorded in job_runs. A failure keeps its own sentence as the error."""
    import traceback
    import job_runs
    job_runs._conn().close()
    days = window_days(key)
    rid = job_runs.start(JOB, key)
    try:
        said = SEARCHES[key][4](days)
    except Exception as e:  # noqa: BLE001 — recorded for the page, stack trace in the log, exit 1
        traceback.print_exc()
        job_runs.finish(rid, False, rc=1, error=str(e) or type(e).__name__)
        return 1
    print(f"[mail_search] {key}: {said}", flush=True)
    job_runs.finish(rid, True, rc=0, summary=said)
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in SEARCHES:
        sys.exit("usage: python -m mail_searches <" + "|".join(SEARCHES) + ">")
    sys.exit(run(sys.argv[1]))
