# VM cron module

Everything scheduled on the CRM VM lives here — one place, tracked in git.

Cron runs **chains** (`chains/`); each chain runs single-purpose **tasks** (`tasks/`) in
dependency order. Ordering is guaranteed by the chain, not by guessing cron times.

## Schedule (`crontab`)

| Time (UTC) | Chain | Tasks, in order |
|---|---|---|
| `01:00`, `07:00`, `13:00`, `19:00` | [`money`](chains/money.sh) | `bank_pull` → `razorpay_pull` → `stripe_pull` → `chariot_pull` → `reconcile` → `receipts_autogen` |
| `01:30`, `13:30` | [`checks`](chains/checks.sh) | `checks_enrich` → `donor_hints` |
| `21:30` (03:00 IST) | [`nightly`](chains/nightly.sh) | `pipeline` → `master_photos` → `promote_discoveries` → `media_library` → `last_contact` → `link_orphans` → `signature_enrich` → `renewal_tasks` → `summaries` → `backup` |
| `:15` hourly | — ([`committed_pickup`](tasks/committed_pickup.sh), standalone) | load the daily Budget connector pull (`grant_utilisation_fy*.txt`, `budget_utilisation.py --pickup`) from `/data/budget_exports/` **if it changed** (md5 in `app_config`); the Mac drops it each morning. Feeds the grant page's Budget section and the Committed line budgets behind Giving's Budget flags. (The hand-exported Committed CSV it also loaded is retired, 18 Dec 2026.) |
| `:35` hourly | — ([`google_contacts_sync`](tasks/google_contacts_sync.sh), standalone) | pull each connected user's Google Contacts into their private CRM book (full on first run, then incremental via Google's sync token), then push every CRM contact into their "Avanti CRM" group — a dry run (writes nothing) until an admin switches that user `live`. Kill switch: `app_config google_sync_disabled=1`. |
| Sun `04:00` | — ([`student_roster`](tasks/student_roster.sh), standalone) | refresh the Student stories roster (warehouse grade 11-13 students → `gs://…/student_stories/roster.parquet`) with the CRM's service account. Refuses a short roster. |
| every 10 min | — ([`summaries_refresh`](tasks/summaries_refresh.sh), standalone) | rewrite the AI summary of a record whose notes changed or that a person corrected (`summaries.py --dirty`), at most once per record per 10 minutes. Off until `app_config summaries_nightly = 1`. |
| `:05/:20/:35/:50` | — ([`google_tasks_sync`](tasks/google_tasks_sync.sh), standalone) | push each opted-in user's open CRM tasks into their Google Tasks "Avanti CRM" list (create / update / tick off / delete), and mark a CRM task Done when it is ticked off in Google. Opt-in list: `google_tasks_sync.USERS` or env `AVANTI_GTASKS_USERS`. Writes nothing when nothing changed. Kill switch: `app_config google_tasks_disabled=1`. |

Money is 6-hourly and checks 12-hourly (time-sensitive); the heavy pipeline + donor LLM
enrichment run once nightly. Staggered so no two heavy runs overlap on the 1 GB VM.

**No task searches people's mail for paperwork (Dec 2026).** 80G receipts, cheque scans, Fidelity reports,
the weekly donation report and grant documents are searched for only when an admin presses it
([`mail_searches.py`](../../mail_searches.py)). Only the nightly `pipeline` reads inboxes. `last_contact` reads
the donor emails it stored, and `signature_enrich` opens those same emails by id; neither searches.

**Cron is the only scheduler (Nov 2026).** The web server used to run its own daily pass at
05:30 IST. Its jobs are now steps in these chains, called as `python -m housekeeping step <name>`:
`80g_receipts` and `india_provisional` in the money chain (after razorpay), `us_giving_receipts` and `fundraiser_digest` there too (after stripe; the first retries AF USA giving-page receipts and sends the tax receipt for bank transfers that cleared, the second's 13:00 UTC run sends organisers' evening summaries); `refresh`, `instructions`, `calendar`,
`comms_classify`, `engagement`, `student_stories`, `renewal_tasks`, `dossiers` and `summaries` in
the nightly chain (`summaries` does nothing until `app_config summaries_nightly = 1`). Its Razorpay/Stripe pulls were dropped: the money chain already makes them. The web
process keeps only its startup refresh. Everything finishes well before the India workday
(~09:00 IST = 03:30 UTC). `connector_health` reads `job_runs` and reports any chain that failed
in the last 24 h or has not started within its window (`JOB_WINDOWS_H`).

## Tasks (`tasks/`) — one job each

`bank_pull` (Stripe FC → Chase credits) · `razorpay_pull` (India donations) · `stripe_pull` (Stripe charges, incl. the /give page and bank transfers still clearing) ·
`chariot_pull` (DAF and workplace gifts held in Chariot → AF USA gifts; needs secret `avanti-crm-chariot`) ·
`reconcile` (relink deposits + create Individual accounts) · `receipts_autogen` (file receipt PDFs ahead of sending) · `checks_enrich` (OCR + set payer/scan-link) · `donor_hints` (suggest a donor for untagged AF USA credits from the cheque scans; writes `tag_hint` only) · `pipeline`
(Gmail/Cal/Discord → derived, SAFE-FLOW `/tmp` mirror) · `master_photos` (comms photo master folder → Field-stream albums) · `promote_discoveries` ·
`media_library` · `last_contact` · `link_orphans` · `signature_enrich` ·
`backup` (DB → Drive, last).

Each task is standalone-runnable for debugging: `./tasks/reconcile.sh`.

## Failure signal + single-run lock (every chain)

Each chain sources **[`guard.sh`](guard.sh)** FIRST (before `lib.sh`/creds), which gives it:
- a **non-blocking single-run lock** (`/tmp/avanti-<chain>.lock`) — a second concurrent run of the
  same chain exits cleanly instead of ballooning memory on the 1 GB VM (a double nightly locked
  everyone out of sshd once);
- a **machine-readable status file** `logs/<name>_last_status.json` (`{"ok",exit_code,"step","at"}`),
  rewritten on every run — the `step` names which task died;
- a **dead-man ping** to a per-chain healthchecks.io-style URL: the base URL on success, `…/fail` on
  any task's non-zero exit. **No-op until the URL is set**, so nothing breaks before the monitor exists.

Wire the external monitor (owner-gated — needs a healthchecks.io account) by adding one env var per
chain to `vm_secrets`; each maps to `<NAME>_HEALTHCHECK_URL`:

| Chain | Env var | Status file |
|---|---|---|
| `money` | `MONEY_HEALTHCHECK_URL` | `logs/money_last_status.json` |
| `checks` | `CHECKS_HEALTHCHECK_URL` | `logs/checks_last_status.json` |
| `nightly` | `PIPELINE_HEALTHCHECK_URL` | `logs/pipeline_last_status.json` |

(`nightly` keeps the `pipeline` name for back-compat.) Test the path without a real run:
`PIPELINE_SELFTEST=fail PIPELINE_STATUS_FILE=/tmp/s.json bash chains/money.sh` → writes `ok:false,
step:"selftest"`. Covered by `tests/test_pipeline_failure_signal.py` (all three chains).

## Files
- **[`crontab`](crontab)** — the schedule (source of truth). Edit here; never `crontab -e` on the VM.
- **[`install_crontab.sh`](install_crontab.sh)** — installs `crontab` on the VM (backs up the old one). Run after `./deploy.sh`.
- **[`guard.sh`](guard.sh)** — per-chain lock + failure signal + dead-man ping (see above). **Sourced**, not executed — stays git `100644`.
- **[`lib.sh`](lib.sh)** — shared env (cwd, SQLite path, GCS bucket, `PYTHONPATH`, service-account JSON, `vm_secrets`). Guarded so a chain fetches secrets once and its child tasks inherit them.

## Adding / changing a job
1. Add a single-purpose script in `tasks/` (source `lib.sh`; keep it git `100755`).
2. Add it to the right chain in `chains/` (order = dependency).
3. Adjust `crontab` if the schedule changes.
4. Ship: `./deploy.sh`, then on the VM `./vm/cron/install_crontab.sh`.

## Rules learned the hard way
- Task/chain shells must be git `100755` — a `100644` gets its `+x` stripped on deploy and the job silently dies (`git ls-files -s vm/cron`). `deploy.sh` also re-`chmod +x`es them.
- The `pipeline` task never writes `/data` — it runs against a throwaway `/tmp` mirror (writing `/data` corrupted prod once). See the SAFE-FLOW note in `tasks/pipeline.sh`.
- Loaders that write `/data/crm.sqlite` are **upsert-only, never delete** (see the root `CLAUDE.md`).
- Nothing here posts to Discord — the automated digest was retired July 2026.
- There is **no cash-flow-sheet → grants/reporting sync** — grants and grant reporting are DB-managed (edited in the web app). That sync was removed July 2026.

## Run log and fencing (Nov 2026)

- **Every run is recorded in `job_runs`** (live DB, `job_runs.py`). Each chain or guarded task
  gets one row, and each `run_step` / `fenced` step a child row: start, seconds, ok / failed /
  skipped, the step's last output line, and its stderr tail on failure. Pipeline steps and the
  web app's housekeeping steps write rows too.
- **What ran in the last 24 hours:**
  `./venv/bin/python job_runs.py report --hours 24`, or query `job_runs` through the
  connector.
- **Fencing.** Every step in the money, checks and nightly chains is `fenced`: a failure is
  recorded, the chain carries on (so the backup always runs), and the chain fails at the end
  naming the failed steps. `donor_files_sync`, `committed_pickup` and `connector_health` now run
  under `guard.sh` too. The `|| echo` swallows are gone.
- **`detect_comms` retired** from the nightly chain (22 Nov 2026). Its suggestions were almost
  never used (1 of 368 marked done). `detectCommsEngagements` remains an on-demand RPC.
- **`run_all.sh`** runs every routine once, sequentially, through the same scripts cron uses.
  Use it to take a full measurement.
