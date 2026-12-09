#!/usr/bin/env bash
# Incremental Donor Files sync, then READ and CLASSIFY the new files.
#
# The sync alone was not enough: it types a new file from its folder, and that is the classifier
# that filed laptop invoices as "Agreement / Grant Letter". Adjudicating 100 real disagreements
# put the model at 76% right against the rule-based type's 16%, and 84% where the model says
# high confidence — so new files now get read, and a verdict is promoted only where TWO
# independent reads agree at high confidence. Everything else stays in the review queue.
#
# Cheap when idle: llm_seen means only genuinely new or changed descriptions cost anything, so a
# quiet hour makes zero API calls. The --limit values are a cost fuse, not a target — a bulk
# upload of 2,000 files works through over several hourly ticks instead of one large bill.
#
# Human decisions are never touched: anything carrying an inline-edit, reviewed-backfill or
# llm-promote changelog entry is skipped by every step below.
set -e; set -o pipefail
CHAIN=donor_files . "$(dirname "$0")/../guard.sh"
. "$(dirname "$0")/../lib.sh"
echo "=== $(date -u) donor_files_sync ==="

# Each step is fenced (guard.sh): recorded, the next one still runs, and the task fails at the end
# if any did. They used to swallow failures with an echo and exit 0.
fenced sync ./venv/bin/python reorg/file-dumps/refresh_live.py

# Read the new files. Two independent passes; each is a no-op when there is nothing new.
fenced llm_pass1 ./venv/bin/python donor_file_llm_type.py --limit 300
fenced llm_pass2 ./venv/bin/python donor_file_llm_type.py --pass2 --limit 300

# DELIBERATELY READ-ONLY: this job reads and proposes, it does NOT write type_section.
#
# It used to end with `donor_file_promote.py --apply`, and that removed the human checkpoint
# without anyone deciding to. On 2026-08-03 the job promoted 2,829 rows across four hourly ticks
# while a backfill read was still filling in — every one through the two-read high-confidence
# gate, and the content was what had been agreed, but nobody saw the dry run first.
#
# Promotion stays a deliberate, reviewed step. Run it by hand when you want it:
#     ./venv/bin/python donor_file_promote.py            # dry run — what would change
#     ./venv/bin/python donor_file_promote.py --apply    # after reading the above
# (The hourly `donor_file_promote.py --report` that used to sit here only printed; removed.)
chain_ok
