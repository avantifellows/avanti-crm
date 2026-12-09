#!/usr/bin/env bash
# Suggest a donor for each untagged AF USA bank credit (donor_hints.py): from the accountant's
# weekly donation report, the OCR'd cheque scans and the configured mailboxes. Writes donations.tag_hint
# only; Bank Recon shows it as "Likely: <name>" and a person tags. Runs after checks_enrich so
# the newest cheque scans are read.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) donor_hints ==="
./venv/bin/python donor_hints.py --apply | tail -1
