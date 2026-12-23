#!/usr/bin/env bash
# Classified donor files → the empty links on the grant. Reads the CRM and Drive, never a mailbox: gathering
# emailed paperwork into Drive runs when an admin presses it (mail_searches.py, `grant_documents`).
#
# AVANTI_SQLITE_PATH must not be dropped: bare, webdb reads data/tables/crm.sqlite — a stale mirror
# whose grants all have a blank status — so gap_map() finds nothing and the run prints a confident
# "0 open field(s)" and exits happy.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) doc_sweep ==="

export AVANTI_SQLITE_PATH=/data/crm.sqlite

# Fill empty grant fields from documents the classifier has already read. Writes go through
# writeGrantFields, so every one lands in the change log with the reason it was chosen; a field
# a human has already filled is left alone.
./venv/bin/python doc_sweep.py --link --apply
