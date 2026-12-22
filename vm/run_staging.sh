#!/usr/bin/env bash
# Same-machine STAGING instance on the prod VM. A second uvicorn on :8081 with its
# OWN SQLite (/data/crm.staging.sqlite) and AVANTI_ENV=staging: the same Google sign-in as
# prod, and nothing outside this machine is written to (staging.py). NO Discord bot, NO
# Litestream, memory-capped by the systemd unit (lean, so it can't OOM and take prod down).
# See docs/STAGING-STRATEGY.md §Same-machine staging.
set -e
cd /opt/avanti-crm-staging

export AVANTI_ENV=staging
export AVANTI_DATASTORE=sqlite
export AVANTI_SQLITE_PATH=/data/crm.staging.sqlite
export AVANTI_CANONICAL_PATH=/data/crm.staging.sqlite     # H1 export guard protects the staging DB
export AVANTI_GCS_BUCKET=avantifellows-avanti-crm         # reused READ-ONLY (gcs_sync._read_only)
export AVANTI_WEB_BASE_URL=https://staging-crm.avantifellows.org   # its own OAuth callback + links
export AVANTI_LIVE_URL=https://crm.avantifellows.org               # the link in the staging strip
export AVANTI_TEAM_DB_PATH=/data/crm.sqlite                        # read-only: who is active on the live team
export AVANTI_THUMB_DIR=/data/comms-thumbs-staging                 # not prod's thumbnail cache
export AVANTI_ALLOWED_DOMAIN=avantifellows.org
export PORT=8081
export AVANTI_RUN_BOT=0
export AVANTI_LITESTREAM=0
# No sign-in for the maintainer's SSH tunnel and curl on this VM (staging.loopback_bypass: loopback
# peer + no proxy header + a localhost Host). Delete this line to require sign-in there too.
export AVANTI_LOOPBACK_BYPASS=1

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
# Credentials staging has no use for: posting to Discord, writing to Mailchimp, and the bearer
# tokens that open the machine-to-machine routes (without one, those routes refuse everybody).
unset DISCORD_BOT_TOKEN MAILCHIMP_API_KEY AVANTI_ADMIN_TOKEN AVANTI_BUDGET_API_TOKEN AVANTI_AGENT_TOKEN

# Seed the staging DB from a consistent copy of prod the first time.
if [ ! -f "$AVANTI_SQLITE_PATH" ]; then
  echo "→ seeding $AVANTI_SQLITE_PATH from prod (VACUUM INTO)"
  sqlite3 /data/crm.sqlite "VACUUM INTO '$AVANTI_SQLITE_PATH'" && touch "$AVANTI_SQLITE_PATH.refreshed" || true
fi
./venv/bin/python -c "import webdb; webdb.ensure_schema()"
# Loopback only: the outside reaches it through cloudflared on this VM, never on the port itself.
exec ./venv/bin/uvicorn server:app --host 127.0.0.1 --port "${PORT}"
