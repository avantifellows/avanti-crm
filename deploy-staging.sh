#!/usr/bin/env bash
# Deploy to the same-machine STAGING instance (/opt/avanti-crm-staging, :8081) and
# health-gate it. Workflow: deploy HERE first, verify on staging, then ./deploy.sh to
# prod. Staging is lean (no bot/Litestream, memory-capped) and isolated
# (AVANTI_ENV=staging ⇒ own /data/crm.staging.sqlite, nothing outside is written to). People
# open it at https://staging-crm.avantifellows.org with the same sign-in as prod. See
# docs/STAGING-STRATEGY.md.
#
#   ./deploy-staging.sh                rsync code → restart avanti-crm-staging → health gate :8081
#   ./deploy-staging.sh --refresh-db   refresh the staging DB from a fresh prod copy first
#
# One-time stand-up (run once, by hand — needs sudo on the VM):
#   ssh VM 'sudo mkdir -p /opt/avanti-crm-staging && sudo chown <vm-user> /opt/avanti-crm-staging'
#   ./deploy-staging.sh                                  # rsync code + venv bootstrap
#   ssh VM 'sudo cp /opt/avanti-crm-staging/vm/avanti-crm-staging.service /etc/systemd/system/ \
#           && sudo systemctl daemon-reload && sudo systemctl enable --now avanti-crm-staging'
set -euo pipefail

# Deploy THIS checkout, not the caller's cwd — every path rsynced below is relative
# (`./*.py`, `apps_script/`, `vm/`, `data/sources/`, `docs/help/`), so without this the
# script ships whatever directory it happens to be invoked from. Same fix as deploy.sh; see
# the note there for the deploy it silently mis-sourced.
cd "$(dirname "$0")"
# Pause the CRM while this staging deploy runs (scripts/deploy_pause.sh): pause_up below, before any code
# is copied; cleared on ANY exit — done, a failed gate, an early refusal, Ctrl-C.
. ./scripts/deploy_pause.sh
trap pause_down EXIT
trap 'exit 130' INT TERM HUP

VM=avanti-crm-vm
ZONE=asia-south1-a
RUSER="${DEPLOY_USER:-akshay}"   # second operator: DEPLOY_USER=<vm-user> ./deploy-staging.sh (see the internal runbook, not in this repo)
REMOTE=/opt/avanti-crm-staging
UNIT=avanti-crm-staging
PORT=8081
KEY="$HOME/.ssh/google_compute_engine"

# Same story as deploy.sh, and the same reserved address (staging is a second unit on the SAME
# VM): gcloud stops answering every ~16h under the org's Google Cloud session control, and a
# staging deploy is exactly when you do not want to stop and re-auth.
# The address itself is kept out of the repo: one line in ~/.config/avanti-crm/vm_ip (or
# AVANTI_VM_IP in the environment). It is the static IP `avanti-crm-ip`, so it never changes.
IP_FILE="$HOME/.config/avanti-crm/vm_ip"
STATIC_IP="${AVANTI_VM_IP:-$(tr -d '[:space:]' < "$IP_FILE" 2>/dev/null || true)}"
# `|| true` matters — see deploy.sh: under `set -e` a failing gcloud in the assignment aborts
# the script before the fallback, and prints nothing at all.
IP="${DEPLOY_IP:-}"
if [ -z "$IP" ]; then
  IP="$(gcloud compute instances describe "$VM" --zone "$ZONE" \
        --format='value(networkInterfaces[0].accessConfigs[0].natIP)' 2>/dev/null || true)"
fi
if [ -z "$IP" ]; then
  IP="$STATIC_IP"
  [ -n "$IP" ] && echo "· gcloud could not resolve the IP (auth lapses ~16h) — using the reserved address from $IP_FILE"
fi
if [ -z "$IP" ]; then
  echo "✗ no VM address: set DEPLOY_IP, sign gcloud in, or put the reserved IP in $IP_FILE" >&2
  exit 1
fi
# Shared deploy trees (two operators, see "Becoming a second operator" in the internal runbook): the trees are
# group-owned by crmdeploy, but on Linux only a file's OWNER may set its mtime/mode/group — so a
# plain `rsync -a` from operator B dies on operator A's files ("failed to set times ... Operation
# not permitted", code 23, first hit 2026-11-02). Don't touch perms/group/dir-times in transit;
# the remote step below re-normalises group + g+w with sudo after every deploy instead.
RSYNC_SHARED="--no-perms --no-group --omit-dir-times"
SSH="ssh -i $KEY -o StrictHostKeyChecking=accept-new"
echo "→ deploying to STAGING $RUSER@$IP:$REMOTE (:$PORT)"

COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo '?')"
pause_up "$REMOTE" "$COMMIT"   # before --refresh-db: a save made now would be lost with the old DB

if [ "${1:-}" = "--refresh-db" ]; then
  echo "→ refreshing /data/crm.staging.sqlite from a fresh prod copy (VACUUM INTO)"
  # VACUUM INTO writes a clean, WAL-free file — but the OLD db's -wal/-shm sidecars must be
  # removed too, or SQLite tries to apply the stale WAL against the new file and crash-loops on
  # "database disk image is malformed" (exactly what bricked staging). Clear sidecars before AND
  # after the swap so the fresh DB opens clean.
  $SSH "$RUSER@$IP" "sudo rm -f /data/crm.staging.sqlite-wal /data/crm.staging.sqlite-shm && \
    sudo sqlite3 /data/crm.sqlite \"VACUUM INTO '/data/crm.staging.sqlite.new'\" && \
    sudo mv -f /data/crm.staging.sqlite.new /data/crm.staging.sqlite && \
    sudo rm -f /data/crm.staging.sqlite-wal /data/crm.staging.sqlite-shm && \
    sudo chown \$(systemctl show -p User --value $UNIT) /data/crm.staging.sqlite && \
    sudo touch /data/crm.staging.sqlite.refreshed"   # the date in the strip on every page (staging.py)
fi

# code only — same set as prod deploy.sh
rsync -az $RSYNC_SHARED -e "$SSH" \
  ./*.py requirements.txt requirements.lock litestream.yml \
  "$RUSER@$IP:$REMOTE/"
$SSH "$RUSER@$IP" "mkdir -p $REMOTE/apps_script $REMOTE/vm $REMOTE/data/sources $REMOTE/docs/help"
rsync -az $RSYNC_SHARED -e "$SSH" apps_script/Preview.html "$RUSER@$IP:$REMOTE/apps_script/"
# Page modules inlined into Preview.html by server._index_html. --delete so a removed module stops loading.
rsync -az $RSYNC_SHARED --delete -e "$SSH" apps_script/modules/ "$RUSER@$IP:$REMOTE/apps_script/modules/"
# Compiled Tailwind (scripts/build_css.sh), inlined by server._index_html in place of the Play CDN.
# Built from THIS checkout's page + modules on every deploy. If the build fails, the remote copy is
# REMOVED rather than left stale (a stale build would lack any class added since): the server
# then falls back to the CDN, so the page still renders, and this says so loudly.
if ./scripts/build_css.sh; then
  rsync -az $RSYNC_SHARED -e "$SSH" apps_script/tailwind.build.css "$RUSER@$IP:$REMOTE/apps_script/"
else
  echo "⚠️  Tailwind build FAILED — removing the remote CSS; the page falls back to the Play CDN" >&2
  $SSH "$RUSER@$IP" "rm -f $REMOTE/apps_script/tailwind.build.css"
fi
rsync -az $RSYNC_SHARED -e "$SSH" vm/ "$RUSER@$IP:$REMOTE/vm/"
# Donor Files cron toolkit (refresh_live.py + classifier deps) — .py only, no data.
$SSH "$RUSER@$IP" "mkdir -p $REMOTE/reorg/file-dumps"
rsync -az $RSYNC_SHARED -e "$SSH" --include='*.py' --exclude='*' reorg/ "$RUSER@$IP:$REMOTE/reorg/"
rsync -az $RSYNC_SHARED -e "$SSH" --include='*.py' --exclude='*' reorg/file-dumps/ "$RUSER@$IP:$REMOTE/reorg/file-dumps/"
rsync -az $RSYNC_SHARED -e "$SSH" data/sources/ "$RUSER@$IP:$REMOTE/data/sources/"
rsync -az $RSYNC_SHARED --delete -e "$SSH" docs/help/ "$RUSER@$IP:$REMOTE/docs/help/"

$SSH "$RUSER@$IP" "cd $REMOTE && umask 002 && \
  python3 -m venv venv 2>/dev/null || true && \
  ./venv/bin/pip install -q -r requirements.lock && \
  sudo chmod +x vm/run_staging.sh vm/run.sh && \
  sudo chgrp -R crmdeploy $REMOTE && sudo chmod -R g+w $REMOTE && sudo find $REMOTE -type d -exec chmod g+s {} + && \
    (sudo systemctl restart $UNIT && echo '✓ staging restarted' \
     || echo 'ℹ $UNIT not installed yet — see the one-time stand-up notes at the top of this script')"

echo "→ staging health check (:$PORT)"
ok=""
sleep 3                                          # let uvicorn bind before the first probe
for i in $(seq 1 45); do                         # ~90s grace: startup briefly blocks the loop
  if $SSH "$RUSER@$IP" "curl -fsS --connect-timeout 2 --max-time 4 http://localhost:$PORT/healthz" 2>/dev/null | grep -q '"ok": *true'; then
    ok=1; echo "✓ staging healthy (after ~$((3 + i * 2))s)"; break
  fi
  sleep 2
done
[ -n "$ok" ] || { echo "✗ STAGING /healthz not OK after ~90s (prod is unaffected). Check: sudo journalctl -u avanti-crm-staging -n 30 --no-pager"; exit 1; }
pause_down
echo "✓ staging deploy done — verify, then ./deploy.sh to prod"
