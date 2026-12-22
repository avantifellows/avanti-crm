#!/usr/bin/env bash
# Nightly chain (21:30 UTC = 03:00 IST): the heavy email/derived pipeline, then the derived +
# donor-enrichment tasks in dependency order, then a DB backup last. Order is
# guaranteed here (not by guessing cron times) — each step starts only after the
# previous succeeds. Lock + failure-signal come from guard.sh (sourced FIRST, before
# any creds). Keeps the "pipeline" status name for back-compat (docs + the test).
set -e
set -o pipefail

CHAIN=nightly
STATUS_NAME=pipeline
. "$(dirname "$0")/../guard.sh"

. "$(dirname "$0")/../lib.sh"
T="$(dirname "$0")/../tasks"

# doc_sweep sits late and before backup: it links from whatever donor_files_sync classified
# during the day, so it wants the day's hourly ticks behind it, not ahead of it.
# Every step is FENCED (guard.sh): recorded in job_runs, the chain carries on, and fails at the
# end if any step failed. Before Nov 2026 any failing step stopped the chain, so one flaky step
# skipped every step after it -- the BACKUP included.
# detect_comms was retired 22 Nov 2026: ~186 Gemini calls a night produced 367 "Suggested" comms
# engagements, of which 1 was ever marked done. detectCommsEngagements stays as an on-demand RPC.
# WEEKLY steps run only on Saturday's run (21:30 UTC = Sunday 03:00 IST) and are recorded as
# skipped on the others. last_contact searches every mailbox for each account with no recorded
# contact (105 s a night, 0 found on 22 Nov 2026); a week's delay costs nothing.
# Since Nov 2026 cron is the only scheduler: the web app's 05:30 IST daily housekeeping is gone
# and its jobs are steps here (`housekeeping step <name>`), so calendar contacts and classified
# field posts are in place before promote / media_library / signature_enrich see them.
WEEKLY=" last_contact "
# MONDAY steps run only on Sunday's run (21:30 UTC = Monday 03:00 IST), so the email is in the
# inbox when the week starts: the overdue list to each owner (overdue_digest.py).
MONDAY=" overdue_digest "
HK="./venv/bin/python -m housekeeping step"   # lib.sh already renices the whole chain
for step in pipeline master_photos refresh instructions calendar comms_classify \
            promote_discoveries media_library last_contact link_orphans signature_enrich \
            engagement student_stories person_asks renewal_tasks summaries \
            mailchimp_sync doc_sweep receipts_verify overdue_digest backup; do
  if [[ "$WEEKLY" == *" $step "* ]] && [ "$(date -u +%u)" != 6 ]; then
    skip_step "$step" "weekly: runs on Saturday night (UTC)"
    continue
  fi
  if [[ "$MONDAY" == *" $step "* ]] && [ "$(date -u +%u)" != 7 ]; then
    skip_step "$step" "weekly: runs on Sunday night UTC (Monday 03:00 IST)"
    continue
  fi
  case "$step" in
    refresh|instructions|calendar|comms_classify|engagement|student_stories|person_asks|renewal_tasks|summaries|overdue_digest)
      fenced "$step" $HK "$step" ;;
    *) fenced "$step" "$T/$step.sh" ;;
  esac
done

chain_ok
