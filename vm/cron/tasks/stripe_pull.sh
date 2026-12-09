#!/usr/bin/env bash
# Pull Stripe charges → donations (incremental, 14-day overlap) + link payouts to Chase
# deposits + attach donors to Individual accounts. Same work as the Stripe step of Bank
# Recon's "Refresh bank, Stripe & Razorpay" button (money_refresh.py). A bank transfer
# (ACH) shows up as a pending gift on the first run after the donor pays, and turns into
# an ordinary gift on the run after it settles (~4 business days).
# It is also the backstop for the /give page's webhook: a missed or late webhook still
# lands the gift on the next money run.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) stripe_pull ==="
./venv/bin/python -c "
import json, stripe_api_import, webdb
res = stripe_api_import.run()
res['individual_accounts'] = webdb.ensure_individual_accounts()
webdb.log('donations', 'stripe-api', 'api-import', f\"fetched={res.get('fetched',0)} inserted={res.get('inserted',0)} updated={res.get('updated',0)}\", 'system')
print(chr(0x2192), json.dumps({k: v for k, v in res.items() if k != 'individual_accounts'}, default=str))
"
