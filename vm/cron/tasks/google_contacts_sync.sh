#!/usr/bin/env bash
# Pull every connected user's Google Contacts into their private CRM address book, then push
# every CRM contact into their "Avanti CRM" group (the internal PLAN-google-contacts-sync doc, not in this repo).
#
# Pull: a user's first run is a full pull that replaces their private book; later runs are
# incremental (Google's sync token). Push: a dry run that writes nothing to Google until an admin
# switches that user live (google_sync_state.live); live runs write at most 1,000 contacts per user
# per hour, and never delete. One user's failure is recorded in google_sync_state and the rest
# still run; the exit code is non-zero if any failed.
# Kill switch: app_config google_sync_disabled = 1.
set -e; set -o pipefail
# guard.sh first: a single-run lock (an overrunning hour must not push alongside the next one —
# both would read the book before either created, and create the same contact twice) and the
# logs/google_contacts_last_status.json failure signal.
CHAIN=google_contacts . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
# lib.sh does not set AVANTI_ENV; this task runs only from the prod crontab, and production is what
# lets google_contacts write to a live user's book (outside it the client is read-only).
export AVANTI_ENV=production
echo "=== $(date -u) google_contacts_sync ==="
run_step sync ./venv/bin/python google_contacts.py sync
chain_ok
