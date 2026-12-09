# Shared failure-signal + single-run lock for the VM cron CHAINS. SOURCE it FIRST —
# before lib.sh and any GCP creds — so even an early failure is recorded. Usage:
#
#     set -e; set -o pipefail
#     CHAIN=money . "$(dirname "$0")/../guard.sh"
#     . "$(dirname "$0")/../lib.sh"
#     run_step bank_pull "$T/bank_pull.sh"
#     ...
#     chain_ok
#
# On ANY step's non-zero exit the ERR trap records which STEP died to
# logs/<name>_last_status.json and pings a healthchecks.io-style dead-man URL's
# /fail; chain_ok records success + pings the base URL. Both are no-ops when the
# chain's healthcheck URL is unset, so this is safe before the external monitor exists.
#
# Per-chain wiring (so one monitor project can host a distinct check per chain):
#   CHAIN=money   → $MONEY_HEALTHCHECK_URL,   logs/money_last_status.json
#   CHAIN=checks  → $CHECKS_HEALTHCHECK_URL,  logs/checks_last_status.json
#   CHAIN=nightly STATUS_NAME=pipeline → $PIPELINE_HEALTHCHECK_URL, logs/pipeline_last_status.json
# STATUS_NAME overrides the name used for BOTH the status file and the env prefix
# (nightly keeps its original "pipeline" name for back-compat with docs + the test).

CHAIN="${CHAIN:?guard.sh: set CHAIN before sourcing}"
NAME="${STATUS_NAME:-$CHAIN}"

# Single-run lock — two concurrent runs of the same chain balloon memory on the
# VM and starve sshd (a double nightly locked everyone out 2026-07-07). Non-blocking:
# exit cleanly if another run of THIS chain already holds it.
if command -v flock >/dev/null 2>&1; then
  exec 9>"/tmp/avanti-${CHAIN}.lock"
  flock -n 9 || { echo "=== $(date -u) another ${CHAIN} run holds the lock — exiting ==="
                  _G="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"; _P="$_G/venv/bin/python"
                  [ -x "$_P" ] && [ -f "${AVANTI_JOBLOG_PATH:-/data/crm.sqlite}" ] && \
                    AVANTI_JOBLOG_PATH="${AVANTI_JOBLOG_PATH:-/data/crm.sqlite}" "$_P" "$_G/job_runs.py" skip "${STATUS_NAME:-$CHAIN}" "lock held by another run" || true
                  exit 0; }
fi

# Resolve the per-chain healthcheck URL from <NAME>_HEALTHCHECK_URL (upper-cased).
_UP=$(printf '%s' "$NAME" | tr '[:lower:]' '[:upper:]')
eval "HC=\"\${${_UP}_HEALTHCHECK_URL:-}\""
STATUS_FILE="${PIPELINE_STATUS_FILE:-/opt/avanti-crm/logs/${NAME}_last_status.json}"
STEP="init"

_status() { mkdir -p "$(dirname "$STATUS_FILE")"
  printf '{"ok":%s,"exit_code":%d,"step":"%s","at":"%s"}\n' \
    "$([ "$1" = ok ] && echo true || echo false)" "${2:-0}" "$STEP" \
    "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$STATUS_FILE"; }
_fail() { c=$?; _status fail "$c"
  if [ -n "${CHAIN_RUN:-}" ]; then
    _e="$(mktemp)"; echo "failed at step: $STEP" > "$_e"; _jr finish "$CHAIN_RUN" "$c" /dev/null "$_e"; rm -f "$_e"; CHAIN_RUN=""
  fi
  if [ -n "$HC" ]; then curl -fsS -m 10 "$HC/fail" >/dev/null 2>&1 || true; fi; }
# errtrace (set -E) is REQUIRED: without it the ERR trap is NOT inherited into shell
# functions, so a failure inside run_step() would exit silently with no status/ping.
set -o errtrace
trap _fail ERR

# --- Job run log (job_runs.py → the job_runs table in the live DB) -------------------------
# Every chain is one row and every step a child row: start, end, seconds, ok/failed, the step's
# last output line as its summary, and the tail of its stderr when it failed. Before this (Nov
# 2026) a run's only trace was a log file nobody opened. Off when there is no live DB to write to
# (a laptop running the tests), and the logger never fails a job: it warns and carries on.
_JR_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
_JR_PY="$_JR_ROOT/venv/bin/python"; [ -x "$_JR_PY" ] || _JR_PY="$(command -v python3 || true)"
export AVANTI_JOBLOG_PATH="${AVANTI_JOBLOG_PATH:-/data/crm.sqlite}"
_JR_ON=; [ -n "$_JR_PY" ] && [ -f "$AVANTI_JOBLOG_PATH" ] && _JR_ON=1
_jr() { [ -n "$_JR_ON" ] || return 0; "$_JR_PY" "$_JR_ROOT/job_runs.py" "$@" || true; }
CHAIN_RUN=""
_chain_start() { [ -n "$CHAIN_RUN" ] || { CHAIN_RUN="$(_jr start "$NAME")"; export JOB_PARENT="$CHAIN_RUN"; }; }

# Set STEP=<name> then run the step, recording it as a child run of this chain. Output still
# streams to the chain's log; the exit code is the step's own, so the ERR trap and any
# `run_step … || X` fencing behave exactly as before.
run_step() {
  STEP="$1"; shift
  _chain_start
  local id rc=0 out err
  id="$(_jr start "$NAME" "$STEP" "$CHAIN_RUN")"
  out="$(mktemp)"; err="$(mktemp)"
  JOB_PARENT="$id" "$@" > >(tee "$out") 2> >(tee "$err" >&2) || rc=$?
  wait 2>/dev/null || true          # let the tee process substitutions flush
  _jr finish "$id" "$rc" "$out" "$err"
  rm -f "$out" "$err"
  return "$rc"
}
# Run a step that must not stop the chain: record it, carry on, and fail the chain at the end
# (chain_ok) if it failed. Backup, receipts and the money pulls depend on this.
FAILED_STEPS=""
fenced() { run_step "$@" || FAILED_STEPS="$FAILED_STEPS $1"; }
# skip_step NAME REASON — record a step that deliberately did not run this time (a weekly step
# on a weekday), so its absence in job_runs is a fact rather than a mystery.
skip_step() { _chain_start; _jr skip "$NAME" "$2" "$1" "$CHAIN_RUN"; echo "=== skipped $1: $2 ==="; }
# Call at the end of a chain: a fenced failure fails the chain now (the ERR trap records which);
# otherwise record success + ping the dead-man's base URL.
chain_ok() {
  if [ -n "$FAILED_STEPS" ]; then STEP="${FAILED_STEPS# }"; false; fi
  STEP="done"; _status ok 0
  [ -z "$CHAIN_RUN" ] || _jr finish "$CHAIN_RUN" 0
  if [ -n "$HC" ]; then curl -fsS -m 10 "$HC" >/dev/null 2>&1 || true; fi
  echo "=== $(date -u) ${CHAIN} chain complete ==="; }

# Self-test hook: PIPELINE_SELFTEST=fail forces a failure HERE — before any real work
# or GCP creds — so the trap/status path can be exercised in a unit test.
if [ "${PIPELINE_SELFTEST:-}" = "fail" ]; then STEP="selftest"; false; fi
