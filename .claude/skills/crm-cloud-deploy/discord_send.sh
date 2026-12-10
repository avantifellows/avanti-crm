#!/usr/bin/env bash
# Post to Discord as a bot whose token is in Secret Manager
# (project $DISCORD_PROJECT, default avantifellows).
#   DISCORD_SECRET=<secret-name> discord_send.sh <channel_or_thread_id> "message"
#   DISCORD_SECRET=<secret-name> discord_send.sh --whoami
# The token is held in a variable only and never echoed.
set -euo pipefail
unset CLOUDSDK_AUTH_ACCESS_TOKEN
SECRET="${DISCORD_SECRET:-avanti-discord-bot-token}"
TOKEN=$(gcloud secrets versions access latest --secret "$SECRET" --project "${DISCORD_PROJECT:-avantifellows}" 2>/dev/null) \
  || { echo "FAILED: cannot read secret $SECRET (gcloud signed in?)"; exit 1; }
API=https://discord.com/api/v10
if [ "${1:-}" = "--whoami" ]; then
  curl -s -m 20 -H "Authorization: Bot $TOKEN" "$API/users/@me" \
    | python3 -c "import sys,json;d=json.load(sys.stdin);print('bot:',d.get('username'),d.get('id'),d.get('message',''))"
  exit 0
fi
[ $# -ge 2 ] || { echo "usage: discord_send.sh <channel_id> <message> | --whoami"; exit 2; }
BODY=$(python3 -c 'import json,sys;print(json.dumps({"content":sys.argv[1],"allowed_mentions":{"parse":[]}}))' "$2")
OUT=$(curl -s -m 30 -w '\n%{http_code}' -H "Authorization: Bot $TOKEN" -H 'Content-Type: application/json' \
  -X POST "$API/channels/$1/messages" -d "$BODY")
CODE=${OUT##*$'\n'}; RESP=${OUT%$'\n'*}
if [ "$CODE" = "200" ]; then
  echo "SENT ok · msg_id=$(printf '%s' "$RESP" | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')"
else
  echo "FAILED: HTTP $CODE $(printf '%s' "$RESP" | head -c 300)"; exit 1
fi
