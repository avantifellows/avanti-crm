"""Email search: a live Gmail search across every connected inbox, 1:1 mail included. Admins only
(admin_rpcs.ADMIN_ONLY), because it reads other people's mail and not just the donor context the
nightly job keeps.

The search pages through the Gmail API and can take a minute, so startEmailSearch runs it on a
thread and returns a job id, and the page polls getEmailSearch. Jobs are kept in memory only (the
newest KEEP), and each answers only the admin who started it. Nothing is written to the nightly dumps.
"""
from __future__ import annotations

import threading
import traceback
import uuid

import webdb

KEEP = 50
_jobs: dict = {}   # job_id -> {status, query, by, started, messages, errors, users, error}


def startEmailSearch(user, query, days=3650):
    """Start a Gmail search across EVERY authorized inbox (EmailEngine.search, min_people=1 so 1:1
    mail is included). Returns {job_id}; poll with getEmailSearch. Admins only."""
    query = (query or "").strip()
    if not query:
        raise ValueError("Enter a search query, e.g. from:example.org OR to:example.org")
    try:
        days = int(days or 3650)
    except (TypeError, ValueError):
        days = 3650
    job_id = "ES-" + uuid.uuid4().hex[:10]
    _jobs[job_id] = {"status": "running", "query": query, "by": user, "started": webdb.now_iso()}
    for k in sorted(_jobs, key=lambda j: _jobs[j]["started"])[:-KEEP]:   # drop the oldest
        _jobs.pop(k, None)
    threading.Thread(target=_run, args=(job_id, query, days), daemon=True).start()
    return {"job_id": job_id}


def _run(job_id, query, days):
    job = _jobs[job_id]
    try:
        from email_engine import EmailEngine
        job.update(EmailEngine().search(query, users="all", days=days, min_people=1, cap=200))
        job["status"] = "done"
    except Exception as e:  # noqa: BLE001 — logged, and shown on the page as the job's error
        print(f"[email-search {job_id}] failed: {type(e).__name__}: {e}\n{traceback.format_exc()}")
        job.update(status="error", error=f"{type(e).__name__}: {e}")


def getEmailSearch(user, jobId=""):
    """Poll a search you started: {status: running|done|error|unknown, messages, errors, users,
    query}. Someone else's job reads as unknown. Admins only."""
    job = _jobs.get(jobId)
    return job if job and job["by"] == user else {"status": "unknown"}
