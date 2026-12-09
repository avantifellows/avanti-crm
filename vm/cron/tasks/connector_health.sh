#!/usr/bin/env bash
# Nightly connector health check: probe every external feed (Stripe FC bank, Razorpay,
# Stripe API, Gmail OAuth tokens) and email the admin a digest ONLY if one is failing.
# Complements guard.sh — that catches a CRASHED chain; this catches a connector that
# looks healthy but has silently stopped delivering (the 2026-07-29 Chase FC incident).
# Runs standalone (not in a chain) at 02:30 UTC / 08:00 IST, after the 01:00 money pull.
set -e; set -o pipefail
CHAIN=connector_health . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) connector_health ==="
run_step probe ./venv/bin/python connector_health.py
chain_ok
