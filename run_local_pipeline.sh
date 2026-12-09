#!/usr/bin/env bash
# Run the nightly pipeline LOCALLY against the snapshot, fully offline — so the
# derived layer (activity, summaries, todos, dossiers, account_events) exists off-VM
# without touching prod. Outputs parquet to data/local/tables/; run_local.sh reads it.
#
#   ./run_local_pipeline.sh              # full pipeline (externals skipped)
#   ./run_local_pipeline.sh --dry-run    # show the plan + gates
#   ./run_local_pipeline.sh --only 3,8   # specific steps
#   ./run_local_pipeline.sh --from 7     # from a step to the end
#
# Fakes: LLM replays from tests/fixtures/llm_cache.json (AVANTI_FAKE_LLM=record once,
# with creds, to capture); Drive returns a fixture tree. Gmail/Calendar/Discord/
# Comms/GCS are skipped (no creds locally).
set -euo pipefail
cd "$(dirname "$0")"

SNAP="$(pwd)/data/local/crm.sqlite"
[ -f "$SNAP" ] || { echo "no snapshot at $SNAP — run ./run_local.sh --pull first"; exit 1; }

# In sqlite mode the pipeline writes the derived tables (activity, summaries, todos, …)
# INTO the same sqlite DB the app reads — so it writes straight into the snapshot.
# AVANTI_CANONICAL_PATH points the H1 guard at the snapshot, so no parquet→sqlite mirror
# can clobber it (the pipeline's own mirror step, 8e, was retired in Nov 2026).
# Re-pull (./run_local.sh --pull) to reset the snapshot.
export AVANTI_ENV=local
export AVANTI_DATASTORE=sqlite
export AVANTI_SQLITE_PATH="$SNAP"
export AVANTI_CANONICAL_PATH="$SNAP"                     # H1 guard: nothing may mirror over it
export AVANTI_FAKE_LLM="${AVANTI_FAKE_LLM:-1}"
export AVANTI_FAKE_DRIVE="${AVANTI_FAKE_DRIVE:-1}"
export SKIP_GMAIL=1 SKIP_CALENDAR=1 SKIP_DISCORD=1 SKIP_COMMS=1
unset AVANTI_GCS_BUCKET AVANTI_ADMIN_TOKEN WEB_OAUTH_CLIENT_JSON ANTHROPIC_API_KEY

echo "→ local pipeline (env=local, fakes: LLM+Drive, externals skipped)"
echo "  derived tables written into the snapshot: $SNAP"
exec "$(pwd)/venv/bin/python" -m pipeline "$@"
