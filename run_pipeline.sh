#!/usr/bin/env bash
# Thin launcher for the Avanti CRM pipeline. All orchestration (step order,
# env gates, weekend Discord rule, per-step error handling, logging) now lives
# in pipeline.py — this script only activates the venv and hands off.
#
#   ./run_pipeline.sh                 # full run
#   ./run_pipeline.sh --list          # print the plan
#   ./run_pipeline.sh --only 7,7a3    # run a subset
#   ./run_pipeline.sh --from 8b       # run from a step to the end
#
# Skip flags (env): SKIP_GMAIL / SKIP_DISCORD / SKIP_REBUILD=1
# Discord push:     PUSH_DISCORD=auto|0|1   (auto = weekdays only, IST)

cd "$(dirname "$0")"

# Activate venv if present (local dev); in the container Python is on PATH.
if [ -d .venv ]; then source .venv/bin/activate; fi

exec python pipeline.py "$@"
