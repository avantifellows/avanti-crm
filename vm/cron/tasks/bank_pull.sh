#!/usr/bin/env bash
# Pull the latest Chase bank credits via the Stripe FC feed (insert-only-new + cross-source dedup).
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) bank_pull ==="
./venv/bin/python -c "import stripe_fc_import as s; print(chr(0x2192), s.run())"
