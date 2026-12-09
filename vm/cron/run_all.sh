#!/usr/bin/env bash
# Run EVERY scheduled routine once, in a sensible order, so job_runs captures a full picture of
# what each one does, how long it takes and what fails. Each routine is the same script cron
# runs, so this exercises exactly the production path (locks, guard, fencing, logging).
#
#   ssh <vm> 'cd /opt/avanti-crm && nohup ./vm/cron/run_all.sh > logs/run_all.log 2>&1 &'
#   ./venv/bin/python job_runs.py report --hours 6        # afterwards
#
# Sequential on purpose: they share one 4 GB box with the web app. A routine that fails does not
# stop the rest; the script exits non-zero at the end if any did. Takes roughly 3-4 hours.
set -u
cd "$(dirname "$0")/../.."
C=vm/cron
FAILED=""
run() { echo "=== $(date -u +%FT%TZ) run_all: $1 ==="; "$@" || FAILED="$FAILED $1"; }

run $C/chains/money.sh
run $C/chains/checks.sh
run $C/tasks/committed_pickup.sh
run $C/tasks/google_contacts_sync.sh
run $C/tasks/google_tasks_sync.sh
run $C/tasks/donor_files_sync.sh
run $C/chains/nightly.sh
# (The web app's daily housekeeping is now steps in the money and nightly chains, Nov 2026.)
run $C/tasks/connector_health.sh

echo "=== $(date -u +%FT%TZ) run_all done; failed:${FAILED:- none} ==="
[ -z "$FAILED" ]
