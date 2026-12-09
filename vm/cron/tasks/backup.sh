#!/usr/bin/env bash
# Snapshot the DB to Google Drive. Runs last, after all writes.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) backup ==="
# Fails loudly now (the nightly chain fences it, so a failure is recorded without stopping
# anything). If it fails on permissions: share the Drive folder with
# the runner service account (client_email in GOOGLE_SERVICE_ACCOUNT_JSON).
./venv/bin/python backup_db_to_drive.py
