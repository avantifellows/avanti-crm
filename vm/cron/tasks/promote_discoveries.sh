#!/usr/bin/env bash
# Promote email-discovered people to live contacts/accounts (+ tagging tasks). Writes /data via saveRecord. After the pipeline.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) promote_discoveries ==="
AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python -c "import server; print(chr(0x2192), server.promoteDiscoveries(\"system\"))"
