#!/usr/bin/env bash
# Every 10 minutes: rewrite the AI summary of a record whose notes changed (added, pinned,
# edited, deleted), whose grant notes / MoU summary were edited, or that a person corrected.
# At most once per record per 10 minutes and 20 records a tick; the web request that made the
# change never waits on Gemini. Off until app_config summaries_nightly = 1 (summaries.py).
set -e; set -o pipefail
CHAIN=summaries_refresh . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
run_step refresh ./venv/bin/python summaries.py --dirty
chain_ok
