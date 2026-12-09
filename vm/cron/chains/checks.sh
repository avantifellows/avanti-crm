#!/usr/bin/env bash
# Checks chain (01:30 & 13:30 UTC — just after the money chain, so reconcile's gifts
# exist to match against): archive check scans, then OCR + enrich them. Lock +
# failure-signal from guard.sh (sourced FIRST, before any creds).
set -e
set -o pipefail

CHAIN=checks
. "$(dirname "$0")/../guard.sh"

. "$(dirname "$0")/../lib.sh"
T="$(dirname "$0")/../tasks"

# Fenced (guard.sh): a failed archive (a mailbox it couldn't read) must not stop the OCR of scans
# already filed; both run, and the chain fails at the end naming whichever failed.
fenced checks_archive "$T/checks_archive.sh"
fenced checks_enrich  "$T/checks_enrich.sh"
# Donor hints read the cheques just OCR'd (plus the weekly report): suggestions only.
fenced donor_hints    "$T/donor_hints.sh"

chain_ok
