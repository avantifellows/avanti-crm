"""Job run log: one row per scheduled job, and per step inside it, in the `job_runs` table.

Why this exists (audit, 22 Nov 2026): the CRM runs ~40 scheduled steps a day across cron
chains, the nightly pipeline and the web app's housekeeping, and almost none of them recorded
whether they ran, how long they took, or why they failed. Five chains wrote a status JSON that
no code read; donor_files_sync, committed_pickup, connector_health and housekeeping wrote
nothing; failures were printed into log files nobody opens.

Every run now writes a row here:
    run_id, job, step, parent_id, started_at, finished_at, seconds,
    status ('running' | 'ok' | 'failed' | 'skipped'), rc, summary, error, host, pid
A chain is a row with step=''; each of its steps is a row whose parent_id is the chain's run_id.

It always writes to the LIVE database: AVANTI_JOBLOG_PATH (set by vm/cron/lib.sh to
/data/crm.sqlite), else AVANTI_SQLITE_PATH. That matters for the pipeline, which runs against a
throwaway /tmp mirror -- its step rows must not land there.

Standard library only (no webdb, no pandas), so the bash CLI below costs a few MB and ~50 ms.
The logger never takes a job down: if it cannot write, it says so on stderr and the job goes on.

CLI (used by vm/cron/guard.sh):
    python job_runs.py start JOB [STEP] [PARENT_ID]       -> prints the new run_id
    python job_runs.py finish RUN_ID RC [OUTFILE] [ERRFILE]
    python job_runs.py skip JOB REASON [STEP] [PARENT_ID]
    python job_runs.py report [--hours N]                  -> a table of recent runs
"""
from __future__ import annotations

import contextlib
import os
import socket
import sqlite3
import sys
import traceback
import uuid
from datetime import datetime, timedelta, timezone

SCHEMA = ("CREATE TABLE IF NOT EXISTS job_runs ("
          "run_id TEXT PRIMARY KEY, job TEXT, step TEXT, parent_id TEXT, "
          "started_at TEXT, finished_at TEXT, seconds REAL, status TEXT, rc INTEGER, "
          "summary TEXT, error TEXT, host TEXT, pid INTEGER)")
INDEX = "CREATE INDEX IF NOT EXISTS job_runs_started ON job_runs(started_at)"
KEEP_DAYS = 180          # older rows are pruned when a top-level run starts
SUMMARY_MAX = 500
ERROR_MAX = 2000


def _path() -> str:
    p = os.environ.get("AVANTI_JOBLOG_PATH") or os.environ.get("AVANTI_SQLITE_PATH")
    if p:
        return p
    import webdb                       # local/dev only: the same default the app uses
    return webdb.DB_PATH


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _conn():
    # Wait out another writer for up to 90 s. This used to set busy_timeout=10000, which
    # overrode connect()'s 30 s, so a finish written while the money chain held the lock was
    # dropped and the run stayed "running" for good (summaries, 27 Nov 2026).
    c = sqlite3.connect(_path(), timeout=90)
    c.execute(SCHEMA)
    c.execute(INDEX)
    return c


def _say(msg: str) -> None:
    print(f"[job_runs] {msg}", file=sys.stderr, flush=True)


def start(job: str, step: str = "", parent_id: str = "") -> str:
    """Record that a job (or one step of it) started. Returns its run_id ('' if unrecorded)."""
    run_id = uuid.uuid4().hex[:16]
    try:
        c = _conn()
        with c:
            c.execute("INSERT INTO job_runs (run_id, job, step, parent_id, started_at, status, host, pid) "
                      "VALUES (?,?,?,?,?,?,?,?)",
                      (run_id, job, step or "", parent_id or "", _now(), "running",
                       socket.gethostname(), os.getpid()))
            if not parent_id and not step:
                cutoff = (datetime.now(timezone.utc) - timedelta(days=KEEP_DAYS)).isoformat()
                c.execute("DELETE FROM job_runs WHERE started_at < ?", (cutoff,))
        c.close()
        return run_id
    except Exception as e:  # noqa: BLE001 — the log must never stop the job it logs
        _say(f"could not record start of {job} {step}: {type(e).__name__}: {e}")
        return ""


def finish(run_id: str, ok: bool, rc: int | None = None, summary: str = "", error: str = "") -> None:
    """Record the end of a run started with start()."""
    if not run_id:
        return
    try:
        c = _conn()
        with c:
            row = c.execute("SELECT started_at FROM job_runs WHERE run_id=?", (run_id,)).fetchone()
            secs = None
            if row and row[0]:
                secs = round((datetime.now(timezone.utc)
                              - datetime.fromisoformat(row[0])).total_seconds(), 1)
            c.execute("UPDATE job_runs SET finished_at=?, seconds=?, status=?, rc=?, summary=?, error=? "
                      "WHERE run_id=?",
                      (_now(), secs, "ok" if ok else "failed", rc,
                       (summary or "")[:SUMMARY_MAX], (error or "")[-ERROR_MAX:], run_id))
        c.close()
    except Exception as e:  # noqa: BLE001
        _say(f"could not record finish of {run_id}: {type(e).__name__}: {e}")


def skip(job: str, reason: str, step: str = "", parent_id: str = "") -> None:
    """Record a run that did not happen (lock held, gate off) — absence is itself a fact."""
    rid = start(job, step, parent_id)
    if rid:
        try:
            c = _conn()
            with c:
                c.execute("UPDATE job_runs SET finished_at=?, seconds=0, status='skipped', summary=? "
                          "WHERE run_id=?", (_now(), reason[:SUMMARY_MAX], rid))
            c.close()
        except Exception as e:  # noqa: BLE001
            _say(f"could not record skip of {job}: {type(e).__name__}: {e}")


class _Run:
    def __init__(self, run_id: str):
        self.run_id = run_id
        self.summary = ""


@contextlib.contextmanager
def track(job: str, step: str = "", parent_id: str | None = None):
    """Record a block of Python work as a run. Sets ok/failed from whether it raised (and
    re-raises), so the caller's own error handling is unchanged. Set `.summary` on the yielded
    object to store what the step produced (counts, a short result).

        with job_runs.track("housekeeping:daily", "engagement") as r:
            r.summary = repr(recompute())
    """
    pid = os.environ.get("JOB_PARENT", "") if parent_id is None else parent_id
    r = _Run(start(job, step, pid))
    try:
        yield r
    except BaseException as e:
        finish(r.run_id, False, summary=r.summary,
               error=f"{type(e).__name__}: {e}\n{traceback.format_exc()}")
        raise
    finish(r.run_id, True, summary=r.summary)


def _last_line(path: str) -> str:
    """The step's summary: its last output line — or, when the output ends with a block printed
    over several lines (a pretty-printed dict or JSON), that whole block on one line. Taking the
    bare last line stored "}" for those steps."""
    try:
        with open(path, errors="replace") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        return ""
    if not lines:
        return ""
    if lines[-1].strip("}])") != "":
        return lines[-1]
    depth = 0           # walk back to the line that opens the block the output ends with
    for i in range(len(lines) - 1, max(-1, len(lines) - 400), -1):
        depth += sum(lines[i].count(c) for c in "}]") - sum(lines[i].count(c) for c in "{[")
        if depth <= 0:
            return " ".join(lines[i:])[:SUMMARY_MAX]
    return lines[-1]


def _tail(path: str) -> str:
    try:
        with open(path, errors="replace") as f:
            return f.read()[-ERROR_MAX:]
    except OSError:
        return ""


def report(hours: float = 24) -> list[dict]:
    """Recent runs, oldest first, as dicts."""
    since = (datetime.now(timezone.utc) - timedelta(hours=hours)).isoformat()
    c = _conn()
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        "SELECT * FROM job_runs WHERE started_at >= ? ORDER BY started_at, rowid", (since,))]
    c.close()
    return rows


def _print_report(rows: list[dict]) -> None:
    print(f"{'started (UTC)':20} {'job':22} {'step':34} {'status':8} {'secs':>8}  summary / error")
    for r in rows:
        note = r.get("summary") or ""
        if r.get("status") == "failed":
            note = (r.get("error") or "").strip().splitlines()[-1:] or [""]
            note = "ERROR " + note[0]
        print(f"{(r.get('started_at') or '')[:19]:20} {(r.get('job') or '')[:22]:22} "
              f"{(r.get('step') or '—')[:34]:34} {(r.get('status') or ''):8} "
              f"{(r.get('seconds') if r.get('seconds') is not None else ''):>8}  {note[:110]}")


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == "start" and args:
        print(start(args[0], args[1] if len(args) > 1 else "", args[2] if len(args) > 2 else ""))
        return 0
    if cmd == "finish" and len(args) >= 2:
        rc = int(args[1])
        out = _last_line(args[2]) if len(args) > 2 else ""
        err = _tail(args[3]) if len(args) > 3 and rc != 0 else ""
        finish(args[0], rc == 0, rc=rc, summary=out, error=err)
        return 0
    if cmd == "skip" and len(args) >= 2:
        skip(args[0], args[1], args[2] if len(args) > 2 else "", args[3] if len(args) > 3 else "")
        return 0
    if cmd == "report":
        hours = float(args[args.index("--hours") + 1]) if "--hours" in args else 24
        _print_report(report(hours))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
