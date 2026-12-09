#!/usr/bin/env bash
# Same-machine STAGING instance on the prod VM. A second uvicorn on :8081 with its
# OWN SQLite (/data/crm.staging.sqlite) and AVANTI_ENV=staging — GCS is read-only and
# login is bypassed to AVANTI_DEV_USER. NO Discord bot, NO Litestream, memory-capped
# by the systemd unit (lean, so it can't OOM and take prod down). See
# docs/STAGING-STRATEGY.md §Same-machine staging.
set -e
cd /opt/avanti-crm-staging

export AVANTI_ENV=staging
export AVANTI_DATASTORE=sqlite
export AVANTI_SQLITE_PATH=/data/crm.staging.sqlite
export AVANTI_CANONICAL_PATH=/data/crm.staging.sqlite     # H1 export guard protects the staging DB
export AVANTI_GCS_BUCKET=avantifellows-avanti-crm         # reused READ-ONLY (gcs_sync._read_only)
export AVANTI_WEB_BASE_URL=http://localhost:8081
export AVANTI_ALLOWED_DOMAIN=avantifellows.org
export PORT=8081
export AVANTI_RUN_BOT=0
export AVANTI_LITESTREAM=0
# AVANTI_DEV_USER (login is bypassed here): unset → the server's own non-prod default user.

# Same secrets as prod (GCS read, Gemini/Drive SA, …).
while IFS=$'\t' read -r _k _v; do
  [ -n "$_k" ] && export "$_k=$_v"
done < <(./venv/bin/python vm/vm_secrets.py)
# Payments on staging run against the Stripe + Razorpay SANDBOXES, never the live accounts:
# swap the test keys and webhook secrets in, and drop the live ones even when no test key is
# set (the giving pages then refuse to open a checkout rather than fall back to live).
export STRIPE_API_KEY="${STRIPE_TEST_API_KEY:-}"
# pk_test_… for the in-page form (Stripe.js); stripe_fc.publishable_key() reads this override
[ -n "${STRIPE_TEST_PUBLISHABLE_KEY:-}" ] && export STRIPE_PUBLISHABLE_KEY="$STRIPE_TEST_PUBLISHABLE_KEY"
export STRIPE_WEBHOOK_SECRET="${STRIPE_TEST_WEBHOOK_SECRET:-}"
export RAZORPAY_KEY_ID="${RAZORPAY_TEST_KEY_ID:-}" RAZORPAY_KEY_SECRET="${RAZORPAY_TEST_KEY_SECRET:-}"
export RAZORPAY_WEBHOOK_SECRET="${RAZORPAY_TEST_WEBHOOK_SECRET:-}"
[ -n "$STRIPE_API_KEY" ] || unset STRIPE_API_KEY
[ -n "$RAZORPAY_KEY_ID" ] || unset RAZORPAY_KEY_ID RAZORPAY_KEY_SECRET
# Login bypass on staging: drop the OAuth client so the gate short-circuits to
# AVANTI_DEV_USER (the prod redirect URIs don't match :8081 anyway).
unset WEB_OAUTH_CLIENT_JSON

# Seed the staging DB from a consistent copy of prod the first time.
if [ ! -f "$AVANTI_SQLITE_PATH" ]; then
  echo "→ seeding $AVANTI_SQLITE_PATH from prod (VACUUM INTO)"
  sqlite3 /data/crm.sqlite "VACUUM INTO '$AVANTI_SQLITE_PATH'" || true
fi
./venv/bin/python -c "import webdb; webdb.ensure_schema()"
# Loopback only: login is bypassed here, so nothing but this VM (deploy health gate, an SSH/IAP
# tunnel) may reach it. server._gate also refuses proxied/non-loopback requests in open mode.
exec ./venv/bin/uvicorn server:app --host 127.0.0.1 --port "${PORT}"
