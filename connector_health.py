"""Nightly connector health check — probe every external feed the CRM depends on and
email one digest ONLY when a connector is failing.

Why this exists (the Stripe FC incident, 2026-07-29): a feed can report itself healthy
and its cron chain exit 0 while it has silently stopped delivering — Chase's Financial
Connections refresh was *failing* on an account Stripe still marked `active`, so no new
bank credits pulled for ~12 days and nothing flagged it. `vm/cron/guard.sh` catches a
CHAIN that crashed; it cannot catch a connector that looks fine but isn't pulling. This
probes each connector's *own* liveness (API auth still works, OAuth token still refreshes,
the bank link is actually refreshing, the last pull is recent) and mails the gaps.

Each probe returns {name, ok, detail}. `check()` runs them all; `run_and_alert()` mails a
digest of the failures to env AVANTI_ALERT_EMAIL, else org config `alert_email`,
and records the last result in app_config['connector_health_last']. No email when everything
is green — a silent run is the all-clear.

Sends AS the receipts mailbox (receipts.SENDER_EMAIL, whose token is already provisioned on the
VM). If that send fails, the digest goes to the alert recipient's Discord DM instead (_dm_fallback).
send_gmail and send_dm no-op under staging/test, so a health run there never alerts.

Run:  ./venv/bin/python connector_health.py         (probe + alert)
      ./venv/bin/python connector_health.py --dry   (probe + print, never email)
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone

import requests

import org_config
import webdb

ALERT_TO = os.environ.get("AVANTI_ALERT_EMAIL", "")   # override; else org config alert_email
LAST_KEY = "connector_health_last"

# Freshness ceiling for the Stripe FC bank feed: it pulls every 6 hours (01/07/13/19 UTC),
# so a last-successful-pull older than this (two missed runs) means the money chain itself
# stopped running (distinct from the bank link failing, which the live status probe below
# catches).
FC_STALE_HOURS = 14


def _token_slug(email: str) -> str:
    """token_<slug>.json key — mirrors server._token_slug (kept in sync here so this
    cron script need not import the whole app). Primary domain keeps the bare
    local-part; other domains are namespaced. receipts@example.org → receipts_example."""
    primary = os.environ.get("AVANTI_ALLOWED_DOMAIN", "avantifellows.org").lower()
    local, _, dom = (email or "").lower().partition("@")
    slug = local.replace(".", "_")
    if dom and dom != primary:
        slug += "_" + dom.split(".")[0]
    return slug


def _hours_since(iso: str | None) -> float | None:
    """Hours since an ISO timestamp stored by a connector (naive UTC), or None."""
    if not iso:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            dt = datetime.strptime(iso[:19], fmt).replace(tzinfo=timezone.utc)
            return (datetime.now(timezone.utc) - dt).total_seconds() / 3600.0
        except ValueError:
            continue
    return None


def probe_stripe_fc() -> dict:
    """Chase bank feed (Stripe Financial Connections). Down if the account lost consent,
    its transaction refresh is failing, or the nightly pull hasn't landed recently."""
    import stripe_fc
    accts = stripe_fc.linked_accounts()
    if not accts:
        return {"name": "Stripe FC (Chase bank)", "ok": False,
                "detail": "no bank account linked — relink at /admin/stripe-fc"}
    status = stripe_fc.account_status()          # live Stripe call; sets needs_reconsent flag
    if status.get("needs_reconsent"):
        bad = [f"{a.get('institution')} ····{a.get('last4')} [{a.get('status')}]"
               for a in status.get("accounts", []) if a.get("needs_reconsent")]
        return {"name": "Stripe FC (Chase bank)", "ok": False,
                "detail": "bank link lost consent — reconnect at /admin/stripe-fc: "
                          + "; ".join(bad)}
    # Consent is fine but Chase is failing the transaction refresh → new credits stop
    # arriving even though the account reads 'active'. This is the silent failure that
    # went unseen for ~12 days; a persistent failure re-alerts each morning until fixed.
    # Stripe keeps only the LATEST attempt, so a single failed retry would read as a dead
    # feed (it did, daily, Nov 2026: a redundant pull asked Chase for a second refresh an
    # hour after the 01:00 one). Alert only when no refresh has succeeded within the
    # freshness ceiling — two missed runs, same as the stale-pull check below.
    ok_at = stripe_fc.last_refresh_ok()
    stalled = []
    for a in status.get("accounts", []):
        if a.get("refresh_status") != "failed":
            continue
        ok_hrs = _hours_since(ok_at.get(a.get("id")))
        if ok_hrs is None or ok_hrs > FC_STALE_HOURS:
            last_ok = f"{ok_hrs:.0f}h ago" if ok_hrs is not None else "never recorded"
            stalled.append(f"{a.get('institution')} ····{a.get('last4')} "
                           f"(last good refresh {last_ok})")
    if stalled:
        return {"name": "Stripe FC (Chase bank)", "ok": False,
                "detail": "bank connected but transaction refresh is FAILING (no new credits) — "
                          "reconnect at /admin/stripe-fc if it persists: " + "; ".join(stalled)}
    hrs = _hours_since(status.get("last_pull"))
    if hrs is None:
        return {"name": "Stripe FC (Chase bank)", "ok": False,
                "detail": "no successful pull recorded yet"}
    if hrs > FC_STALE_HOURS:
        return {"name": "Stripe FC (Chase bank)", "ok": False,
                "detail": f"last pull {hrs:.0f}h ago (> {FC_STALE_HOURS}h) — the money chain's "
                          f"bank_pull may not be running"}
    return {"name": "Stripe FC (Chase bank)", "ok": True,
            "detail": f"active, last pull {hrs:.0f}h ago"}


def probe_razorpay() -> dict:
    """AF India payments (Razorpay REST). Down if keys are missing or auth fails."""
    import razorpay_api_import as rzp
    try:
        kid, secret = rzp._load_keys()
    except Exception as e:  # noqa: BLE001
        return {"name": "Razorpay (AF India)", "ok": False,
                "detail": f"API keys unavailable: {type(e).__name__}: {str(e)[:120]}"}
    if not (kid and secret):
        return {"name": "Razorpay (AF India)", "ok": False,
                "detail": "API keys not set in Secret Manager — feed is dead"}
    r = requests.get(f"{rzp.RAZORPAY_API}/payments", auth=(kid, secret),
                     params={"count": 1}, timeout=30)
    if not r.ok:
        return {"name": "Razorpay (AF India)", "ok": False,
                "detail": f"API {r.status_code}: {r.text[:120]}"}
    return {"name": "Razorpay (AF India)", "ok": True, "detail": "API auth OK"}


def probe_stripe_api() -> dict:
    """AF USA card charges (Stripe REST). Down if the key is missing or auth fails."""
    import stripe_api_import as sapi
    try:
        key = sapi._load_key()
    except Exception as e:  # noqa: BLE001
        return {"name": "Stripe API (AF USA charges)", "ok": False,
                "detail": f"API key unavailable: {type(e).__name__}: {str(e)[:120]}"}
    r = requests.get(f"{sapi.STRIPE_API}/charges", auth=(key, ""),
                     params={"limit": 1}, timeout=30)
    if not r.ok:
        return {"name": "Stripe API (AF USA charges)", "ok": False,
                "detail": f"API {r.status_code}: {r.text[:120]}"}
    return {"name": "Stripe API (AF USA charges)", "ok": True, "detail": "API auth OK"}


def probe_gmail_tokens() -> dict:
    """Gmail ingestion (per-user OAuth). Down if any connected mailbox is not syncing: its token
    no longer refreshes, or no pull has succeeded for days. email_sync records each mailbox's
    status (Team page) and DMs the owner once per breakage when only they can fix it."""
    import email_sync
    rows = email_sync.check_all()
    if not rows:
        return {"name": "Gmail sync", "ok": True,
                "detail": "no mailboxes authorised (nothing to check)"}
    bad = [r for r in rows if r["status"] != "ok"]
    if bad:
        return {"name": "Gmail sync", "ok": False,
                "detail": f"{len(bad)} of {len(rows)} mailbox(es) not syncing: " + "; ".join(
                    f"{r['slug']} [{r['status']}] {r['error'][:80]}" for r in bad)}
    return {"name": "Gmail sync", "ok": True,
            "detail": f"{len(rows)} mailbox(es) syncing"}


# Derived feeds that the nightly pipeline must refresh, and the column carrying each
# row's write time. A feed that stops updating is the failure this probe exists for:
# reconcile (step 7f) wrote nothing from 2026-07-14 to 2026-09-22 — 70 days — while
# account_events kept filling, and every signal stayed green. The chain reported
# {"ok":true,"step":"done"} every night because a SKIPPED step is not a failure, so
# neither the exit code nor the status file could tell "ran fine" from "ran fine and
# produced nothing". Row COUNT cannot catch it either (the table keeps its old rows);
# only the newest write time can.
FEEDS = [
    ("account_updates", "created_at", "donor updates (reconcile L4)"),
    ("account_tasks", "created_at", "donor tasks (reconcile L4)"),
    ("account_events", "ts", "donor timeline (L3)"),
    ("emails", "ts", "email ingest"),
]
FEED_STALE_DAYS = float(os.environ.get("AVANTI_FEED_STALE_DAYS", "3"))


def _feed_latest(table: str, col: str) -> str | None:
    """Newest write time in a derived table, or None if the table is absent/empty."""
    import sqlite3
    # Explicit close: `with sqlite3.connect(...)` does NOT close the handle, which is
    # how a prior fd leak broke the whole test suite (fixed in PR #214).
    con = sqlite3.connect(f"file:{webdb.DB_PATH}?mode=ro", uri=True)
    try:
        got = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        if not got:
            return None
        row = con.execute(f"SELECT MAX({col}) FROM {table}").fetchone()  # noqa: S608 — fixed names
        return row[0] if row else None
    finally:
        con.close()


def _age_days(stamp: str) -> float | None:
    try:
        # Feeds disagree on the separator: account_updates writes ISO with 'T',
        # emails writes '2026-09-22 07:37:42+00:00'. Accept both.
        dt = datetime.fromisoformat(str(stamp).strip().replace(" ", "T"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - dt).total_seconds() / 86400.0
    except Exception:  # noqa: BLE001
        return None


def probe_derived_feeds() -> dict:
    """Derived feeds the nightly pipeline writes. Down if any has not been written for
    FEED_STALE_DAYS — which is the only signal that distinguishes a run that did the
    work from a run that skipped a step and still exited 0."""
    stale, unknown, fresh = [], [], []
    for table, col, label in FEEDS:
        latest = _feed_latest(table, col)
        if latest in (None, ""):
            unknown.append(f"{label}: {table} missing or empty")
            continue
        age = _age_days(latest)
        if age is None:
            unknown.append(f"{label}: unparseable {col} {str(latest)[:32]!r}")
        elif age > FEED_STALE_DAYS:
            stale.append(f"{label}: last written {age:.1f}d ago ({str(latest)[:16]})")
        else:
            fresh.append(f"{label} {age:.1f}d")
    bad = stale + unknown
    if bad:
        return {"name": "Derived feeds (nightly pipeline)", "ok": False,
                "detail": f"{len(bad)} feed(s) not refreshing: " + "; ".join(bad)}
    return {"name": "Derived feeds (nightly pipeline)", "ok": True,
            "detail": f"{len(fresh)} feed(s) fresh (< {FEED_STALE_DAYS:g}d): " + ", ".join(fresh)}


# The golden student record (data-assistant analysis/golden-student-record/refresh.sh) is not a
# CRM feed, but this is the one nightly check that runs when the maintainer's Mac does not. The
# refresh runs there, on a personal gcloud login, and its own failure alert cannot fire when it
# never runs: from 2026-10-18 to 11-02 it published once and failed once, and TN's results (in the
# warehouse from 26 Oct) stayed out of every deck figure. Its stamp's `built_at` is the only signal
# that works whether the Mac was asleep, the login lapsed, or a sanity check refused to publish.
# Where the stamp lives: env AVANTI_GOLDEN_BUILD_JSON, else org config `golden_build_json`
# (a gs:// URI). Neither set (a fork, local dev) → the probe reports itself not configured.
def _golden_build() -> str:
    return os.environ.get("AVANTI_GOLDEN_BUILD_JSON") or org_config.get("golden_build_json", "") or ""


GOLDEN_STALE_DAYS = 2


def probe_golden_build() -> dict:
    name = "Golden student record (data-assistant refresh)"
    uri = _golden_build()
    if not uri:
        return {"name": name, "ok": True, "detail": "not configured (org config golden_build_json)"}
    from google.cloud import storage
    bucket, _, path = uri.removeprefix("gs://").partition("/")
    stamp = json.loads(storage.Client().bucket(bucket).blob(path).download_as_text())
    age = _age_days(stamp.get("built_at", ""))
    if age is None:
        return {"name": name, "ok": False,
                "detail": f"unparseable built_at {str(stamp.get('built_at'))[:40]!r} in {uri}"}
    if age > GOLDEN_STALE_DAYS:
        return {"name": name, "ok": False,
                "detail": f"last published {age:.1f}d ago ({stamp['built_at'][:16]} UTC). "
                          "Usually an expired gcloud login on the Mac that runs it: run `gcloud auth login`, "
                          "then ~/af/data-assistant/analysis/golden-student-record/refresh.sh"}
    return {"name": name, "ok": True,
            "detail": f"published {age:.1f}d ago, {stamp.get('rows', 0):,} rows"}


# Each cron chain and the hours within which a run must have STARTED (its schedule plus slack;
# vm/cron/crontab). A chain with no run in that window has stopped -- the shape of the 3-day
# pipeline outage in June, when cron silently lost the exec bit.
# Keys are the names guard.sh records: NAME = STATUS_NAME or CHAIN, so the nightly chain is
# "pipeline" (a "nightly" key alarmed "has not run for ever" on its first run, 23 Nov 2026).
# Each window must exceed the job's LONGEST gap between runs, not its average: committed_pickup
# runs 03:15/05:15/08:15/12:15 UTC, so its overnight gap is 15 h, and a 10 h window alarmed every
# morning at the 02:30 check (test_every_job_window_covers_its_longest_cron_gap).
JOB_WINDOWS_H = {"pipeline": 26, "money": 7, "checks": 13, "donor_files": 2, "google_contacts": 2,
                 "google_tasks": 1, "committed_pickup": 16, "summaries_refresh": 1,
                 "student_roster": 8 * 24 + 2}   # weekly
# job_runs name -> the crontab script that starts it (guard.sh records STATUS_NAME or CHAIN).
JOB_SCRIPTS = {"pipeline": "chains/nightly.sh", "money": "chains/money.sh", "checks": "chains/checks.sh",
               "donor_files": "tasks/donor_files_sync.sh", "google_contacts": "tasks/google_contacts_sync.sh",
               "google_tasks": "tasks/google_tasks_sync.sh", "committed_pickup": "tasks/committed_pickup.sh",
               "summaries_refresh": "tasks/summaries_refresh.sh", "student_roster": "tasks/student_roster.sh"}


def probe_scheduled_jobs() -> dict:
    """Read job_runs (every chain writes it, Nov 2026): a chain that FAILED in the last 24 h, or
    has not started within its window, is down. The step that broke and its error's last line
    are named, so the digest says what to fix."""
    import sqlite3
    from datetime import datetime, timedelta, timezone
    name = "Scheduled jobs (cron chains)"
    now = datetime.now(timezone.utc)
    with webdb._conn() as c:
        c.row_factory = sqlite3.Row
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='job_runs'").fetchone():
            return {"name": name, "ok": False, "detail": "no job_runs table: nothing is recording runs"}
        last = {r["job"]: r["s"] for r in c.execute(
            "SELECT job, MAX(started_at) s FROM job_runs WHERE step='' GROUP BY job")}
        since = (now - timedelta(hours=24)).isoformat()
        failed = c.execute(
            "SELECT run_id, job, started_at, error FROM job_runs WHERE step='' AND status='failed' "
            "AND started_at >= ? AND job != 'connector_health' "   # its own failure IS the alarm email
            "ORDER BY started_at DESC", (since,)).fetchall()
        problems, seen = [], set()
        for r in failed:   # newest first: report each chain's latest failure once
            if r["job"] in seen:
                continue
            seen.add(r["job"])
            step = c.execute("SELECT step, error FROM job_runs WHERE parent_id=? AND status='failed' "
                             "ORDER BY started_at LIMIT 1", (r["run_id"],)).fetchone()
            err = ((step["error"] if step else r["error"]) or "").strip().splitlines()[-1:] or [""]
            problems.append(f"{r['job']} failed {r['started_at'][:16]}"
                            + (f" at {step['step']}" if step else "") + f": {err[0][:120]}")
    for job, hours in JOB_WINDOWS_H.items():
        s = last.get(job)
        age = _hours_since(s) if s else None
        if age is None or age > hours:
            problems.append(f"{job} has not run for {'ever' if age is None else f'{age:.0f}h'} "
                            f"(expected within {hours}h)")
    if problems:
        return {"name": name, "ok": False, "detail": "; ".join(problems)}
    return {"name": name, "ok": True, "detail": f"{len(JOB_WINDOWS_H)} chains ran on time; none failed in 24h"}


# Registry — add a connector by appending its probe. Each probe must be self-contained and
# never raise (check() wraps it, but a probe should return its own failure dict for a clear
# message). Keep to feeds whose silent failure actually costs us data.
def probe_summaries() -> dict:
    """AI summaries: failure rate and overdue records (summaries.health owns the rule)."""
    return __import__("summaries").health()


PROBES = [probe_stripe_fc, probe_razorpay, probe_stripe_api, probe_gmail_tokens,
          probe_derived_feeds, probe_golden_build, probe_scheduled_jobs, probe_summaries]


def check() -> list[dict]:
    """Run every probe. A probe that raises despite its own guard is reported as down
    (loud, never swallowed) so a bug in a probe can't hide a dead connector."""
    results = []
    for p in PROBES:
        try:
            results.append(p())
        except Exception as e:  # noqa: BLE001
            results.append({"name": p.__name__, "ok": False,
                            "detail": f"probe crashed: {type(e).__name__}: {str(e)[:150]}"})
    return results


def _email_html(failures: list[dict], all_results: list[dict]) -> str:
    rows = "".join(
        f"<tr><td style='padding:4px 12px 4px 0;color:#c5221f;font-weight:600'>✗ {r['name']}</td>"
        f"<td style='padding:4px 0;color:#444'>{r['detail']}</td></tr>"
        for r in failures)
    ok_names = ", ".join(r["name"] for r in all_results if r["ok"]) or "—"
    return (
        "<div style='font-family:-apple-system,Segoe UI,Roboto,Arial,sans-serif;font-size:14px;color:#202124'>"
        f"<p><b>{len(failures)} CRM connector(s) need attention.</b></p>"
        f"<table style='border-collapse:collapse'>{rows}</table>"
        f"<p style='color:#777;font-size:12px;margin-top:16px'>Healthy: {ok_names}.<br>"
        "Checked nightly by <code>connector_health.py</code> (08:00 IST). "
        "This email only sends when something is failing.</p></div>")


def run_and_alert(dry: bool = False) -> dict:
    results = check()
    failures = [r for r in results if not r["ok"]]
    summary = {"checked": len(results), "failing": len(failures),
               "results": results, "ts": webdb.now_iso()}

    for r in results:
        print(f"  {'OK ' if r['ok'] else 'DOWN'}  {r['name']}: {r['detail']}")

    webdb.config_set(LAST_KEY, json.dumps(summary), "system")
    webdb.log("system", "connector-health", "check",
              f"checked={len(results)} failing={len(failures)}"
              + (" [" + "; ".join(r["name"] for r in failures) + "]" if failures else ""),
              "system")

    if failures and not dry:
        import email_common
        import receipts
        subject = f"⚠ CRM connectors: {len(failures)} failing — " \
                  + ", ".join(r["name"] for r in failures)
        to = ALERT_TO or org_config.get("alert_email", "")
        try:
            res = email_common.send_gmail(
                receipts.SENDER_EMAIL, to=to, subject=subject,
                html_body=_email_html(failures, results),
                from_name="Avanti CRM (monitoring)",
                token_slug=_token_slug(receipts.SENDER_EMAIL))
            summary["emailed"] = {"to": to, "result": res}
        except Exception as e:  # noqa: BLE001 — the alert falls back to Discord, and says so
            summary["emailed"] = {"to": to, "error": f"{type(e).__name__}: {e}"[:300]}
            summary["dm"] = _dm_fallback(subject, failures, summary["emailed"]["error"])
    return summary


def _dm_fallback(subject: str, failures: list[dict], why: str) -> dict:
    """The digest is mailed AS the receipts mailbox (receipts.SENDER_EMAIL), a mailbox this check also watches: when
    that token broke in Oct 2026, every morning's alert about the breakage failed with it. So a
    failed send DMs the same digest to the alert recipient's Discord account (team.discord_id). If that
    fails too it raises, and the run's job_runs row carries the error."""
    import email_sync
    to = ALERT_TO or org_config.get("alert_email", "")
    with webdb._conn() as c:
        row = c.execute("SELECT discord_id FROM team WHERE LOWER(email) = ? AND IFNULL(discord_id,'') <> ''",
                        (to.lower(),)).fetchone()
    if not row:
        raise RuntimeError(f"alert email failed ({why}) and {to} has no team.discord_id to DM")
    text = (f"{subject}\n" + "\n".join(f"✗ {r['name']}: {r['detail']}"[:300] for r in failures)
            + f"\n(Emailing this alert failed: {why[:150]})")[:1900]
    return {"to": row[0], "sent": email_sync.send_dm(row[0], text)}


if __name__ == "__main__":
    res = run_and_alert(dry="--dry" in sys.argv)
    print(json.dumps(res, indent=2, default=str))
    # A failing connector fails the run, so job_runs and the chain status say so too, not only
    # the digest email (it recorded "ok" on 22 Nov 2026 with the golden student record DOWN).
    for r in res.get("results") or []:
        if not r.get("ok"):
            print(f"CONNECTOR DOWN: {r.get('name')}: {r.get('detail')}", file=sys.stderr)
    sys.exit(1 if res.get("failing") else 0)
