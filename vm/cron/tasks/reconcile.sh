#!/usr/bin/env bash
# Relink donations to their Chase bank deposit + create an Individual account per gift (ensure_individual_accounts). Run after the money pulls.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) reconcile ==="
./venv/bin/python reconcile_only.py
