#!/usr/bin/env bash
# Put each opted-in user's open CRM tasks into their Google Tasks ("Avanti CRM" list), and mark a
# CRM task Done when it is ticked off in Google. See google_tasks_sync.py for the rules.
#
# Cheap when idle: one list call per user, and no write unless a task changed. Writes to Google
# only in production. One user's failure is logged with a traceback and the rest still run; the
# exit code is non-zero if any failed. Kill switch: app_config google_tasks_disabled = 1.
set -e; set -o pipefail
# guard.sh first: a single-run lock (a slow run must not overlap the next quarter-hour's, which
# would insert the same tasks twice) and the logs/google_tasks_last_status.json failure signal.
CHAIN=google_tasks . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
# lib.sh does not set AVANTI_ENV; this task runs only from the prod crontab, and production is what
# lets google_tasks_sync write to Google (anywhere else it only computes the plan).
export AVANTI_ENV=production
echo "=== $(date -u) google_tasks_sync ==="
run_step sync ./venv/bin/python google_tasks_sync.py sync
chain_ok
