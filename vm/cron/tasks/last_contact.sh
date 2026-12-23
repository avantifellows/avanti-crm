#!/usr/bin/env bash
# Keep last-contact dates from the donor emails the pipeline stored tonight. Opens no mailbox.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) last_contact ==="
./venv/bin/python find_last_contact.py
