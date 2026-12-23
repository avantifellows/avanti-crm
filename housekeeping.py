"""The web server's startup and daily housekeeping, run in a SEPARATE, low-priority process.

Since Nov 2026 the web process runs only `startup` here. The daily jobs (engagement, renewal
targets, calendar, field-post classifier, student stories, 80G receipts) are STEPS the
cron chains call one at a time -- `python -m housekeeping step <name>` -- so they run in order
with the rest of the night, fenced, and recorded in job_runs (spec the internal PLAN-summaries doc §12: cron is
the only scheduler). The Razorpay and Stripe pulls it also ran are gone: the money chain owns them.

These steps (re-import the pipeline's tables, recompute engagement and renewal targets,
classify field posts, …) used to run as threads inside the web process.
Threads share one Python interpreter lock, so while they crunched, every page request waited
its turn: after each deploy Giving took 55 s and Bank Recon 11 s instead of 3 s and 0.5 s
(Nov 2026), and the daily run did the same at 05:30 IST. In a child process under `nice`
(and `ionice` idle class where available) they get only the CPU the web app isn't using.

Every step here writes the database (or Drive). The one that also has in-memory caches in
the web process, the budget-app pull, is followed there by a cache reset (server._daily_loop).

    python -m housekeeping startup          # the web process runs this after each restart
    python -m housekeeping step <name>      # one daily job; the cron chains call these
"""
from __future__ import annotations

import asyncio
import os
import shutil
import sys
import time
import traceback


_FAILED: list[str] = []


def _step(label, fn):
    """Run one step; record it in job_runs. A failure is logged with its traceback and the
    remaining steps still run, but the phase then exits non-zero (see __main__), so the web
    log's "child exited N" line and job_runs both say it broke. It used to exit 0 regardless."""
    import job_runs
    t0 = time.time()
    try:
        with job_runs.track(f"housekeeping:{_PHASE}", label) as jr:
            out = fn()
            jr.summary = repr(out)
        print(f"[housekeeping] {label}: {out!r:.300} ({time.time() - t0:.1f}s)", flush=True)
    except Exception:  # noqa: BLE001 — one failed step is logged loudly; the rest still run
        _FAILED.append(label)
        print(f"[housekeeping] {label} FAILED after {time.time() - t0:.1f}s\n{traceback.format_exc()}",
              flush=True)


_PHASE = ""


def _refresh():
    import webdb
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    return webdb.refresh_derived(bucket) if bucket else "no AVANTI_GCS_BUCKET"


def startup():
    """After a restart: pick up the newest pipeline tables and the live budget-app feeds.

    Only the cheap, time-sensitive steps. Engagement (114 s) used to
    run here too, and on a 1 GB VM already deep in swap they kept every page 10-40x slow for
    the first four minutes after each deploy (Nov 2026). They run in `daily` at 05:30 IST; a
    deploy that changes their scoring can run `recomputeEngagement`
    by hand. The budget pull is here, not in the web process, for the same reason: it took
    ~45 s of the web app's interpreter. server._daily_loop clears the budget caches after."""
    import budget_api
    import server
    _step("refresh", _refresh)
    _step("instructions", server.process_instructions)
    # Boot itself is offline (deploy.sh health-gates it), so without this a restart serves
    # the CSV dump until the next nightly /admin/refresh.
    _step("budget pull", lambda: budget_api.post_boot_refresh(server._CC_FY))


def _server():
    import server
    return server


def _80g():
    import india_80g_receipts
    return {k: v for k, v in india_80g_receipts.run(apply_changes=True, mail=False).items() if not k.startswith("_")}


def _stories():
    import student_stories
    return student_stories.syncStudentStories("system")


# The daily jobs, each run by a cron chain step (vm/cron/chains/*.sh) in this order:
#   money chain:   80g_receipts (after razorpay, so an RP receipt finds its Razorpay gift),
#                  fundraiser_digest (after razorpay and stripe; the 13:00 UTC run sends the summaries)
#   nightly chain: refresh, instructions, calendar, comms_classify -> (promote, media, ...) ->
#                  engagement, student_stories, person_asks, renewal_tasks, summaries
# calendar and comms_classify run before promote/media_library/signature so that night's new
# contacts and tagged posts are seen by them (they ran at 05:30 IST, after, until Nov 2026).
STEPS = {
    "refresh": _refresh,
    "instructions": lambda: _server().process_instructions(),
    "80g_receipts": _80g,
    "fundraiser_digest": lambda: __import__("fundraiser_notify").run(),
    "india_provisional": lambda: __import__("india_provisional_receipt").run(),
    "us_giving_receipts": lambda: __import__("giving_receipts").run(),
    "revive_donors": lambda: __import__("donor_revive").revive(),
    "void_receipts": lambda: __import__("receipt_void").run(),
    "calendar": lambda: _server().ingestCalendar("system"),
    "comms_classify": lambda: _server().classifyCommsPosts("system", 300),
    "engagement": lambda: _server().recomputeEngagement()["tiers"],
    "student_stories": _stories,   # after comms_classify, so a story post's donor tag is there
    "person_asks": lambda: __import__("person_stage").run(),   # an ask moves between a person's account and their grants
    "renewal_tasks": lambda: __import__("renewal_tasks").run(),   # a task per grant whose renewal is due
    "summaries": lambda: __import__("summaries").run(nightly=True),
    # Mondays only (the nightly chain gates it): each person's overdue tasks + reports, by email.
    "overdue_digest": lambda: __import__("overdue_digest").run(),
}


def run_step(name: str) -> int:
    """One daily job. The calling chain's guard.sh records it in job_runs (start, seconds, the
    last output line as summary, the traceback as error), so this only prints and exits."""
    t0 = time.time()
    out = STEPS[name]()
    print(f"[housekeeping] {name}: {out!r:.400} ({time.time() - t0:.1f}s)", flush=True)
    print(f"→ {out!r:.400}", flush=True)
    return 0


PHASES = {"startup": startup}


def command(phase: str) -> list[str]:
    """The niced command line for one phase."""
    cmd = ["nice", "-n", "15"]
    if shutil.which("ionice"):
        cmd += ["ionice", "-c", "3"]
    return cmd + [sys.executable, "-m", "housekeeping", phase]


async def run_child(phase: str) -> int:
    """Run one phase in a niced child process and wait for it, without blocking the event loop.
    Its output goes to the web service's own log."""
    if phase not in PHASES:
        raise ValueError(f"unknown housekeeping phase {phase!r}")
    t0 = time.time()
    proc = await asyncio.create_subprocess_exec(*command(phase), cwd=os.path.dirname(os.path.abspath(__file__)))
    rc = await proc.wait()
    print(f"[housekeeping] {phase} child exited {rc} after {time.time() - t0:.0f}s", flush=True)
    return rc


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "step" and sys.argv[2] in STEPS:
        sys.exit(run_step(sys.argv[2]))
    if len(sys.argv) != 2 or sys.argv[1] not in PHASES:
        sys.exit("usage: python -m housekeeping startup | step <" + "|".join(STEPS) + ">")
    import job_runs
    _PHASE = sys.argv[1]
    _parent = job_runs.start(f"housekeeping:{_PHASE}")
    os.environ["JOB_PARENT"] = _parent
    PHASES[_PHASE]()
    job_runs.finish(_parent, not _FAILED, rc=1 if _FAILED else 0,
                    error=("failed: " + ", ".join(_FAILED)) if _FAILED else "")
    sys.exit(1 if _FAILED else 0)
