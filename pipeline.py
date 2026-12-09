#!/usr/bin/env python3
"""Avanti CRM pipeline orchestrator.

Single entry point that runs every refresh step in order. Replaces the old
255-line run_pipeline.sh: ordering, env gates, the weekend Discord rule and
per-step error handling now live here as one readable Python file.

Each step is a thin wrapper that imports its module and calls the module's
entrypoint (`main()` / `pull()` / async `main()`). The step *modules* are left
intact and importable — the test suite and bot.py import their helper
functions directly, so nothing is absorbed or deleted here.

Step contract:
  * required=True   → failure aborts the pipeline (old bash had no `|| echo`).
  * required=False  → failure is logged and the run continues, then exits 1 (since Nov 2026;
                      it used to exit 0, so a failed GCS pull/push/refresh ran green).
  * gate(callable)  → step only runs when the gate returns True (env / files);
                      a falsey gate prints a SKIPPED line, like the old script.

Usage:
  python pipeline.py                 # full run
  python pipeline.py --list          # print the plan, run nothing
  python pipeline.py --dry-run       # show what *would* run given current env
  python pipeline.py --only 7,7a3    # run just these step ids
  python pipeline.py --from 7        # run from this step id to the end
"""

from __future__ import annotations

import job_runs
import argparse
import glob
import os
import sys
import traceback
from datetime import datetime, timezone
from constants import secret_path

HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# stdout/stderr tee → logs/pipeline_<ts>.log  (replaces bash `exec > >(tee)`)
# ---------------------------------------------------------------------------
class _Tee:
    def __init__(self, *streams):
        self._streams = streams

    def write(self, data):
        for s in self._streams:
            s.write(data)
            s.flush()

    def flush(self):
        for s in self._streams:
            s.flush()


def _start_logging() -> str:
    os.makedirs(os.path.join(HERE, "logs"), exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = os.path.join(HERE, "logs", f"pipeline_{ts}.log")
    fh = open(path, "a", buffering=1)
    sys.stdout = _Tee(sys.__stdout__, fh)
    sys.stderr = _Tee(sys.__stderr__, fh)
    return path


# ---------------------------------------------------------------------------
# gate helpers (env flags + file presence)
# ---------------------------------------------------------------------------
def _skip(name: str) -> bool:
    return os.environ.get(f"SKIP_{name}", "0") == "1"


def _env(name: str) -> bool:
    return bool(os.environ.get(name))


def _has_mail_creds() -> bool:
    return os.path.exists(secret_path("service_account.json")) or os.path.exists(secret_path("credentials.json"))


def _has_llm() -> bool:
    """Step 7f needs *an* LLM, not specifically Claude.

    Gating it on ANTHROPIC_API_KEY alone is why reconcile silently skipped on the
    VM from 2026-07-14 to 2026-09-22 — 70 days in which the donor timeline kept
    arriving and nothing turned it into tasks/updates. Prod has no Anthropic key
    (it is OPTIONAL/best-effort in vm/vm_secrets.py); what it has is a
    Vertex-enabled metadata service account. reconcile now routes through
    llm_utils.llm_complete, which prefers Gemini and falls back to Claude, so the
    gate has to ask the same question that function does."""
    try:
        import llm_utils
        return llm_utils.gemini_available()
    except Exception as e:  # noqa: BLE001
        print(f"  gemini availability check failed: {type(e).__name__}: {e}", file=sys.stderr)
        return False


# ---------------------------------------------------------------------------
# step runners — import the module lazily, call its entrypoint
# ---------------------------------------------------------------------------
def _call_main(modname: str):
    mod = __import__(modname)
    mod.main()


def _call_fn(modname: str, fnname: str):
    """Call a named entrypoint in a themed module (e.g. webdata.run_todos)."""
    mod = __import__(modname)
    getattr(mod, fnname)()


def _call_main_argv(modname: str, argv: list[str]):
    """For argparse-based mains (gmail_pull, calendar_pull)."""
    mod = __import__(modname)
    saved = sys.argv
    sys.argv = [f"{modname}.py", *argv]
    try:
        mod.main()
    finally:
        sys.argv = saved


def _gcs(mode: str):
    """0a / 9 are required, so one transient GCS error would cost the whole night: retry once."""
    import time

    import gcs_sync
    fn = gcs_sync.pull if mode == "pull" else gcs_sync.push
    try:
        fn()
    except Exception as e:  # noqa: BLE001 — retried once, then raised (the step fails loudly)
        print(f"  GCS {mode} failed ({type(e).__name__}: {e}); retrying in 30s", flush=True)
        time.sleep(30)
        fn()


def _notify_web():
    """After the derived parquet is in GCS, ping the web app to re-import it
    immediately (instead of waiting for its daily tick)."""
    import requests
    tok = os.environ.get("AVANTI_ADMIN_TOKEN", "")
    url = os.environ.get("AVANTI_WEB_BASE_URL", "https://crm.avantifellows.org").rstrip("/") + "/admin/refresh"
    r = requests.post(url, headers={"X-Admin-Token": tok}, timeout=180)
    r.raise_for_status()
    print("  web refresh:", r.json())


# ---------------------------------------------------------------------------
# the plan — order + gates mirror the former run_pipeline.sh exactly
# ---------------------------------------------------------------------------
class Step:
    __slots__ = ("id", "label", "fn", "required", "gate", "skip_msg")

    def __init__(self, id, label, fn, required=False, gate=None, skip_msg=None):
        self.id = id
        self.label = label
        self.fn = fn
        self.required = required
        self.gate = gate
        self.skip_msg = skip_msg


STEPS: list[Step] = [
    # 0a / 9 / 9b are REQUIRED (Nov 2026): a failed pull means the run works on stale state, a
    # failed push or refresh means nothing it built reaches prod -- each must stop the run and
    # fail it, not print a warning under a green exit. They still skip (gate) off-prod.
    Step("0a", "GCS pull", lambda: _gcs("pull"), required=True, gate=lambda: _env("AVANTI_GCS_BUCKET")),

    Step("1", "Gmail pull (incremental)",
         lambda: _call_main_argv("gmail_pull", ["--since-last-run"]),
         required=True, gate=lambda: not _skip("GMAIL") and _has_mail_creds(),
         skip_msg="no service_account.json / credentials.json (SKIP_GMAIL or missing creds)"),
    Step("1c", "Google Calendar pull (incremental)",
         lambda: _call_main_argv("calendar_pull", ["--since-last-run"]),
         gate=lambda: not _skip("CALENDAR") and _has_mail_creds(),
         skip_msg="SKIP_CALENDAR or no creds (events → grant_meetings ingested web-side)"),

    Step("2", "Discord pull + summarize", lambda: _call_fn("ingest", "run_batch_summarize"),
         required=True, gate=lambda: not _skip("DISCORD"), skip_msg="SKIP_DISCORD=1"),
    Step("2b", "Comms Streams pull (#field-photos → comms_posts)",
         lambda: _call_fn("comms_pull", "pull"),
         gate=lambda: not _skip("DISCORD") and not _skip("COMMS"), skip_msg="SKIP_DISCORD/SKIP_COMMS"),

    # ---- rebuild block (SKIP_REBUILD=1 skips all of these) ----
    # The CRM web app (SQLite) is the source of truth for accounts/contacts/
    # grants. Step 3 projects the canonical master tables into the pipeline's
    # parquet schema (inverse of the old CSV build) so donors created/edited in
    # the web app are visible to matching/timeline/reconcile. The former CSV
    # builders (build_crm, build_af_usa, fix_classifications, user-corrections,
    # patch) are retired; grants are CRM-owned and re-derived into account
    # rollups by the export.
    Step("3", "Export accounts + contacts from CRM (source of truth)",
         lambda: _call_fn("webdb", "export_canonical_to_parquet"),
         required=True, gate=lambda: not _skip("REBUILD"), skip_msg="SKIP_REBUILD=1"),
    Step("3d", "Ingest cashflows + consolidated budgets (read-only)",
         lambda: _call_fn("build_model", "run_build_finance"),
         gate=lambda: not _skip("REBUILD"), skip_msg="SKIP_REBUILD=1"),
    Step("6", "Enrich blank legal_name + domain on CRM accounts",
         lambda: _call_fn("build_model", "run_enrich_accounts"),
         required=True, gate=lambda: not _skip("REBUILD"), skip_msg="SKIP_REBUILD=1"),

    # ---- always-on enrichment / derived tables ----
    Step("7", "Match emails to accounts", lambda: _call_fn("link_profiles", "run_process_emails"), required=True),
    Step("7a", "Enrich contact list from email senders/recipients",
         lambda: _call_fn("link_profiles", "run_enrich_contacts_from_emails")),
    Step("7a1", "Tag contacts to accounts by email domain (idempotent)",
         lambda: _call_main("apply_contact_links")),
    Step("7a2", "Contact + account comm activity (last contact / by / status)",
         lambda: _call_fn("link_profiles", "run_build_activity")),
    Step("7a3", "Per-entity activity feed (last 10 emails per account/contact)",
         lambda: _call_fn("link_profiles", "run_build_activity_feed")),
    Step("7c", "30-day retention cleanup", lambda: _call_main("cleanup"), required=True),
    # Step 7d (discord_in action-extract LLM → donor_log) retired: reconcile
    # (L4) now extracts structured tasks/updates from the unified timeline.
    # Step 7e (build_profile → donor_profile.parquet) retired: its output had
    # no consumers. Step 7d2 (#fundraising-crm-bot reply parser) retired:
    # unresolved items are now triaged as tasks in the web app (server.resolveTagging),
    # not posted to Discord and answered by reply.
    Step("7e2", "Build unified account-event timeline (L3)",
         lambda: _call_fn("account_events", "run_build")),
    Step("7f", "Reconcile donor tasks from timeline (L4)",
         lambda: _call_fn("reconcile", "run"),
         gate=_has_llm,
         skip_msg="Gemini not configured (no Vertex/ADC creds or project)"),
    # 7g (concerns.py, the Giving concern) and 7h (briefs.py, the account page's status brief)
    # retired in Dec 2026: the AI account summary (summaries.py) carries both, the concern as
    # its most serious flagged open item (the internal PLAN-summaries doc §7, not in this repo).

    Step("8", "Build account brief", lambda: _call_fn("link_profiles", "run_account_brief"), required=True),
    Step("8b", "Per-entity summaries (Gemini for active accounts)",
         lambda: _call_fn("webdata", "run_summaries")),
    # Step 8c ("Auto-todos (unanswered email)", webdata.run_todos) was RETIRED in
    # September 2026. It wrote the `todos` table, which server.getTodos stopped reading
    # when account_tasks superseded it — 1,481 rows a night no view could show. Tasks now
    # come from getTodos' own lanes; nothing replaces this step.
    Step("8c1", "Build discoveries (new accounts/contacts to triage)",
         lambda: _call_fn("webdata", "run_build_discoveries")),
    Step("8a", "Detect unclear items → open questions", lambda: _call_fn("webdata", "run_detect_questions")),
    # No automated Discord push. The nightly team digest, per-owner DMs, and the
    # pipeline-failure DM (all in the deleted notify.py) were removed in FIX-PLAN
    # PR-D1 — the CRM makes no scheduled Discord writes. The pipeline-failure
    # signal moves to a non-Discord channel in PR-4A. Custom on-demand thread
    # messages (PR-D2) reuse server._post_discord_channel.
    # Retired Nov 2026 (spec the internal PLAN-summaries doc §12), each with no reader and two of them REQUIRED,
    # so their failure stopped the night before the push: 7b daily snapshots (data/snapshots/),
    # 8' markdown dossiers (dossiers/*.md), 8e/9 the SQLite mirror export (a /tmp file deleted
    # by the next run). The in-app dossier is housekeeping's recomputeDossiers, not 8'.
    Step("9", "GCS push", lambda: _gcs("push"), required=True, gate=lambda: _env("AVANTI_GCS_BUCKET")),
    Step("9b", "Trigger web app refresh (re-import derived from GCS)", _notify_web, required=True,
         gate=lambda: _env("AVANTI_GCS_BUCKET") and _env("AVANTI_ADMIN_TOKEN"),
         skip_msg="no GCS bucket / AVANTI_ADMIN_TOKEN"),
]


# ---------------------------------------------------------------------------
# driver
# ---------------------------------------------------------------------------
def _select(steps: list[Step], only: str | None, frm: str | None) -> list[Step]:
    if only:
        ids = {s.strip() for s in only.split(",")}
        return [s for s in steps if s.id in ids]
    if frm:
        idx = next((i for i, s in enumerate(steps) if s.id == frm), None)
        if idx is None:
            sys.exit(f"--from: no step id '{frm}'")
        return steps[idx:]
    return steps


# Steps that are gated but are expected to run on a healthy prod host. A skip here is
# not routine — it is the shape of the 70-day reconcile outage, where 7f printed
# SKIPPED every night and the run still exited 0. SKIP_* env vars are deliberate
# operator choices and are not listed.
EXPECTED_STEPS = {"1", "2", "2b", "7f", "9", "9b"}


def _report_skips(steps: list[Step], skipped: list[str]) -> None:
    """Say at the END of the run which steps did not run, and shout if one of them was
    expected. The per-step SKIPPED lines already exist but scroll past in a 2,000-line
    log; nothing aggregated them, so `7f SKIPPED (no ANTHROPIC_API_KEY)` went unread for
    70 nights while the chain reported success."""
    if not skipped:
        return
    print(f"\n--- {len(skipped)} step(s) skipped this run ---")
    for line in skipped:
        print(f"    {line}")
    ran = {s.id for s in steps}
    missed = sorted(i for i in EXPECTED_STEPS & ran
                    if any(line.startswith(f"[{i}] ") for line in skipped))
    if missed:
        print(f"!!! EXPECTED step(s) SKIPPED: {', '.join(missed)} — this run produced no "
              f"output for them. A skip is not a failure, so the exit code stays 0; "
              f"connector_health's derived-feed probe is what alerts on the consequence.")


def run(steps: list[Step], dry: bool = False) -> int:
    rc = 0
    skipped: list[str] = []
    for s in steps:
        gated = s.gate is not None and not s.gate()
        if gated:
            print(f"--- [{s.id}] {s.label} — SKIPPED ({s.skip_msg or 'gate off'}) ---")
            skipped.append(f"[{s.id}] {s.label} — {s.skip_msg or 'gate off'}")
            if not dry:
                job_runs.skip("pipeline", s.skip_msg or "gate off", step=f"[{s.id}] {s.label}",
                              parent_id=os.environ.get("JOB_PARENT", ""))
            continue
        print(f"\n--- [{s.id}] {s.label} ---")
        if dry:
            print("    (dry-run)")
            continue
        try:
            # Each step is a row in job_runs (live DB, even though this run's SQLite is the /tmp
            # mirror): start, seconds, ok/failed, and the traceback when it failed.
            with job_runs.track("pipeline", f"[{s.id}] {s.label}") as jr:
                out = s.fn()
                if out is not None:
                    jr.summary = repr(out)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # noqa: BLE001
            if s.required:
                print(f"  ✗ REQUIRED step [{s.id}] failed: {type(e).__name__}: {e}", file=sys.stderr)
                traceback.print_exc()
                return 1
            print(f"  ({s.label} failed, continuing — {type(e).__name__}: {e})", file=sys.stderr)
            traceback.print_exc()
            # An optional step's failure used to leave rc at 0 ("rc = rc or 0"), so a failed GCS
            # pull, push or web refresh ran green. The run still continues, but now exits 1, and
            # the nightly chain (which fences each step) records it and fails at the end.
            rc = 1
    _report_skips(steps, skipped)
    return rc


def main() -> int:
    ap = argparse.ArgumentParser(description="Avanti CRM pipeline orchestrator")
    ap.add_argument("--list", action="store_true", help="print the plan and exit")
    ap.add_argument("--dry-run", action="store_true", help="show what would run, execute nothing")
    ap.add_argument("--only", help="comma-separated step ids to run (e.g. 7,7a3)")
    ap.add_argument("--from", dest="frm", help="run from this step id to the end")
    args = ap.parse_args()

    os.chdir(HERE)
    # Google Sheets fully removed from the nightly job: the web app reads
    # SQLite/parquet, and any sheet read is now a manual ondemand/ script.
    steps = _select(STEPS, args.only, args.frm)

    if args.list:
        for s in steps:
            req = "req" if s.required else "opt"
            print(f"  [{s.id:<8}] ({req}) {s.label}")
        return 0

    log = _start_logging()
    print(f"=== Avanti CRM pipeline started {datetime.now(timezone.utc).isoformat()} ===")
    print(f"    log: {log}")
    rc = run(steps, dry=args.dry_run)
    print(f"\n=== Pipeline complete {datetime.now(timezone.utc).isoformat()} (rc={rc}) ===")
    return rc


if __name__ == "__main__":
    sys.exit(main())
