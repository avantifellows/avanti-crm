#!/usr/bin/env bash
# Pick up a new budget-app Committed export dropped at /data/budget_exports/.
#
# The budget app serves the two Allocated measures over its API but not Committed, so
# The maintainer's Mac downloads the Grant CSV (monthly) each morning and copies it here. This task
# is what loads it, through the same reviewed loader a human runs with --allocations: the
# Mac runs no database write. Stopgap until the budget app adds a Committed endpoint
# (the CTO) — then the nightly /admin/refresh pull does it and this task goes.
#
# Cheap when idle: an unchanged file costs one md5 and writes nothing. A file that fails
# validation is refused loudly (non-zero exit), the previous allocations are kept, and the
# next tick retries once a good file lands.
set -e; set -o pipefail
CHAIN=committed_pickup . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) committed_pickup ==="
fenced pickup ./venv/bin/python budget_api.py --allocations-pickup
# The daily Budget connector pull (actuals + projection per grant, line and expense head) lands
# beside it; same posture: md5-gated, refused loudly if it does not check out (budget_utilisation.py).
# Fenced, so a refused file of one kind never stops the other loading.
fenced utilisation ./venv/bin/python budget_utilisation.py --pickup
chain_ok
