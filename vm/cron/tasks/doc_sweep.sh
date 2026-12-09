#!/usr/bin/env bash
# Emailed donor paperwork → Drive → (the hourly classifier) → linked on the grant.
#
# LINK FIRST, THEN GATHER — deliberately, and it is not the order you would guess. A gathered
# document is useless until something has read and typed it, and that is donor_files_sync's job
# on its own hourly tick. So each night links whatever became classified since yesterday, and
# then gathers the newest arrivals for tomorrow. Doing it the other way round would gather and
# immediately try to link files that have no description yet, and link nothing.
#
# --rescan is REQUIRED and not optional decoration. doc_sweep caches the mailbox scan per mailbox
# in ~/doc_sweep_state.json with no notion of when it ran, so a nightly without it would replay
# the first night's hits forever and quietly stop finding new mail.
#
# AVANTI_SQLITE_PATH is the other one that must not be dropped: bare, webdb reads
# data/tables/crm.sqlite — a stale mirror whose grants all have a blank status — so gap_map()
# finds nothing and the run prints a confident "0 open field(s)" and exits happy.
#
# Bounded on purpose. This box has ~970MB and the web app holds most of it; the 365-day backfill
# that built this corpus was run on a laptop for exactly that reason. Three days of attachments
# is small, and --limit is the fuse if a mailbox suddenly is not.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) doc_sweep ==="

export AVANTI_SQLITE_PATH=/data/crm.sqlite

# Fill empty grant fields from documents the classifier has already read. Writes go through
# writeGrantFields, so every one lands in the change log with the reason it was chosen; a field
# a human has already filled is left alone.
LINK_RC=0
./venv/bin/python doc_sweep.py --link --apply || LINK_RC=$?

# Pull the last few days of emailed paperwork into Drive. Everything here faces the screen first
# — the deterministic PII gates, then the document's own text — so a payslip cannot reach a
# donor folder.
./venv/bin/python doc_sweep.py --gather --apply --since-days 3 --rescan --limit 40
# A failed link step no longer disappears behind an echo: gather still ran, then this fails.
exit "$LINK_RC"
