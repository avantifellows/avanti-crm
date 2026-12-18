#!/usr/bin/env bash
# Pick up the daily Budget connector pull dropped at /data/budget_exports/ by the maintainer's
# Mac: actuals + projection per grant, line and expense head, and the donor line budgets that
# become grant_allocations' Committed measure (budget_utilisation.py). The Mac runs no database
# write; this loads the file through reviewed code. (Until 18 Dec 2026 it also loaded a
# hand-exported Committed CSV; that export is retired.)
#
# Cheap when idle: an unchanged file costs one md5 and writes nothing. A file that fails
# validation is refused loudly (non-zero exit), the previous snapshot is kept, and the next
# tick retries once a good file lands.
set -e; set -o pipefail
CHAIN=committed_pickup . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) committed_pickup ==="
fenced utilisation ./venv/bin/python budget_utilisation.py --pickup
chain_ok
