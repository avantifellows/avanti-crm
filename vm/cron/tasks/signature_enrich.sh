#!/usr/bin/env bash
# Fill blank contact titles / organisations / LinkedIn / phone / location from email signatures.
# Opens one stored donor email per contact, by id, in memory (never a search); stores only the extracted fields. After
# promote_discoveries + link_orphans so tonight's new contacts are included. Writes /data via saveRecord.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) signature_enrich ==="
AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python signature_enrich.py --limit "${SIGNATURE_LIMIT:-60}"
