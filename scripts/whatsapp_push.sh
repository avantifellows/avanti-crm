#!/usr/bin/env bash
# Push this Mac's WhatsApp chats with CRM contacts to the CRM VM, for the nightly task step.
#
#   1. copy targets.json (who counts as a CRM contact) down from the VM;
#   2. scripts/whatsapp_export.py reads the WhatsApp desktop app's database READ-ONLY and
#      keeps only those people's 1:1 chats and small groups (last 90 days);
#   3. copy messages-<owner>.jsonl up beside it; the local copy is deleted.
#
# No database write happens here: the VM folds the file into account_events at night
# (whatsapp_events.py). Run it daily, e.g. from a scheduled task, while the WhatsApp desktop
# app is running (its database only moves while the app is open).
#
#   WA_OWNER=you@example.org scripts/whatsapp_push.sh
#
# The VM address is kept out of the repo, as for deploy.sh: ~/.config/avanti-crm/vm_ip, or
# AVANTI_VM_IP. DEPLOY_USER picks the VM user (default: akshay).
set -euo pipefail
cd "$(dirname "$0")/.."

OWNER="${WA_OWNER:?set WA_OWNER to the email of the person whose WhatsApp this is}"
IP="${AVANTI_VM_IP:-$(tr -d '[:space:]' < "$HOME/.config/avanti-crm/vm_ip" 2>/dev/null || true)}"
[ -n "$IP" ] || { echo "✗ no VM address: set AVANTI_VM_IP or ~/.config/avanti-crm/vm_ip" >&2; exit 2; }
RUSER="${DEPLOY_USER:-akshay}"
DIR="${AVANTI_WHATSAPP_REMOTE_DIR:-/data/whatsapp_exports}"
KEY="$HOME/.ssh/google_compute_engine"
SLUG="$(printf '%s' "${OWNER%@*}" | tr -c 'a-zA-Z0-9' '-' | tr 'A-Z' 'a-z')"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

scp -q -i "$KEY" "$RUSER@$IP:$DIR/targets.json" "$TMP/targets.json"
python3 scripts/whatsapp_export.py --targets "$TMP/targets.json" \
    --out "$TMP/messages-$SLUG.jsonl" --owner "$OWNER" --days "${WA_DAYS:-90}"
scp -q -i "$KEY" "$TMP/messages-$SLUG.jsonl" "$RUSER@$IP:$DIR/messages-$SLUG.jsonl"
echo "✓ pushed messages-$SLUG.jsonl to the VM"
