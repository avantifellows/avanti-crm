#!/usr/bin/env bash
# Install the canonical crontab (vm/cron/crontab) for the current user on the VM.
# Run ON THE VM after ./deploy.sh has shipped vm/cron/. Idempotent — it REPLACES the
# whole crontab with the tracked file, so the schedule can never drift from git.
#
#   ssh <vm> 'cd /opt/avanti-crm && ./vm/cron/install_crontab.sh'
#
# A timestamped backup of the previous crontab is written to logs/ first.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
mkdir -p /opt/avanti-crm/logs
if crontab -l >/tmp/crontab.prev 2>/dev/null; then
  cp /tmp/crontab.prev "/opt/avanti-crm/logs/crontab.prev.$(date -u +%Y%m%dT%H%M%SZ)"
  echo "→ backed up existing crontab to logs/crontab.prev.*"
fi
crontab "$HERE/crontab"
echo "✓ installed canonical crontab:"
crontab -l
