#!/usr/bin/env bash
# Launch the CRM (web + co-hosted Discord bot) on the VM, under Litestream.
# SQLite lives on the persistent disk (/data); Litestream also mirrors it to
# GCS as a backup. Toggles (set in the systemd unit / env):
#   AVANTI_RUN_BOT=1     co-host the Discord bot (0 while testing alongside Cloud Run)
#   AVANTI_LITESTREAM=1  replicate to GCS (0 while testing — avoids clashing
#                        with Cloud Run's live replica during the overlap)
set -e
cd /opt/avanti-crm

export AVANTI_ENV=production   # identifies prod → fail-closed secret assertion (server._require_prod_secrets)
export AVANTI_DATASTORE=sqlite
export AVANTI_SQLITE_PATH=/data/crm.sqlite
export AVANTI_GCS_BUCKET=avantifellows-avanti-crm
export AVANTI_WEB_BASE_URL=https://crm.avantifellows.org
export AVANTI_ALLOWED_DOMAIN=avantifellows.org
export PORT=8080
export AVANTI_RUN_BOT="${AVANTI_RUN_BOT:-1}"

# Pull secrets from Secret Manager (TAB-separated) and export them. Quoted
# assignment avoids bash brace-expansion mangling the JSON value.
while IFS=$'\t' read -r _k _v; do
  [ -n "$_k" ] && export "$_k=$_v"
done < <(./venv/bin/python vm/vm_secrets.py)

# First boot on a fresh disk: seed the DB from the GCS replica.
# -if-replica-exists makes this a clean no-op (exit 0) when there's genuinely no
# replica yet (a true first boot). We deliberately do NOT swallow errors with
# '|| true': if a replica EXISTS but the restore fails, set -e aborts here so we
# never silently serve an EMPTY database over a recoverable one — deploy.sh's
# health gate then rolls back. (Was '|| true', which hid restore failures.)
if [ ! -f "$AVANTI_SQLITE_PATH" ]; then
  litestream restore -config /opt/avanti-crm/litestream.yml -if-replica-exists "$AVANTI_SQLITE_PATH"
fi
if [ ! -f "$AVANTI_SQLITE_PATH" ]; then
  echo "WARNING: no DB present after restore — booting with an EMPTY database (first boot / no GCS replica)."
fi
./venv/bin/python -c "import webdb; webdb.ensure_schema()"

UVICORN="./venv/bin/uvicorn server:app --host 0.0.0.0 --port ${PORT}"
if [ "${AVANTI_LITESTREAM:-1}" = "1" ]; then
  exec litestream replicate -config /opt/avanti-crm/litestream.yml -exec "$UVICORN"
else
  exec $UVICORN
fi
