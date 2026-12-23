#!/usr/bin/env bash
# Money chain (01:00, 07:00, 13:00, 19:00 UTC): pull money in, then reconcile — ordered so
# reconcile always sees the freshest deposits. Each task is single-purpose in ../tasks.
# The MOST failure-sensitive chain (bank pulls + reconcile) — a silent failure means
# stale money data, so it carries the same lock + dead-man signal as nightly (guard.sh).
set -e
set -o pipefail

CHAIN=money
. "$(dirname "$0")/../guard.sh"

. "$(dirname "$0")/../lib.sh"
T="$(dirname "$0")/../tasks"

# Every step is FENCED (guard.sh): a failure is recorded and the chain carries on, then fails at
# the end. One feed's outage (Chase FC, Razorpay)
# used to stop every step behind it, so a bank-feed hiccup also skipped Stripe and the reconcile.
fenced bank_pull "$T/bank_pull.sh"
fenced razorpay  "$T/razorpay_pull.sh"
# after razorpay, so an RP receipt finds the Razorpay gift it belongs to; parsed PDFs are cached
fenced india_80g ./venv/bin/python -m housekeeping step 80g_receipts
# provisional receipts for India giving-page gifts the webhook couldn't email (india_provisional_receipt.py)
fenced india_provisional ./venv/bin/python -m housekeeping step india_provisional
fenced stripe    "$T/stripe_pull.sh"
# an archived donor who gave again gets their account (and giving page) back (donor_revive.py)
fenced revive_donors ./venv/bin/python -m housekeeping step revive_donors
# receipts for AF USA giving-page gifts the webhook couldn't email, and ACH that cleared since (giving_receipts.py).
# It sends only where server._is_prod(); lib.sh doesn't set AVANTI_ENV, so this crontab says it (until
# 9 Dec 2026 every run answered "skipped: not prod" and no provisional receipt was ever retried).
fenced us_giving_receipts env AVANTI_ENV=production ./venv/bin/python -m housekeeping step us_giving_receipts
# a refunded (or re-tagged) gift's receipt: stamp it void, rename its PDF, note it on the account
# (receipt_void.py). Production env for the same reason as the step above: the Drive rename is prod-only.
fenced void_receipts env AVANTI_ENV=production ./venv/bin/python -m housekeeping step void_receipts
# organisers' emails: retries any gift email that didn't go; the 13:00 UTC run (18:30 IST) sends summaries
fenced fundraiser_digest ./venv/bin/python -m housekeeping step fundraiser_digest
# DAF / workplace gifts held in Chariot (chariot_api_import.py); before reconcile, which links them
fenced chariot   "$T/chariot_pull.sh"
fenced reconcile "$T/reconcile.sh"
fenced receipts  "$T/receipts_autogen.sh"
# No step here opens a mailbox (Dec 2026): 80G receipts and Fidelity reports that arrive by email are
# searched for only when an admin presses it (mail_searches.py).

chain_ok
