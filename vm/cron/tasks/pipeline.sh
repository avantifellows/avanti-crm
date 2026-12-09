#!/usr/bin/env bash
# The full CRM pipeline: Gmail/Calendar/Discord pull → match emails → L3 timeline →
# L4 tasks/updates → summaries. Heavy; the nightly chain wraps it with the flock +
# failure-signal machinery.
#
# ⚠️ SAFE-FLOW — never let pipeline.py write the LIVE canonical DB. ⚠️
# Its webdb/datastore writes go to whatever AVANTI_SQLITE_PATH points at. The old step 8e
# (export_sqlite, retired Nov 2026) did to_sql(replace) of EVERY parquet there and corrupted
# prod on 2026-06-16 (grants 176→76) when that was /data. The mirror stays so nothing in the
# pipeline can ever write the live DB. So:
#   1) push the CURRENT live canonical → GCS parquet (read /data).
#   2) run pipeline.py against a THROWAWAY /tmp mirror, SKIP_REBUILD=1 so it uses the
#      parquet from (1). Derived reaches prod later via the GCS push + /admin/refresh
#      (which imports derived tables and SKIPS canonical/human tables).
set -e
set -o pipefail
. "$(dirname "$0")/../lib.sh"

echo "=== $(date -u) pipeline: live canonical -> GCS ==="
AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python -c "import webdb; print('canonical->gcs:', webdb.export_canonical_to_parquet(push=True))"

export AVANTI_SQLITE_PATH=/tmp/pipeline_mirror.sqlite
rm -f "$AVANTI_SQLITE_PATH"
export SKIP_REBUILD=1
echo "=== $(date -u) pipeline: run (mirror=$AVANTI_SQLITE_PATH) ==="
./venv/bin/python pipeline.py
echo "=== $(date -u) pipeline: done ==="
