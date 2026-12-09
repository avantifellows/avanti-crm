#!/usr/bin/env bash
# OCR each new check scan (Gemini, cached) + set payer/scan-link on the matched gift. Needs gifts to exist (run after reconcile).
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) checks_enrich ==="
./venv/bin/python -c "import virtual_office as v; print(chr(0x2192), v.run(apply=True, max_new_ocr=500)[\"stats\"])"
