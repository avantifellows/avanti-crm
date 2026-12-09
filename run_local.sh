#!/usr/bin/env bash
# Local staging for the CRM web app — run Preview.html against a SNAPSHOT of
# the prod DB before deploying. Open auth: with WEB_OAUTH_CLIENT_JSON unset the
# _gate middleware short-circuits (server.py) and current_user falls back to
# AVANTI_DEV_USER. Writes stay in the local snapshot — never touch prod.
#
#   ./run_local.sh          serve against data/local/crm.sqlite; with no file there, start
#                           from an empty database (the schema is created on boot)
#   ./run_local.sh --pull   (maintainers) refresh the DB snapshot from the VM, then serve
set -euo pipefail
cd "$(dirname "$0")"

VM=avanti-crm-vm
ZONE=asia-south1-a
LOCAL_DB="$(pwd)/data/local/crm.sqlite"   # under data/ → gitignored
VENV="$(pwd)/venv"
mkdir -p "$(dirname "$LOCAL_DB")"

# 1. venv + deps (first run only)
if [ ! -x "$VENV/bin/python" ]; then
  echo "→ creating venv + installing requirements…"
  python3 -m venv "$VENV"
  "$VENV/bin/pip" install -q -U pip
  "$VENV/bin/pip" install -q -r requirements.txt
fi

# 2. DB snapshot from the VM (consistent copy via VACUUM INTO, not a live cp)
if [ "${1:-}" = "--pull" ]; then
  echo "→ snapshotting prod DB on the VM…"
  gcloud compute ssh "$VM" --zone "$ZONE" --command \
    "rm -f /tmp/crm_snap.sqlite && sqlite3 /data/crm.sqlite \"VACUUM INTO '/tmp/crm_snap.sqlite'\""
  echo "→ copying snapshot to $LOCAL_DB …"
  gcloud compute scp "$VM:/tmp/crm_snap.sqlite" "$LOCAL_DB" --zone "$ZONE"
  gcloud compute ssh "$VM" --zone "$ZONE" --command "rm -f /tmp/crm_snap.sqlite"
fi

[ -f "$LOCAL_DB" ] || echo "→ no snapshot at $LOCAL_DB — starting with an empty database"

# 3. serve — open auth, no bot, no litestream, no GCS
unset WEB_OAUTH_CLIENT_JSON AVANTI_GCS_BUCKET
export AVANTI_DATASTORE=sqlite
export AVANTI_SQLITE_PATH="$LOCAL_DB"
# AVANTI_DEV_USER: who you are signed in as (open mode has no built-in identity).
# AVANTI_BOOTSTRAP_ADMIN: break-glass admin, so a fresh empty database is editable.
export AVANTI_DEV_USER="${AVANTI_DEV_USER:-dev@example.org}"
export AVANTI_BOOTSTRAP_ADMIN="${AVANTI_BOOTSTRAP_ADMIN:-$AVANTI_DEV_USER}"
export AVANTI_RUN_BOT=0
export AVANTI_LITESTREAM=0
# Staging config: local mode = all fakes, zero external calls. LLM replays from the
# recorded cache (tests/fixtures/llm_cache.json); Drive returns a fixture tree. Set
# AVANTI_FAKE_LLM=record (with creds) once to capture/refresh the cache.
export AVANTI_ENV="${AVANTI_ENV:-local}"
export AVANTI_FAKE_LLM="${AVANTI_FAKE_LLM:-1}"
export AVANTI_FAKE_DRIVE="${AVANTI_FAKE_DRIVE:-1}"
echo "→ http://localhost:8080  (env: $AVANTI_ENV, dev user: $AVANTI_DEV_USER, fakes: LLM+Drive, DB: $LOCAL_DB)"
exec "$VENV/bin/python" -m uvicorn server:app --host 127.0.0.1 --port 8080
