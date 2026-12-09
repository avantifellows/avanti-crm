#!/usr/bin/env bash
# Link orphan contacts to accounts by email domain.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) link_orphans ==="
./venv/bin/python link_orphan_contacts.py --apply
