#!/usr/bin/env bash
# Refresh the Student stories roster: every grade 11-13 student in the warehouse → the CRM's
# private bucket (student_stories.ROSTER_KEY), which the nightly story matching reads. Weekly
# (Sun 04:00 UTC): new students showed "Not found" until someone re-ran push-roster from a
# laptop by hand (the roster sat at 29 Sep for two months). Uses the CRM's service account,
# which has BigQuery Data Viewer + Job User. Refuses to upload a short roster (non-zero exit).
set -e; set -o pipefail
CHAIN=student_roster . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) student_roster ==="
run_step push_roster ./venv/bin/python student_stories.py push-roster
chain_ok
