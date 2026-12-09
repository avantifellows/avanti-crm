#!/usr/bin/env bash
# Nightly Mailchimp reconcile (both directions): pull MC → CRM (members/tags/lists),
# then push CRM → MC ('All Contacts' + tag-list membership) + pull unsub/clean back
# into contacts.mail_status. Idempotent. Key comes from Secret Manager via ADC.
set -e
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) mailchimp_sync ==="
./venv/bin/python -c "import mailchimp_api as m, json; print(chr(0x2192), json.dumps(m.nightly(), default=str))"
