#!/usr/bin/env bash
# Pull captured Razorpay (India) payments via API into the donations table.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) razorpay_pull ==="
# razorpay_api_import resolves its own credentials (RAZORPAY_KEY_ID/SECRET if set, else the
# `avanti-crm-razorpay` Secret Manager JSON — what prod has). This wrapper used to skip unless
# two OTHER secrets (avanti-razorpay-key-id/-secret) existed; they never did, so every 6-hourly
# run printed "skipped" and Razorpay was pulled only by the 05:30 IST web housekeeping
# (found 21 Nov 2026). A real failure now fails the step instead of skipping quietly.
./venv/bin/python razorpay_api_import.py
