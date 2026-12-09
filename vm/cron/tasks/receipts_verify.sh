#!/usr/bin/env bash
# Did the receipts really go out? Search every connected mailbox for each filed receipt not yet
# confirmed (receipt_queue.check_sent): records receipt_verified, marks receipts sent from Gmail
# as sent, flags any marked sent that no mailbox has. A mailbox it can't read is printed and makes
# this step exit 1; the nightly chain still takes its backup, then fails naming this step.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) receipts_verify ==="
./venv/bin/python -c "
import sys, receipt_queue as q
r = q.check_sent('system', since=q.AUTOGEN_SINCE)
print(chr(0x2192), {k: (len(v) if isinstance(v, list) else v) for k, v in r.items()})
for m in r['marked_but_not_found']:
    print('MARKED SENT, NOT IN ANY MAILBOX:', m, file=sys.stderr)
for e in r['errors']:
    print('MAILBOX ERROR:', e, file=sys.stderr)
sys.exit(1 if r['errors'] else 0)
"
