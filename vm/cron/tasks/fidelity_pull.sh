#!/usr/bin/env bash
# Read the oldest new Fidelity Charitable Grant Details Report (one per run) from the AF USA mailbox → DAF gifts
# (fidelity_email_import.py). The reports are Microsoft-encrypted; each new one costs one
# passcode email in that mailbox (org config fidelity_mailbox). Insert-only; when it adds gifts it runs the
# reconcile (reconcile_only.run → settle_links) so they link to their Fidelity Chase credit.
# Last step of the money chain. Exits 1 when a report could not be read.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) fidelity_pull ==="
./venv/bin/python fidelity_email_import.py --reconcile
