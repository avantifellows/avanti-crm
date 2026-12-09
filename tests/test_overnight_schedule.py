"""The overnight work must be done before the India workday (~09:00 IST = 03:30 UTC): the
nightly cron chain and the web server's own daily job ran past 09:30 IST and stalled the app
(Nov 2026)."""
import inspect
import pathlib

import server

ROOT = pathlib.Path(__file__).parent.parent


def test_nightly_chain_starts_at_21_30_utc():
    lines = [ln.split() for ln in (ROOT / "vm/cron/crontab").read_text().splitlines()
             if "chains/nightly.sh" in ln and not ln.startswith("#")]
    assert [(m, h) for m, h, *_ in lines] == [("30", "21")]


def test_cron_is_the_only_scheduler():
    """The web app's 05:30 IST daily pass is gone (Nov 2026): its jobs are chain steps, so they
    run in order with the night, fenced, and recorded in job_runs."""
    src = inspect.getsource(server._daily_loop)
    assert 'run_child("startup")' in src and '"daily"' not in src and "_secs_to_next" not in src
    nightly = (ROOT / "vm/cron/chains/nightly.sh").read_text()
    order = nightly[nightly.index("for step in"):nightly.index("; do")].split()
    for before, after in (("pipeline", "refresh"), ("calendar", "promote_discoveries"),
                          ("comms_classify", "media_library"), ("comms_classify", "student_stories"),
                          ("summaries", "backup"), ("receipts_verify", "backup")):
        assert order.index(before) < order.index(after), f"{before} must run before {after}"
    import housekeeping
    hk = nightly[nightly.index("case"):nightly.index("esac")]
    for step in ("refresh", "instructions", "calendar", "comms_classify", "engagement",
                 "target_gifts", "student_stories", "summaries"):
        assert step in housekeeping.STEPS and step in order and step in hk
    money = (ROOT / "vm/cron/chains/money.sh").read_text()
    assert money.index("razorpay_pull") < money.index("step 80g_receipts") < money.index("stripe_pull")
