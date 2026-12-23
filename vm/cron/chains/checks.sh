#!/usr/bin/env bash
# Checks chain (01:30 & 13:30 UTC, just after the money chain, so reconcile's gifts exist to match
# against): OCR + enrich the cheque scans in Drive, then suggest donors from them. It opens no
# mailbox: new scans are filed when an admin runs the search (mail_searches.py). Lock +
# failure-signal from guard.sh (sourced FIRST, before any creds).
set -e
set -o pipefail

CHAIN=checks
. "$(dirname "$0")/../guard.sh"

. "$(dirname "$0")/../lib.sh"
T="$(dirname "$0")/../tasks"

# Fenced (guard.sh): both run, and the chain fails at the end naming whichever failed.
fenced checks_enrich  "$T/checks_enrich.sh"
# Donor hints read the cheques just OCR'd (not the weekly report, which is email): suggestions only.
fenced donor_hints    "$T/donor_hints.sh"

chain_ok
