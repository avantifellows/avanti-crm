# Shared setup for the VM cron tasks + chains. SOURCE it (don't exec), first line
# after `set -e`:
#     . "$(dirname "$0")/../lib.sh"
#
# It cds to the app root and exports the standard runtime env: canonical SQLite path,
# GCS bucket, PYTHONPATH, the service-account JSON (Drive/GCS/Secret Manager), and
# every KEY=VALUE from vm/vm_secrets.py (Stripe, Discord, Anthropic, …).
#
# GUARDED: a chain sources this once, then runs task scripts as child processes —
# the children inherit the exported env (incl. AVANTI_ENV_LOADED), so their own
# `source` returns immediately and the Secret Manager fetch happens ONCE per chain,
# not once per task. A task run standalone still loads the full env.
[ -n "${AVANTI_ENV_LOADED:-}" ] && return 0

# Background work yields to the web app. Every task imports server (all migrations) and the
# chains crunch for minutes; at equal priority they slowed every page while they ran. Children
# inherit both settings. Best-effort: never fail a job over priority.
renice -n 15 -p $$ >/dev/null 2>&1 || true
command -v ionice >/dev/null 2>&1 && ionice -c 3 -p $$ >/dev/null 2>&1 || true

cd /opt/avanti-crm
export AVANTI_SQLITE_PATH=/data/crm.sqlite
export AVANTI_GCS_BUCKET=avantifellows-avanti-crm
export PYTHONPATH=/opt/avanti-crm
# GOOGLE_SERVICE_ACCOUNT_JSON comes from vm_secrets.py below with the rest. It used to be
# fetched here first by a separate Python launch (~60 MB, ~1-2 s) on every task run, only for
# the loop to export the same value again.
while IFS=$'\t' read -r _k _v; do
  [ -n "$_k" ] && export "$_k=$_v"
done < <(./venv/bin/python vm/vm_secrets.py)
export AVANTI_ENV_LOADED=1
