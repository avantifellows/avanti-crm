#!/usr/bin/env bash
# The comms team's photo master folder (Comms Media Dump drive) → album posts in the Field stream,
# with each photo's 2048px copy + preview in GCS (capped per night). Before comms_classify and
# media_library, which classify the albums and describe their photos. master_photos.py.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) master_photos ==="
AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python master_photos.py
