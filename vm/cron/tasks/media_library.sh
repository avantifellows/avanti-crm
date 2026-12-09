#!/usr/bin/env bash
# Field-photo media library: a `media` row per photo, originals copied from Drive to GCS (capped),
# Gemini descriptors for new field photos (capped). After the pipeline's comms pull. media_library.py.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) media_library ==="
AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python media_library.py
