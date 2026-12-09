#!/usr/bin/env bash
# Pull a READ-ONLY snapshot of the prod CRM DB into data/local/crm.sqlite, for
# querying current prod data offline. This only fetches the DB — it does NOT
# serve the app (that's `run_local.sh --pull`, which pulls then runs uvicorn).
#
# Prod /data/crm.sqlite is owned by the service user, so a plain read fails for
# accounts without group access. We try a normal `VACUUM INTO` first and fall
# back to sudo (then chown the copy back to you) only if that read fails.
# VACUUM INTO is a consistent copy and never writes prod.
set -euo pipefail
cd "$(dirname "$0")"

VM=avanti-crm-vm
ZONE=asia-south1-a
LOCAL_DB="data/local/crm.sqlite"   # gitignored (data/)
REMOTE="crm_snap.sqlite"           # in your per-user VM home, not shared /tmp

mkdir -p "$(dirname "$LOCAL_DB")"

echo "→ snapshotting /data/crm.sqlite on $VM (read-only VACUUM INTO)…"
gcloud compute ssh "$VM" --zone "$ZONE" --quiet --command "
  cd ~ && rm -f '$REMOTE'
  if sqlite3 /data/crm.sqlite \"VACUUM INTO '$REMOTE'\" 2>/dev/null; then
    echo '  read directly (no sudo needed)'
  else
    echo '  no direct read access — retrying with sudo'
    sudo rm -f '$REMOTE'
    sudo sqlite3 /data/crm.sqlite \"VACUUM INTO '$REMOTE'\"
    sudo chown \"\$(id -un)\" '$REMOTE'
  fi
  ls -l '$REMOTE'
"

echo "→ copying to $LOCAL_DB …"
gcloud compute scp "$VM:~/$REMOTE" "$LOCAL_DB" --zone "$ZONE" --quiet

echo "→ cleaning up remote snapshot…"
gcloud compute ssh "$VM" --zone "$ZONE" --quiet --command \
  "rm -f ~/'$REMOTE' 2>/dev/null || sudo rm -f ~/'$REMOTE'"

echo "→ done:"; ls -lh "$LOCAL_DB"
