#!/usr/bin/env bash
# Sweep the outsourced-finance inbox for check/document attachments into the Virtual
# Office Drive folder (+ CSV index). Drive-only — touches no CRM table.
# A mailbox it can't read (expired Gmail sign-in) is printed and makes this step exit 1.
# The checks chain still runs the OCR step on what is already filed, then fails the chain
# naming this step, so the healthcheck alerts. It used to drop the errors silently: from
# 24 Oct 2026 no new cheque was filed and nothing said so.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) checks_archive ==="
./venv/bin/python -c "
import sys, virtual_office_archive as v
import datetime
# Sunday's 01:30 run reads every thread; other runs only the last two weeks
# (virtual_office_archive.ROUTINE_DAYS).
now = datetime.datetime.now(datetime.timezone.utc)
full = now.isoweekday() == 7 and now.hour < 12
d = v.run(upload=True, since_days=None if full else v.ROUTINE_DAYS)
print('archived:', {k: d[k] for k in d if k not in ('new_files', 'errors')})
for e in d.get('errors') or []:
    print('MAILBOX ERROR:', e, file=sys.stderr)
if not d.get('mailboxes'):
    print('NO MAILBOX READ: no Gmail sign-in could be used, so nothing was archived', file=sys.stderr)
sys.exit(1 if d.get('errors') or not d.get('mailboxes') else 0)
"
