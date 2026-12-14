#!/usr/bin/env bash
# DAF and workplace-giving gifts held in Chariot → AF USA gifts (chariot_api_import.py). Insert-only;
# the reconcile that runs next links them to the Chase credit of the transfer out of Chariot.
# Reports "not configured" until the secret avanti-crm-chariot holds Chariot's API key.
# Exits 1 when the API fails or a gift was canceled in Chariot after it was imported.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) chariot_pull ==="
./venv/bin/python chariot_api_import.py
