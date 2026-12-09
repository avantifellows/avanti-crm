#!/usr/bin/env bash
# File the receipt / acknowledgement PDF for every AF USA gift that will need one
# (receipt_queue.autogenerate), so Bank Recon → Receipts only ever has "send" left to do.
# Last step of the money chain: after reconcile, so newly tagged gifts are included. A gift that
# fails is printed and makes this step exit 1 (the money healthcheck alerts); the rest still run.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) receipts_autogen ==="
./venv/bin/python -c "
import sys, receipt_queue as q
r = q.autogenerate()
print(chr(0x2192), 'generated', len(r['generated']), [g['receipt_no'] for g in r['generated']])
for f in r['failed']:
    print('RECEIPT FAILED:', f, file=sys.stderr)
sys.exit(1 if r['failed'] else 0)
"
