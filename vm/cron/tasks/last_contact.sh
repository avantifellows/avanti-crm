#!/usr/bin/env bash
# Refresh last-contact dates from the configured staff Gmail mailboxes.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) last_contact ==="
./venv/bin/python find_last_contact.py
