"""SQLite store for the CRM — the source of truth for master + human data.

crm.sqlite is canonical for the *master* tables (accounts, grants, contacts)
and the human tables (tasks, profile notes, instructions, team, changelog).
The team edits these in the web app; the pipeline never overwrites them.

The pipeline still produces *derived* data (activity, summaries,
comm-status, account brief, …) as parquet in GCS. refresh_derived() imports the
genuinely-derived tables into SQLite and downloads the accounts/grants/contacts
parquet locally so the web app can *overlay* computed fields (summary,
comm_status, last_contact) onto the canonical rows by id — without clobbering
human edits. WAL mode + a single Cloud Run instance = one writer; Litestream
replicates the file to GCS.
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import sqlite3
import sys as _sys
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

class _LazyPandas:
    """pandas, imported on first use. Every cron task imports this module, and most of them
    never touch a DataFrame; importing pandas (+ numpy, pyarrow) up front was ~70 MB per
    process on a VM that runs a few hundred of them a day. The first attribute access imports
    it and puts the real module in this global, so later calls pay nothing."""
    def __getattr__(self, name):
        import pandas
        globals()["pd"] = pandas
        return getattr(pandas, name)


pd = _LazyPandas()

import account_names
import contact_hygiene
import datastore
import gazetteer
import funder_type
from constants import GRANT_STATUS_ENDED

DB_PATH = os.environ.get("AVANTI_SQLITE_PATH", str(datastore.TABLES_DIR / "crm.sqlite"))

# Master tables — canonical in SQLite, web-editable, never overwritten by refresh.
CANONICAL = {"accounts", "grants", "contacts"}

# Monthly money columns, in FISCAL order (Apr -> Mar) — the convention every money table
# and feed in the CRM already follows (budget_feed._MONTH_COLS, budget_lines'
# budget_april..budget_march). Defined once: grant_allocations and budget_projection both
# carry the same twelve, and two lists that must agree are one list.
MONTH_COLS = ["m_apr", "m_may", "m_jun", "m_jul", "m_aug", "m_sep",
              "m_oct", "m_nov", "m_dec", "m_jan", "m_feb", "m_mar"]

HUMAN_DDL = {
    "accounts": ('CREATE TABLE IF NOT EXISTS accounts ('
                 'account_id TEXT PRIMARY KEY, account_name TEXT, type TEXT, fr_poc TEXT, '
                 'board_poc TEXT, fc_nfc TEXT, engagement_level TEXT, domain TEXT, discord_channel TEXT, '
                 'summary TEXT, notes TEXT, created_by TEXT, created_at TEXT)'),
    "grants": ('CREATE TABLE IF NOT EXISTS grants ('
               'grant_id TEXT PRIMARY KEY, grant_code TEXT, account TEXT, grant_name TEXT, status TEXT, '
               'fy21_amount TEXT, fy22_amount TEXT, fy23_amount TEXT, fy24_amount TEXT, fy25_amount TEXT, '
               'fy26_amount TEXT, fy27_amount TEXT, fy28_amount TEXT, fy29_amount TEXT, '
               'fy30_amount TEXT, fy31_amount TEXT, fy32_amount TEXT, '
               'currency TEXT, entity TEXT, likelihood TEXT, '
               'fr_poc TEXT, cost_centre TEXT, discord_channel TEXT, '
               'proposal_link TEXT, budget_link TEXT, kpi_link TEXT, mou_link TEXT, '
               'reports_link TEXT, notes TEXT, '
               'created_by TEXT, created_at TEXT)'),
    "contacts": ('CREATE TABLE IF NOT EXISTS contacts ('
                 'contact_id TEXT PRIMARY KEY, account TEXT, full_name TEXT, primary_email TEXT, '
                 'other_emails TEXT, job_title TEXT, organisation TEXT, linkedin TEXT, '
                 'partner TEXT, location TEXT, comm_status TEXT, last_contact_on TEXT, '
                 'priority TEXT, notes TEXT, created_by TEXT, created_at TEXT)'),
    "tasks": ('CREATE TABLE IF NOT EXISTS tasks ('
              'task_id TEXT PRIMARY KEY, title TEXT, account TEXT, "grant" TEXT, contact TEXT, '
              'assignee TEXT, deadline TEXT, status TEXT, notes TEXT, created_by TEXT, created_at TEXT)'),
    # Institutions — the umbrella legal entity. Accounts + contacts map to one
    # via institution_id; the institution rolls up their giving (it never holds
    # donations itself). legal_name/domain are the canonical official identity.
    "institutions": ('CREATE TABLE IF NOT EXISTS institutions ('
                     'institution_id TEXT PRIMARY KEY, legal_name TEXT, domain TEXT, '
                     'aliases TEXT, sector TEXT, notes TEXT, created_by TEXT, created_at TEXT)'),
    # PRIVATE per-user address book (a personal Google Contacts import). DELIBERATELY separate
    # from `contacts`: it is NOT in CANONICAL, `_rows("contacts")` never reads it, and it is only
    # ever served through searchPrivateContacts, which hard-filters owner == the caller. So these
    # rows cannot leak into the shared donor lists no matter how many contact read-paths exist.
    # `owner` is the owner's login email. All TEXT (flag-column rule). emails/phones are the raw
    # values joined by " · " (display only — not parsed into the shared model).
    "private_contacts": ('CREATE TABLE IF NOT EXISTS private_contacts ('
                         'pc_id TEXT PRIMARY KEY, owner TEXT, first_name TEXT, last_name TEXT, '
                         'full_name TEXT, org TEXT, title TEXT, emails TEXT, phones TEXT, '
                         'city TEXT, region TEXT, country TEXT, notes TEXT, labels TEXT, '
                         'source TEXT, created_at TEXT)'),
    # Dismissed duplicate-group suggestions ("not a duplicate") so they don't
    # resurface in the Duplicates panel. `key` = "<kind>:<sorted,joined,ids>".
    "merge_ignores": ('CREATE TABLE IF NOT EXISTS merge_ignores ('
                      'key TEXT PRIMARY KEY, kind TEXT, "user" TEXT, created_at TEXT)'),
    # A summary concern the team marked handled from Tasks. Hides that account's concern until
    # a newer message re-raises it (concern_tasks.live).
    "concern_resolutions": ('CREATE TABLE IF NOT EXISTS concern_resolutions ('
                            'resolution_id TEXT PRIMARY KEY, account_id TEXT, headline TEXT, why TEXT, '
                            'as_of TEXT, level TEXT, resolved_by TEXT, resolved_at TEXT)'),
    # Reporting timelines: scheduled report obligations per grant (or per account
    # for individual gifts that have no grant). Surfaced as a task 2 weeks before
    # `deadline` (see server.getTodos). Parents stored by id so renames don't break.
    "reporting_timelines": ('CREATE TABLE IF NOT EXISTS reporting_timelines ('
                            'reporting_id TEXT PRIMARY KEY, series_id TEXT, grant_id TEXT, account_id TEXT, '
                            'report_type TEXT, report_format TEXT, deadline TEXT, '
                            'status TEXT, done_on TEXT, created_by TEXT, created_at TEXT, '
                            'needs_program TEXT, needs_finance TEXT, notes TEXT)'),
    # Admin-managed dropdown lists (the internal MASTER-PLAN doc, not in this repo #10). One row per option:
    # value = the stable key logic matches, label = the editable display string. The
    # funnel_bucket/probability/out_label columns are used only by status lists
    # (grant_status) so the derived funnel is data-driven. is_system="1" locks the value
    # (logic-bound lists — entity/team_role/…). PK = list_name+value.
    "list_options": ('CREATE TABLE IF NOT EXISTS list_options ('
                     'list_name TEXT, value TEXT, label TEXT, sort_order INTEGER, '
                     'active TEXT, is_system TEXT, funnel_bucket TEXT, probability INTEGER, '
                     'out_label TEXT, updated_by TEXT, updated_at TEXT, '
                     'PRIMARY KEY (list_name, value))'),
    # Donor Drive files index (the internal PLAN-donor-files-view doc, not in this repo). One row per Drive file
    # from the reorg walk, enriched (Gemini description) + CRM-aligned (donor/grant/FY).
    # Web-owned (in _SKIP_SQL) so the nightly parquet refresh never clobbers the
    # human-edited classification cols (grant_id/fy/file_type/review_status/tag/notes).
    # Seeded once from reorg/file-dumps/file_index.sqlite via a donor_files.parquet
    # snapshot; new Drive files are folded in by the incremental refresh. file_id =
    # the Google Drive file id (stable PK). grant_source records how grant was resolved.
    "donor_files": ('CREATE TABLE IF NOT EXISTS donor_files ('
                    'file_id TEXT PRIMARY KEY, donor TEXT, acc_id TEXT, name TEXT, mime TEXT, '
                    'file_type TEXT, grant_id TEXT, grant_source TEXT, type_section TEXT, '
                    'sub_type TEXT, confidence TEXT, class_note TEXT, '
                    'fy TEXT, fy_source TEXT, description TEXT, drive_url TEXT, orig_path TEXT, '
                    'review_status TEXT, tag TEXT, notes TEXT, updated_by TEXT, updated_at TEXT)'),
    # Funder update meetings per grant (the comms calendar). status:
    # scheduled|held|missed|rescheduled. source: manual|gcal (GCal capture later).
    "grant_meetings": ('CREATE TABLE IF NOT EXISTS grant_meetings ('
                       'meeting_id TEXT PRIMARY KEY, grant_id TEXT, account_id TEXT, '
                       'scheduled_on TEXT, status TEXT, held_on TEXT, owner TEXT, '
                       'source TEXT, title TEXT, notes TEXT, created_by TEXT, created_at TEXT)'),
    # Cost-centre budgets from the Budget Dashboard (budget.avantifellows.org).
    # Loaded from data/sources/<csv> for now; a future API pull refreshes the
    # same table via replace_cost_centre_budgets(). Keyed (fy, cost_centre).
    "cost_centre_budgets": ('CREATE TABLE IF NOT EXISTS cost_centre_budgets ('
                            'fy TEXT, cost_centre TEXT, business_unit TEXT, department TEXT, '
                            'budget_owner TEXT, cost_centre_id TEXT, annual_budget INTEGER DEFAULT 0, '
                            'dash_allocated INTEGER DEFAULT 0, dash_remaining INTEGER DEFAULT 0, '
                            'source TEXT, updated_at TEXT, PRIMARY KEY(fy, cost_centre))'),
    # Budget-Dashboard PROJECTION export (budget.avantifellows.org/cost-centres/export.csv):
    # one row per Cost Centre × Expense Head × Line Item × Employee × Grant allocation.
    # This is the *monthly* per-line allocation (≈₹44M for FY26-27), NOT the annual
    # cost-centre budget (≈₹532M — that stays in cost_centre_budgets). Its value is that
    # every line is already grant- and canonical-expense-head-tagged, so we use it to show
    # per-grant cost-centre/head breakdowns and to flag grant↔cost-centre mismatches against
    # the CRM (which stays source of truth). grant_id holds the "EXF-PUN"-style code that
    # matches grants.grant_id and budget_lines.grant_code. Refreshed wholesale per FY via
    # replace_budget_projection(); no PK (many rows share cost_centre/head). Lean, query-
    # driven columns only — af_id/FC-NFC dropped (no planned query; FC/NFC is junk). `dli`
    # (the DONOR line item the row is booked against) was added 2026-09-15: it is the key
    # that derives grant_allocations' two Allocated measures from this feed's two views.
    # Maps a donor budget's raw line ("Centre teachers (6)", "Chromebooks") to one of the
    # 24 canonical expense heads, so the Budgets view can group messy line items into clean
    # heads. Keyed by the raw line text (shared across grants). source='fuzzy' rows are
    # auto-assigned + refreshable; source='manual' rows are human overrides and never
    # re-fuzzed. See server._fuzzy_expense_head / _seed_expense_head_map.
    "expense_head_map": ('CREATE TABLE IF NOT EXISTS expense_head_map ('
                         'source_value TEXT PRIMARY KEY, expense_head TEXT, expense_type TEXT, '
                         'confidence TEXT, source TEXT, updated_at TEXT)'),
    "budget_projection": ('CREATE TABLE IF NOT EXISTS budget_projection ('
                          'fy TEXT, cost_centre TEXT, business_unit TEXT, department TEXT, '
                          'budget_owner TEXT, expense_type TEXT, expense_head TEXT, '
                          'line_item TEXT, employee TEXT, donor TEXT, grant_id TEXT, '
                          'cost_centre_id TEXT, '
                          'amount_inr REAL DEFAULT 0, pct_line REAL DEFAULT 0, '
                          'source TEXT, updated_at TEXT, dli TEXT, '
                          # The 12 monthly figures behind amount_inr (the ANNUAL total).
                          # The feed has always served them and `budget_api.normalise_rows`
                          # has always parsed them; until 2026-09-16 they were dropped on
                          # the floor, so any question narrower than the year — "what of
                          # this is still re-taggable?" — had to be pro-rated from the
                          # annual figure instead of read. JNV PMU's Rs 91.3 L of untagged
                          # Sep-Mar spend was 56% of the year applied to Rs 1.63 cr, not a
                          # number anyone could look up.
                          + ", ".join(f"{c} REAL DEFAULT 0" for c in MONTH_COLS) + ')'),
    # Budget-app GRANT ALLOCATIONS export (grant x line item x measure, monthly).
    # A DIFFERENT feed from budget_projection above: no cost centre and no expense head,
    # but it carries the thing the projection doesn't — the donor's own budget LINE ITEMS
    # per grant, each with three measures (Committed / Allocated - Budget / Allocated -
    # Projection), an annual figure and the 12-month Apr-Mar split (m_apr..m_mar).
    # It is the BUDGET APP's assertion of the grant's line-item budget, and it does NOT
    # agree with budget_lines (the FR-authored Consolidated Budgets sheet the CRM owns and
    # feeds outward): measured on the 2026-27 export, 26 of 38 shared grant codes matched
    # to the rupee and 12 did not, and the export carried 8 grant codes the sheet has
    # never had. So it is kept SEPARATE and never merged into budget_lines — same posture
    # as budget_projection (shown and checked, never adopted). Refreshed per FY via
    # replace_grant_allocations(), per MEASURE: the two Allocated measures re-derived from the
    # live projection views (source='api'), Committed from the daily Budget connector pull
    # (source='connector', since 18 Dec 2026; a hand export before). No PK (three measures share
    # a grant+line key).
    "grant_allocations": ('CREATE TABLE IF NOT EXISTS grant_allocations ('
                          'fy TEXT, donor TEXT, donor_code TEXT, fc_nfc TEXT, '
                          'grant_code TEXT, grant_name TEXT, commitment_status TEXT, '
                          'carry_forward TEXT, line_item TEXT, measure TEXT, '
                          'annual_inr REAL DEFAULT 0, months_total_inr REAL DEFAULT 0, '
                          'm_apr REAL DEFAULT 0, m_may REAL DEFAULT 0, m_jun REAL DEFAULT 0, '
                          'm_jul REAL DEFAULT 0, m_aug REAL DEFAULT 0, m_sep REAL DEFAULT 0, '
                          'm_oct REAL DEFAULT 0, m_nov REAL DEFAULT 0, m_dec REAL DEFAULT 0, '
                          'm_jan REAL DEFAULT 0, m_feb REAL DEFAULT 0, m_mar REAL DEFAULT 0, '
                          'source TEXT, updated_at TEXT)'),
    # Grant-prospect tracker (a funder we're cultivating but who isn't a donor
    # yet). 1:1 with an account — an account IS a prospect iff it has a row
    # here. Surfaced in the Prospects view + a card on the account page.
    # `prospects` retired (stage model) — folded into accounts.stage + cultivation
    # fields and dropped by _migrate_drop_prospects_table. No longer in HUMAN_DDL so
    # it isn't recreated on startup.
    "donor_notes": 'CREATE TABLE IF NOT EXISTS donor_notes (account_id TEXT, ts TEXT, "user" TEXT, note TEXT)',
    "contact_notes": 'CREATE TABLE IF NOT EXISTS contact_notes (contact_id TEXT, ts TEXT, "user" TEXT, note TEXT)',
    # Mailing lists (the internal PLAN-mailing-lists doc, not in this repo). Mailchimp is the audience system; the CRM
    # owns contacts and tags them into lists. `mailing_lists` = the list catalog + how each
    # list maps back to Mailchimp for the two-way sync: membership_kind='tag' pushes as a tag
    # on the Master audience; ='audience' pushes as add/remove from that event audience.
    "mailing_lists": ('CREATE TABLE IF NOT EXISTS mailing_lists ('
                      'list_name TEXT PRIMARY KEY, label TEXT, family TEXT, '
                      'mc_audience_id TEXT, mc_tag TEXT, membership_kind TEXT, '
                      'active TEXT, sort_order INTEGER, created_by TEXT, created_at TEXT)'),
    # `contact_lists` = the many-to-many membership. source: mailchimp|manual|auto (a manual
    # add/remove always wins over an auto rule — see P4). PK stops a contact being double-added.
    "contact_lists": ('CREATE TABLE IF NOT EXISTS contact_lists ('
                      'contact_id TEXT, list_name TEXT, source TEXT, '
                      'added_by TEXT, added_at TEXT, '
                      'PRIMARY KEY (contact_id, list_name))'),
    "comms_tags": 'CREATE TABLE IF NOT EXISTS comms_tags (post_id TEXT PRIMARY KEY, cost_centre TEXT, tagged_by TEXT, tagged_at TEXT)',
    # web-managed thumbnail cache (NOT pipeline-derived → refresh_derived leaves it alone)
    "comms_photos": 'CREATE TABLE IF NOT EXISTS comms_photos (file_id TEXT PRIMARY KEY, thumb BLOB, fetched_at TEXT)',
    # Tier-B field-post classification cache (one row per post, computed once by the
    # LLM classifier; manual tags in comms_tags still win). is_field_update TEXT "1"/"".
    "comms_classify": ('CREATE TABLE IF NOT EXISTS comms_classify (post_id TEXT PRIMARY KEY, '
                       'is_field_update TEXT, cost_centre TEXT, donor_account_id TEXT, '
                       'confidence REAL, reason TEXT, model TEXT, classified_at TEXT)'),
    "donor_kb": 'CREATE TABLE IF NOT EXISTS donor_kb (account_id TEXT PRIMARY KEY, facts TEXT, facts_updated_at TEXT, facts_by TEXT)',
    "donor_kb_sources": ('CREATE TABLE IF NOT EXISTS donor_kb_sources ('
                         'account_id TEXT, source_id TEXT, kind TEXT, name TEXT, fingerprint TEXT, '
                         'extract TEXT, link TEXT, pulled_at TEXT, PRIMARY KEY (account_id, source_id))'),
    "donor_chat": 'CREATE TABLE IF NOT EXISTS donor_chat (account_id TEXT, ts TEXT, role TEXT, text TEXT)',
    # Comms-engagement opportunities — AI-classified from account_events (email/Discord)
    # and FR-added/confirmed. AI rows: created_by='ai', status='Suggested', keyed by
    # source_ref for idempotent re-detection (left alone once a human confirms/edits).
    "comms_engagements": ('CREATE TABLE IF NOT EXISTS comms_engagements ('
                          'engagement_id TEXT PRIMARY KEY, account_id TEXT, account TEXT, '
                          'type TEXT, title TEXT, event_date TEXT, date_status TEXT, '
                          'is_opportunity TEXT, comms_suggestion TEXT, status TEXT, '
                          'source TEXT, source_ref TEXT, confidence TEXT, owner TEXT, '
                          'link TEXT, notes TEXT, created_by TEXT, created_at TEXT, updated_at TEXT, '
                          # the triggering email/Discord message (snippet + deep link + when),
                          # so the UI can expand a tile to show what the AI classified it from.
                          'source_text TEXT, source_link TEXT, source_ts TEXT)'),
    "instructions": ('CREATE TABLE IF NOT EXISTS instructions ('
                     'instruction_id TEXT PRIMARY KEY, text TEXT, "user" TEXT, ts TEXT, status TEXT, outcome TEXT)'),
    # team_id is the identity: generated once, never edited, never reused. `initials` is a
    # DISPLAY handle — see the internal PLAN-team-identity doc, not in this repo. Records stamp team_id, so renaming
    # initials rewrites nothing.
    "team": 'CREATE TABLE IF NOT EXISTS team (team_id TEXT, initials TEXT, name TEXT, email TEXT, other_emails TEXT, discord_id TEXT)',
    "events": ('CREATE TABLE IF NOT EXISTS events ('
               'event_id TEXT PRIMARY KEY, name TEXT, location TEXT, year TEXT, entity TEXT, raw TEXT, '
               'created_by TEXT, created_at TEXT)'),
    "event_attendance": ('CREATE TABLE IF NOT EXISTS event_attendance ('
                         'event_id TEXT, contact_id TEXT, status TEXT, name TEXT)'),
    # Annual renewal target for an individual donor — "ask them again, same time,
    # same amount as last year". Generated from giving history; one per account.
    # One target ask per (account, entity) — a donor who gives in both AF India
    # and AF USA carries a target in each. target_id = "<account_id>:<entity>".
    "target_gifts": ('CREATE TABLE IF NOT EXISTS target_gifts ('
                     'target_id TEXT PRIMARY KEY, account_id TEXT, contact_id TEXT, amount REAL, currency TEXT, '
                     'entity TEXT, expected_date TEXT, basis_date TEXT, basis_amount REAL, '
                     'status TEXT, owner TEXT, manual TEXT, updated_by TEXT, updated_at TEXT)'),
    "changelog": ('CREATE TABLE IF NOT EXISTS changelog ('
                  'ts TEXT, "user" TEXT, table_name TEXT, row_id TEXT, action TEXT, field TEXT, old TEXT, new TEXT, '
                  'source TEXT)'),
    "user_activity": ('CREATE TABLE IF NOT EXISTS user_activity ('
                      'email TEXT PRIMARY KEY, last_seen TEXT, first_seen TEXT, total_visits INTEGER DEFAULT 0)'),
    "donations": ('CREATE TABLE IF NOT EXISTS donations ('
                  'donation_id TEXT PRIMARY KEY, platform TEXT, date TEXT, year TEXT, '
                  'currency TEXT, amount REAL, amount_usd REAL, '
                  'donor_name TEXT, donor_email TEXT, donor_phone TEXT, company TEXT, '
                  'bank_ref TEXT, payment_method TEXT, '
                  'account_name TEXT, account_id TEXT, contact_id TEXT, tag_type TEXT, '
                  'match_amount REAL, fees REAL, net_amount REAL, '
                  'source_link TEXT, source_tab TEXT, source_row INTEGER, '
                  'poc TEXT, notes TEXT, ingested_at TEXT, '
                  'parent_donation_id TEXT, entity TEXT, bank_deposit_id TEXT, legal_entity TEXT, '
                  'fee_stripe REAL, fee_platform REAL, receipt_link TEXT, '
                  'employer_account_id TEXT, '
                  'ack_receipt_no TEXT, ack_receipt_link TEXT, ack_receipt_sent_at TEXT)'),
    "donation_aliases": ('CREATE TABLE IF NOT EXISTS donation_aliases ('
                         'alias TEXT PRIMARY KEY, account_id TEXT, contact_id TEXT, '
                         'added_by TEXT, added_at TEXT)'),
    # Small key→value store for app-level identifiers that aren't credentials and
    # don't warrant a table of their own (e.g. the Stripe Financial Connections
    # customer + linked-account ids). The secret (sk_live_…) stays in Secret Manager.
    "app_config": ('CREATE TABLE IF NOT EXISTS app_config ('
                   'key TEXT PRIMARY KEY, value TEXT, updated_by TEXT, updated_at TEXT)'),
    # One row per scheduled job and per step inside it (job_runs.py owns the schema): when it
    # ran, how long, ok/failed, its summary line and the error tail. Written by cron chains, the
    # pipeline and housekeeping; read by connector_health and the connector.
    "job_runs": __import__("job_runs").SCHEMA,
    # The retired donor_enrich job's record of the next_steps text it wrote (a hash), kept so
    # summaries.clear_ai_next_steps can tell its text from a person's. Drop after Jan 2027.
    "donor_summary_state": ('CREATE TABLE IF NOT EXISTS donor_summary_state ('
                            'account_id TEXT PRIMARY KEY, fp TEXT, generated_at TEXT, next_steps_hash TEXT)'),
    # Who to talk to at an account (account_people.py): a contact's role there — primary,
    # relationship, deal team, EA, programme/CSR, signatory — plus a one-line note.
    # AI summaries per account / contact / active grant (summaries.py, the internal PLAN-summaries doc, not in this repo).
    # Written only by compare-and-swap on generated_at; dirty_at = when a note or correction
    # asked for a refresh. summary_history gets a row whenever a body actually changes.
    "summaries": ('CREATE TABLE IF NOT EXISTS summaries (kind TEXT, entity_id TEXT, body TEXT, fp TEXT, '
                  'model TEXT, generated_at TEXT, last_attempt_at TEXT, last_error TEXT, attempts INTEGER, '
                  'dirty_at TEXT, human_overrides TEXT, PRIMARY KEY (kind, entity_id))'),
    "summary_history": ('CREATE TABLE IF NOT EXISTS summary_history (kind TEXT, entity_id TEXT, '
                        'generated_at TEXT, model TEXT, fp TEXT, body TEXT)'),
    "account_people": ('CREATE TABLE IF NOT EXISTS account_people ('
                       'account_id TEXT, contact_id TEXT, role TEXT, note TEXT, updated_by TEXT, updated_at TEXT, '
                       'PRIMARY KEY (account_id, contact_id, role))'),
    # OCR cache of Virtual Office check scans (Gemini reads each once): payer/drawer,
    # the DAF recommender, amount, check no, date, and the scan Drive link. matched to
    # a donation by amount+date. Enriches remote-deposit receipts (virtual_office.py).
    "vo_checks": ('CREATE TABLE IF NOT EXISTS vo_checks ('
                  'file_id TEXT PRIMARY KEY, payer TEXT, recommender TEXT, amount REAL, '
                  'check_no TEXT, check_date TEXT, memo TEXT, scan_link TEXT, '
                  'matched_donation_id TEXT, ocr_at TEXT)'),
}

# Web-schema seed sources (parquet) for the canonical master tables, + which
# columns to take. Used once, when a canonical table is still empty.
_SEED_SRC = {
    "accounts": ("sheet_accounts",
                 ["account_id", "account_name", "type", "fr_poc", "board_poc", "fc_nfc", "engagement_level", "notes"]),
    "grants": ("sheet_grants",
               ["grant_id", "account", "grant_name", "status", "fy26_amount", "fy27_amount", "currency",
                "entity", "likelihood", "fr_poc", "cost_centre", "discord_channel",
                "proposal_link", "budget_link", "kpi_link", "mou_link", "notes"]),
    "contacts": ("sheet_contacts",
                 ["contact_id", "account", "full_name", "primary_email", "other_emails", "job_title",
                  "organisation", "linkedin", "priority", "notes"]),
}

# Tables NOT imported into SQLite by refresh/seed (canonical lives in SQLite;
# sheet_* are only seed sources; human tables are owned here).
_SKIP_SQL = set(HUMAN_DDL) | {"sheet_accounts", "sheet_grants", "sheet_contacts", "sheet_team"}

# Derived tables that have been RETIRED: never (re)create them from parquet again.
#
# Deliberately NOT folded into _SKIP_SQL, which means "human-owned, must never be
# replace-written over the live canonical DB" and is re-exported as
# datastore._protected_tables(). A retired derived table is not human-owned, and saying so
# there makes datastore.write() refuse it as if it held notes/archived rows.
#
# Why this exists at all: retiring a derived table takes TWO lists. server.DERIVED is the
# READ path; the WRITE path is _import_derived, which globs every parquet under
# data/tables/ and to_sql(…, if_exists="replace") — and refresh_derived downloads them all
# from GCS first. Dropping `todos` (step 8c and its builder are deleted) without this
# shipped to prod on 2026-09-08: _migrate_drop_todos_table dropped the table on boot and
# the refresh re-created it seconds later from the stale gs://…/data/tables/todos.parquet
# the pipeline last wrote — all 1,481 rows. The blob can be deleted too; that just saves a
# download per refresh, it is not what makes this correct.
_RETIRED_TABLES = {"todos", "account_briefs", "account_concerns"}   # last two: Dec 2026, kept 30 days


@contextmanager
def _conn():
    """Open a SQLite connection as a context manager that BOTH commits/rolls back
    the transaction AND closes the connection on exit.

    Note `with sqlite3.connect(...) as c` only commits/rolls back — it does NOT
    close, so every caller doing `with _conn() as c:` used to leak the connection
    (its db + WAL -wal/-shm file handles) until GC. Under a long-lived process that
    makes thousands of calls (the test suite; a busy server), leaked fds pile up and
    eventually hit the OS per-process limit ("Too many open files"). The inner
    `with c:` preserves the existing commit-on-success / rollback-on-error semantics;
    the `finally: c.close()` releases the handles. Every `with _conn() as c:` call
    site keeps working unchanged."""
    c = sqlite3.connect(DB_PATH, timeout=30)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("PRAGMA busy_timeout=5000")
    try:
        with c:
            yield c
    finally:
        c.close()


# ensure_schema() is called by every write path — webdb.insert, each replace_*, the
# donor-file tools — but its work only needs doing once per process per database: the DDL
# plus ~77 migrations, several of them multi-table rewrites. On prod one pass costs ~3s, and
# boot was making five of them (every replace_* triggers another), so ~15s of a 23s boot was
# the same migrations over and over, with deploy.sh health-gating /healthz on the far side.
# It also printed each migration's summary five times, which is why the boot log showed
# "afu-mirror: 3/3" repeatedly.
#
# Memoised per DB path, NOT per process: tests point DB_PATH at a fresh tmp file each time,
# and each of those still deserves its own full run. And the memo is re-verified with one
# sqlite_master scan before it is trusted, because a path we have already seen can hold a
# NEW database — tests/test_web_actions.py deletes the file and calls ensure_schema() again
# to exercise the changelog migration, and prod could in principle be restored underneath a
# running process. Cost of the probe is one query against a table list; cost of getting it
# wrong is a silently unmigrated database, so it is worth paying every call.
#
# One semantic change, and it is the intended one: a migration now fires once per PROCESS
# (i.e. once per boot) rather than on every write. These are one-shot repairs of historical
# data, so a row written later in the same process is not their business — the next boot
# picks it up. Nothing should be relying on a mid-process re-run; if something ever needs
# one, call ensure_schema(force=True) at that site rather than removing the memo.
_SCHEMA_READY: set[str] = set()


def _schema_intact() -> bool:
    """True if every HUMAN_DDL table is present — the cheap guard behind the memo. Any
    missing table means "not the database we ran migrations against", so re-run."""
    try:
        with _conn() as c:
            have = {r[0] for r in c.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
    except sqlite3.Error:
        return False
    return not (set(HUMAN_DDL) - have)


def ensure_schema(force: bool = False):
    """Create every human table and run the migrations. Idempotent, and skipped when this
    process has already done it for this database (see _SCHEMA_READY). force=True re-runs
    it deliberately — for a caller that has just changed the schema underneath itself."""
    key = os.path.abspath(DB_PATH)
    if not force and key in _SCHEMA_READY and _schema_intact():
        return
    _run_schema_and_migrations()
    _SCHEMA_READY.add(key)


def _run_schema_and_migrations():
    with _conn() as c:
        for ddl in HUMAN_DDL.values():
            c.execute(ddl)
    # Before every migration: several read Avanti's private config (org_config.py).
    import org_config
    org_config.seed()
    _migrate_target_gifts_pk()
    _migrate_donor_files_pk()
    # BEFORE _migrate_columns: it would otherwise add the year-keyed carry columns as empty
    # siblings of the old one, and the rename would then have nothing to carry the figures on.
    _migrate_year_carry()
    _migrate_columns()
    _migrate_grant_status()
    _migrate_grant_term_dates()
    _migrate_rename_qualified_lead()
    _migrate_drop_grant_program()
    _migrate_trim_account_links()
    _migrate_drop_posture_columns()
    _migrate_archived_flag()
    _migrate_flag_columns()
    _migrate_drop_prospects_table()
    _migrate_drop_todos_table()
    _migrate_strip_orphan_account_tags()
    _migrate_receipt_links()
    _migrate_stripe_receipts_ours()
    _migrate_receipt_backfill()
    _migrate_reverse_mis_carry()
    import task_grid                    # tasks.status "open" -> "Open" (the grid's dropdown spelling)
    task_grid.migrate_status_case()
    _migrate_team_roles()
    _migrate_team_indexes()
    _migrate_target_gift_owners()
    _migrate_override_to_pinned_note()
    _migrate_grant_codes()
    _migrate_park_dup_grant_codes()
    _migrate_board_poc()
    _migrate_flex_cost_centre_tags()
    # After every migration that writes a grant amount, so whatever they leave behind is
    # stored as plain digits.
    _migrate_grant_money_format()
    _migrate_freeze_budget_lines()
    _migrate_grant_type_from_account()
    _once("grant_fc_nfc_from_account", __import__("grant_fcra").backfill)   # FC/NFC moved to the grant (Dec 2026)
    _migrate_wm_employer_account()
    _migrate_normalize_other_emails()
    _migrate_normalize_contact_phones()
    __import__("partner_links").migrate(); __import__("contact_profile").repair(); __import__("account_people").migrate()   # idempotent: partner links; profile/title repairs; gatekeeper_ea -> ea
    __import__("giving_vehicle").migrate()   # once per BACKFILL version, blanks only


def _once(name: str, fn) -> None:
    """Run a dated, one-time data fix once per database, then never again.

    Every process start runs the whole migration list — each cron task imports webdb, so
    roughly hourly — and a fix that sets a value outright re-applies each time, putting a
    hand edit back within the hour (the "ghost revert" class; memory note
    startup-migrations-rerun-hourly). Wrapping such a fix here records it in app_config
    under `migration_done:<name>` once it has run. Plain SQL, not config_set: that calls
    ensure_schema, which is what is running this."""
    key = f"migration_done:{name}"
    with _conn() as c:
        if c.execute("SELECT 1 FROM app_config WHERE key=? AND value='1'", (key,)).fetchone():
            return
    fn()
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO app_config (key, value, updated_by, updated_at) "
                  "VALUES (?, '1', 'migration', ?)", (key, now_iso()))


def _migrate_normalize_contact_phones():
    """Clean phones stored before contact_phones.normalize() existed (Google's " ::: " separator,
    one number in two formats). Idempotent; a no-op once clean or where the table is absent."""
    import contact_phones
    contact_phones.normalize_all()


def _migrate_grant_type_from_account():
    """Fill the blank `grants.grant_type`s from the grant's account type, so the funder
    type (CSR / Individual / Foundation / Award) can be a COLUMN and not just a filter.

    It was blank on 176 of 275 grants (170 of them live) — Foundation 96, Corporate 71 by
    account type — which is why the Giving page only ever offered it as a dropdown nobody
    could read off a row. The mapping lives in `funder_type.FROM_ACCOUNT_TYPE`
    (Corporate → Corporate, Foundation → Foundation, Individual → Individual) and is shared with
    `server.saveRecord`, so a grant created after this runs inherits the same way and the
    blanks don't come back. Accounts typed `Other`, or with no type at all, imply nothing
    and are left blank — 3 grants — rather than guessed at.

    Grants join accounts by NAME (`grants.account`; there is no account_id column on
    grants), which is also what `getPipeline` resolves on.

    Three parts, with idempotency deliberately different for each:
      * the alias fold (funder_type._ALIASES, empty since `Corporate` became a real grant
        type on 2026-11-19) is value-keyed and runs every boot;
      * the backfill is guarded by a run-once flag, so an editor who later CLEARS a type
        on purpose doesn't have it silently re-filled on the next restart;
      * the accounts whose type infers the WRONG funder type (`funder_type.account_fixes()` —
        a list in Avanti's private org config) are set
        absolutely, under a key that carries a digest of that list, so a database that
        already ran the backfill still picks them up AND a later edit to the list re-applies
        rather than being swallowed by an already-set flag.
    """
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("grants")').fetchall()}
        if "grant_type" not in cols:
            return
        # --- always: fold a non-canonical stored value onto the enum ---
        n_alias = 0
        for g in c.execute("SELECT grant_id, grant_type FROM grants "
                           "WHERE TRIM(IFNULL(grant_type,''))<>''").fetchall():
            canon = funder_type.normalize(g["grant_type"])
            if canon != (g["grant_type"] or "").strip():
                c.execute("UPDATE grants SET grant_type=? WHERE grant_id=?", (canon, g["grant_id"]))
                n_alias += 1
        has_cfg = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_config'").fetchone()
        has_acct = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone()

        def _done(key):
            r = c.execute("SELECT value FROM app_config WHERE key=?", (key,)).fetchone() if has_cfg else None
            return bool(r) and str(r[0] or "") == "1"

        def _mark(key):
            if has_cfg:
                c.execute("INSERT OR REPLACE INTO app_config(key,value,updated_by,updated_at) "
                          "VALUES(?,'1','system',?)", (key, now_iso()))

        # --- once: inherit the account's type for the blanks ---
        n_fill = n_skip = None
        if has_acct and not _done("grant_type_from_account"):
            name2type = {r["account_name"]: (r["type"] or "")
                         for r in c.execute("SELECT account_name, type FROM accounts").fetchall()}
            n_fill, n_skip = 0, 0
            for g in c.execute("SELECT grant_id, account FROM grants "
                               "WHERE TRIM(IFNULL(grant_type,''))=''").fetchall():
                t = funder_type.from_account_type(name2type.get(g["account"] or "", ""))
                if not t:
                    n_skip += 1
                    continue
                c.execute("UPDATE grants SET grant_type=? WHERE grant_id=?", (t, g["grant_id"]))
                n_fill += 1
            _mark("grant_type_from_account")

        # --- per list version: the accounts the inheritance cannot get right ---
        # Its OWN key, not the backfill's: a database that already ran the backfill (staging, a
        # dev copy) must still pick these up. And the key carries a digest of the LIST, so
        # adding an account to funder_type.account_fixes() re-applies it instead of being
        # swallowed by a flag an earlier release already set.
        n_fix = None
        fixes_key = "grant_type_account_fixes_" + funder_type.fixes_version()
        if not _done(fixes_key):
            n_fix = 0
            for acct, want in funder_type.account_fixes().items():
                cur = c.execute("UPDATE grants SET grant_type=? WHERE account=? "
                                "AND IFNULL(grant_type,'')<>?", (want, acct, want))
                n_fix += cur.rowcount or 0
            _mark(fixes_key)

        bits = [f"folded {n_alias}"] if n_alias else []
        if n_fill is not None:
            bits.append(f"inherited {n_fill} from the account type")
            bits.append(f"left {n_skip} blank (account implies nothing)")
        if n_fix:
            bits.append(f"asserted {n_fix} across the {len(funder_type.account_fixes())} listed accounts")
        if bits:
            print("[webdb] grant-type: " + ", ".join(bits))


def _migrate_flex_cost_centre_tags():
    """Reclassify grant cost_centre tags that named a flexible-funding CLASS (or a real centre
    under an old label) rather than an unknown one:
      - 'COE' → 'Flexible — CoEs' (flexible money for the CoE class; see server._FLEX_CLASSES),
      - 'Product - School to Work' → 'Career Services' (a real FY budget centre; BCG's grant).
    Value-keyed and idempotent — only rows still holding the exact old tag are touched, so it's
    a no-op once applied and never clobbers a later human edit. Other flexible tags (bare
    'Flexible', 'Org wide …') are deliberately left for a human to pick the right sub-type in
    the grant's cost-centre picker. Single-column UPDATE, so no other grant field is disturbed."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return
        c.execute("UPDATE grants SET cost_centre='Flexible — CoEs' WHERE TRIM(cost_centre)='COE'")
        c.execute("UPDATE grants SET cost_centre='Career Services' "
                  "WHERE TRIM(cost_centre)='Product - School to Work'")


def _migrate_grant_money_format():
    """Grant money columns store plain digits — strip the decoration from every one.

    `grants.fyNN_amount` / `fyNN_carry` are TEXT. one grant held "6,03,66,800" in fy27 and
    "₹58,967,875" in fy28: the app's `_num` strips commas so the UI read them right, while
    SQL, the MCP connector and every CSV consumer read ₹6 and ₹0. The strip rule is
    `grant_guards.normalise_amount` — THE one rule, shared with the write path, because the
    first version of this migration stripped commas only and left the ₹-prefixed siblings
    behind. Idempotent (a clean value has nothing to strip) and conservative: a value that
    is not a number once stripped is LEFT ALONE and printed, because rewriting money nobody
    can parse is worse than leaving it where a human sees it (a grant once
    held the literal "set" in an amount column — that needs a person, not a regex)."""
    import grant_guards                              # lazy: grant_guards imports webdb back
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return
        cols = [r[1] for r in c.execute('PRAGMA table_info("grants")').fetchall()
                if re.match(r"^fy\d{2}_(amount|carry)$", r[1])]
        if not cols:
            return
        done, skipped = [], []
        for col in cols:
            for gid, code, raw in c.execute(
                    f'SELECT grant_id, grant_code, "{col}" FROM grants '
                    f'WHERE IFNULL("{col}", \'\') <> \'\'').fetchall():
                out = grant_guards.normalise_amount(raw)
                if out is None:
                    skipped.append(f"{code or gid}.{col}={raw!r}")
                    continue
                if out == str(raw):
                    continue                          # already plain digits
                c.execute(f'UPDATE grants SET "{col}"=? WHERE grant_id=?', (out, gid))
                done.append((gid, col, str(raw), out))
    # Logged outside the connection — log_change opens its own.
    for gid, col, raw, out in done:
        log_change("grants", gid, "edit", "migration:grant-money-format",
                   [{"field": col, "old": raw, "new": out}])
    if done:
        print(f"[webdb] grant-money-format: normalised {len(done)} amount(s) to plain digits")
    if skipped:
        print("[webdb] grant-money-format: LEFT ALONE (not a number): " + "; ".join(skipped))


# What `budget_lines.source` says now that nothing re-reads the sheet: the rows are the
# FY2026-27 "Consolidated Budgets" tab as it stood when it was locked, 31 March 2026.
BUDGET_LINES_FROZEN_SOURCE = "sheet-fy27-lock"


def _migrate_freeze_budget_lines():
    """Stamp `budget_lines` as the frozen FY27 sheet snapshot it now is.

    The "Consolidated Budgets" tab was the FY2026-27 budgeting input and was locked on
    31 March 2026. `build_model` re-read it nightly until 2026-09-16 and `budget_feed`
    shipped the rows onward as each grant's Committed, so a March snapshot was presented
    six months later as a live assertion — 21 of 44 committed grants disagreed with the
    budget app and 13 carried Rs 3.81 cr more Committed than the CRM had funds for.

    The read is gone (CRM/budget contract rule 2: the budget app owns line items). The
    table stays — it is still the record of what FR authored for FY27 — so every row is
    stamped with where it came from and when it stopped moving, and the Budgets view says
    so on screen rather than letting the rows read as current. Idempotent; adds the column
    only if the table exists (it is pipeline-materialised, absent on a fresh env)."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='budget_lines'").fetchone():
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("budget_lines")').fetchall()}
        if "source" not in cols:
            c.execute('ALTER TABLE budget_lines ADD COLUMN source TEXT')
        n = c.execute("UPDATE budget_lines SET source=? WHERE IFNULL(source,'')<>?",
                      (BUDGET_LINES_FROZEN_SOURCE, BUDGET_LINES_FROZEN_SOURCE)).rowcount or 0
    if n:
        print(f"[webdb] budget_lines: stamped {n} row(s) {BUDGET_LINES_FROZEN_SOURCE} "
              "(the Consolidated Budgets tab is no longer re-read)")


def _migrate_board_poc():
    """Rename accounts.as_vg → board_poc (the senior board sponsor — was an AS/VG/Both
    enum, now a team-member pick) and seed board_role for the standing board members so
    the board_poc picker is populated. Idempotent: renames only when as_vg still exists,
    and only fills blank board_role. (contacts.board_poc + team.board_role columns are
    added by _migrate_columns from _COLUMN_MIGRATIONS.)"""
    with _conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("accounts")').fetchall()}
        if "as_vg" in cols and "board_poc" not in cols:
            c.execute('ALTER TABLE accounts RENAME COLUMN as_vg TO board_poc')
        elif "as_vg" in cols and "board_poc" in cols:   # both present (partial state) — fold across
            c.execute("UPDATE accounts SET board_poc=as_vg WHERE IFNULL(board_poc,'')='' AND IFNULL(as_vg,'')<>''")
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team'").fetchone():
            tcols = {r[1] for r in c.execute('PRAGMA table_info("team")').fetchall()}
            if "board_role" in tcols:                   # AS/VG are board members
                c.execute("UPDATE team SET board_role='Board Member' "
                          "WHERE initials IN ('AS','VG') AND IFNULL(board_role,'')=''")


def _migrate_team_roles():
    """Seed the new team columns for existing members so the role gate keeps the
    current FR team as editors: blank role → 'editor', blank department →
    'Fundraising', blank active → '1'. Admin is granted to AS (the CRM owner) so
    there's always someone who can manage the Team page. Idempotent (only fills
    blanks; re-sets the AS admin)."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team'").fetchone():
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("team")').fetchall()}
        if "role" not in cols:
            return
        # active backfill is gated on role still being blank (a pre-migration row);
        # otherwise re-running this would reactivate any member an admin had set
        # inactive (active='' is the off value, indistinguishable from 'never set').
        c.execute("UPDATE team SET active='1'            WHERE IFNULL(role,'')='' AND IFNULL(active,'')=''")
        c.execute("UPDATE team SET department='Fundraising' WHERE IFNULL(department,'')=''")
        c.execute("UPDATE team SET role='editor'        WHERE IFNULL(role,'')=''")
        c.execute("UPDATE team SET role='admin'          WHERE UPPER(IFNULL(initials,''))='AS' AND role IS NOT 'admin'")
    _migrate_repoint_donor_folder_links()
    _migrate_clear_placeholder_tags()
    _migrate_grant_status_ended()
    _migrate_grant_poc_to_account()
    _migrate_team_ids()
    _migrate_board_poc_sentinels()


def _migrate_team_indexes():
    """Email is the team's identity (matches the auth login match); initials are a
    unique short handle stamped on records. Enforce both with partial unique
    indexes (non-empty only, so blank rows don't collide). Best-effort: if legacy
    data already holds a duplicate, log and skip rather than crash startup."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team'").fetchone():
            return
        for name, col in (("ux_team_email", "email"), ("ux_team_initials", "initials")):
            try:
                c.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS {name} ON team({col}) "
                          f"WHERE IFNULL({col},'')<>''")
            except sqlite3.OperationalError as e:
                print(f"[webdb] team index {name} skipped: {e}")


def _migrate_override_to_pinned_note():
    """The old `accounts.summary_override` (the amber 'Team note' pinned above the
    dossier) is being unified into the notes thread: one note can be pinned = the
    standing steer. Migrate each non-blank override into a pinned donor_note, once.
    Idempotent (skips accounts that already have a pinned note). The override column
    is left as a shadow (non-destructive)."""
    with _conn() as c:
        tbls = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        if "accounts" not in tbls or "donor_notes" not in tbls:
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("accounts")').fetchall()}
        if "summary_override" not in cols:
            return
        pinned_accts = {r[0] for r in c.execute(
            "SELECT account_id FROM donor_notes WHERE IFNULL(pinned,'')='1'").fetchall()}
        rows = c.execute("SELECT account_id, summary_override FROM accounts "
                         "WHERE IFNULL(summary_override,'') <> ''").fetchall()
        for aid, text in rows:
            if aid in pinned_accts:
                continue
            c.execute('INSERT INTO donor_notes(account_id, ts, "user", note, pinned) '
                      "VALUES(?,?,?,?,'1')", (aid, now_iso(), "migrated", text))


def _migrate_target_gift_owners():
    """Normalise a free-typed target-gift owner (a teammate's full name) to their initials
    token, so it matches every other record and _who / filters resolve it. (The older
    first-name owners were fixed once on prod and that hardcoded step is gone.)"""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='target_gifts'").fetchone():
            return
        # Manual target gifts let owner be free-typed (e.g. a full name); the form is
        # a team picker now. Map any owner that matches a team member's full name → initials.
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team'").fetchone():
            name2ini = {}
            for r in c.execute("SELECT initials, name FROM team").fetchall():
                ini = (r["initials"] or "").strip().upper()
                nm = (r["name"] or "").strip().lower()
                if ini and nm:
                    name2ini[nm] = ini
            for r in c.execute("SELECT target_id, owner FROM target_gifts").fetchall():
                o = (r["owner"] or "").strip()
                if o and o.lower() in name2ini and name2ini[o.lower()] != o:
                    c.execute("UPDATE target_gifts SET owner=? WHERE target_id=?",
                              (name2ini[o.lower()], r["target_id"]))


def _migrate_clear_placeholder_tags():
    """Two files hold the string "— tag" — the placeholder text of the box that used to invite you
    to type into `tag`. Somebody clicked it, saved, and the placeholder became the value.

    That box is gone (tag is machine-only now; free text lives in `notes`), so the leftovers are
    just noise in a column the dedupe and revision tools parse. Only ever clears that exact string,
    so every real tag — `dup-of:`, `superseded-by:`, `pii-delete-from-drive` — is untouched."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='donor_files'"
                         ).fetchone():
            return
        n = c.execute("UPDATE donor_files SET tag='' WHERE TRIM(tag)=?", ("— tag",)).rowcount or 0
    if n:
        print(f"[webdb] tags: cleared the placeholder from {n} row(s)")
        export_donor_files_to_parquet()


def _migrate_grant_status_ended():
    """Rename the grant status "Closed" to "Grant Complete / Ended" (2026-08-28).

    "Closed" read as ambiguous next to Rejected and Deprioritized — it was doing the work of
    "this grant ran its course", but a reader could just as easily take it for "we closed the
    file on them". The new wording says which.

    This renames the stored VALUE, not just a display label, because the app renders the stored
    string almost everywhere (status pills, list cells, the CSV dump) and reads the admin list's
    `label` only inside Admin → Lists. A label-only change would have shown the new wording in one
    dropdown and the old one in every table.

    Two writes, both idempotent:
      - the 50 grants carrying the old value;
      - the retired `grant_status` option row, so the dropdown doesn't offer both spellings.
        Seeding is add-only from the code ENUMS, which no longer holds "Closed", so it stays gone.

    Code that classifies a status still recognises the old spelling (`constants.DEAD_GRANT_STATUS`,
    `_ASK_STAGE_PROB`, `list_admin._GS_SEED`) — a pre-rename export or a stale parquet row must not
    silently fall out of the funnel."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'"
                         ).fetchone():
            return
        rows = c.execute("SELECT grant_id FROM grants WHERE status='Closed'").fetchall()
        if rows:
            c.execute("UPDATE grants SET status=? WHERE status='Closed'", (GRANT_STATUS_ENDED,))
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='list_options'"
                     ).fetchone():
            c.execute("DELETE FROM list_options WHERE list_name='grant_status' AND value='Closed'")
    for r in rows:
        log("grants", r["grant_id"], "inline-edit", f"status={GRANT_STATUS_ENDED}", "system")
    if rows:
        print(f"[webdb] grant status Closed → {GRANT_STATUS_ENDED}: {len(rows)} grant(s)")


# Every column that stamps a team member on a record. Used by _migrate_team_ids to swap
# initials → team_id. Verified against the live schema on 2026-08-31 (the previous list
# named four columns that do not exist, and the loop skipped them silently — that is how a
# rename orphaned 27 contacts and 8 tasks).
_TEAM_TOKEN_COLS = [
    ("accounts", "fr_poc"), ("accounts", "board_poc"),
    ("contacts", "owner"), ("contacts", "board_poc"),
    ("grants", "ops_poc"),
    ("tasks", "assignee"),
    ("target_gifts", "owner"),
    ("donations", "poc"),
]
# NOT here, deliberately:
#   donations.tagged_by — an AUDIT field, not an ownership token. It holds 'system' and email
#     addresses ('owner@example.org'), never initials, so swapping it would be
#     meaningless. It was in this list for one rehearsal and migrated 0 of 125 rows, which is
#     how the mistake surfaced.
#   open_questions.suggested_owner — parquet-derived, rebuilt nightly from source.
#
# Two kinds of value survive the swap on purpose, because neither names one member:
#   accounts.board_poc 'AS/VG' (12 rows) and 'Both' (2) — multi-person sentinels.
#   contacts.owner 'NS' (2) — initials with no team row behind them.
# They keep rendering as the raw handle, exactly as they do today.


def team_id_for(email: str, initials: str = "") -> str:
    """Mint a stable team id. Derived from the email so every environment — prod, staging, a
    local snapshot — computes the SAME id for the same person, which matters because these
    ids end up stamped on records that move between them.

    Opaque on purpose: `TM-asha` would read better in a raw table and would be wrong the
    day someone's name or address changes, which is the exact mistake this replaces."""
    import hashlib
    seed = (email or "").strip().lower() or f"initials:{(initials or '').strip().upper()}"
    return "TM-" + hashlib.sha256(seed.encode()).hexdigest()[:8]


def _migrate_team_ids():
    """Give every team member a stable id, then repoint every stamped record at it.

    Initials were doing three jobs — identity, display and input — and because identity and
    display were the same string, changing the display rewrote 3,488 records. That is what
    `rename_team_initials` existed to do, and on 2026-08-31 it moved 21 donor accounts to the
    wrong person. After this, records point at `team_id`; initials are a label, and renaming
    one touches nothing.

    The token is swapped IN PLACE: the nine columns keep their names and TEXT type, only the
    value changes. No second column, so there is no half-migrated state to reason about.

    Idempotent. Safe to re-run: a value that is already a TM- id is left alone, and the swap
    is keyed on an exact match against a known member's initials, so a stray string that
    happens to look like initials is never touched."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='team'").fetchone():
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("team")').fetchall()}
        if "team_id" not in cols:
            return                                    # _migrate_columns has not run yet
        members = c.execute("SELECT rowid, initials, email, IFNULL(team_id,'') FROM team").fetchall()
        minted = 0
        for rid, ini, email, tid in members:
            if tid:
                continue
            c.execute("UPDATE team SET team_id=? WHERE rowid=?", (team_id_for(email, ini), rid))
            minted += 1
        # initials → team_id, for the swap below
        by_ini = {}
        for ini, tid in c.execute("SELECT initials, team_id FROM team WHERE IFNULL(initials,'')<>''"):
            by_ini[(ini or "").strip().upper()] = tid
        swapped = 0
        for table, col in _TEAM_TOKEN_COLS:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                             (table,)).fetchone():
                continue
            tcols = {r[1] for r in c.execute(f'PRAGMA table_info("{table}")').fetchall()}
            if col not in tcols:
                print(f"[webdb] team-ids: {table}.{col} missing from the schema — records "
                      f"stamped there will NOT be migrated. Fix _TEAM_TOKEN_COLS.",
                      file=_sys.stderr)
                continue
            for ini, tid in by_ini.items():
                if not tid:
                    continue
                swapped += c.execute(
                    f"UPDATE {table} SET {col}=? WHERE UPPER(TRIM(IFNULL({col},'')))=?",
                    (tid, ini)).rowcount or 0
    if minted or swapped:
        print(f"[webdb] team-ids: minted {minted} id(s), repointed {swapped} stamped record(s)")


def _migrate_board_poc_sentinels():
    """Turn the 'AS/VG' and 'Both' sentinels into real team ids.

    `accounts.board_poc` is a single-person column that 14 rows were using to say TWO people
    sponsor the relationship — 12 spelled it 'AS/VG' and 2 spelled it 'Both'. Both mean the
    two co-CEOs. Because neither is a team token, those rows survived the
    2026-08-31 team_id migration as raw handles: they render as literal text, they match no
    join, and 'Both' does not even say who.

    The column holds a COMMA-SEPARATED list of team_ids now, which is how `cost_centre` and
    `reporting_frequency` already work in this schema, and which `_who()` on the frontend
    already splits and resolves. So the fix is a value change, not a schema change.

    Scoped to the two exact sentinel strings and gated on both board members existing, so it
    cannot touch a row that names one person. Idempotent."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
            return
        if "board_poc" not in {r[1] for r in c.execute('PRAGMA table_info("accounts")').fetchall()}:
            return
        ids = {}
        for ini in ("AS", "VG"):
            row = c.execute("SELECT team_id FROM team WHERE UPPER(IFNULL(initials,''))=? "
                            "AND IFNULL(team_id,'')<>''", (ini,)).fetchone()
            if row:
                ids[ini] = row[0]
        if len(ids) != 2:
            return                                   # team not migrated yet — try next boot
        both = f"{ids['AS']},{ids['VG']}"
        n = c.execute("UPDATE accounts SET board_poc=? WHERE board_poc IN ('AS/VG','Both')",
                      (both,)).rowcount or 0
    if n:
        print(f"[webdb] board-poc: {n} 'AS/VG'/'Both' row(s) -> two real team ids")


def _migrate_grant_poc_to_account():
    """Retire the per-grant FR POC: a grant's fundraising owner is its ACCOUNT's (2026-08-28).

    The grant-level column drifted from the account in silence — no view showed both, so five
    grants were owned by someone other than their account's POC without anyone having chosen
    that, and 125 sat blank because the field is easy to forget on create. The field is gone from
    the interface (`SCHEMA["Grants"]`, `_INLINE_EDIT["grant"]`) and every read now resolves
    through `server._grant_fr_poc`.

    Two steps, in order, both idempotent:

    1. **Copy up, never over.** Where a grant names a POC and its account has none, the grant's
       value becomes the account's — that owner was recorded somewhere real and would otherwise
       be lost. Only fills a blank account, so it can never overwrite a deliberate account owner,
       and a second grant on the same account can't fight the first.
    2. **Clear the column**, so the value can't be read back or dumped into the Giving CSV as a
       stale second opinion. Each cleared grant is logged with the value it held, so the Edit log
       is the recovery path.

    Where the two disagreed, the owner confirmed the ACCOUNT's POC wins in every case (five accounts:
    three companies and two individual donors) — step 1 leaves those accounts untouched by
    design, and step 2 drops the overrides."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'"
                         ).fetchone():
            return
        gcols = {r[1] for r in c.execute('PRAGMA table_info("grants")').fetchall()}
        if "fr_poc" not in gcols:
            return
        # 1. copy up into accounts that have no POC of their own
        filled = c.execute(
            "SELECT a.account_id, a.account_name, MIN(g.fr_poc) poc FROM accounts a "
            "JOIN grants g ON g.account = a.account_name "
            "WHERE IFNULL(a.fr_poc,'')='' AND IFNULL(g.fr_poc,'')<>'' "
            "GROUP BY a.account_id, a.account_name").fetchall()
        for r in filled:
            c.execute("UPDATE accounts SET fr_poc=? WHERE account_id=?", (r["poc"], r["account_id"]))
        # 2. clear the retired grant column
        cleared = c.execute("SELECT grant_id, fr_poc FROM grants "
                            "WHERE IFNULL(fr_poc,'')<>''").fetchall()
        if cleared:
            c.execute("UPDATE grants SET fr_poc='' WHERE IFNULL(fr_poc,'')<>''")
    for r in filled:
        log("accounts", r["account_id"], "inline-edit", f"fr_poc={r['poc']}", "system")
        log("accounts", r["account_id"], "note",
            f"FR POC {r['poc']} taken from this account's grant when the per-grant POC was "
            "retired — the account had none.", "system")
    for r in cleared:
        log("grants", r["grant_id"], "inline-edit", "fr_poc=", "system")
    if filled or cleared:
        print(f"[webdb] grant POC retired: {len(filled)} account(s) filled, "
              f"{len(cleared)} grant(s) cleared")


def _migrate_repoint_donor_folder_links():
    """Repoint each restructured donor's `folder_link` to its canonical donor-root
    folder (the June-2026 Drive reorg left many links aimed at deep/empty section
    subfolders — e.g. one donor pointed at a nested, since-trashed 'FY 2026-27' folder).

    Absolute UPDATE per account_id; only writes rows whose link actually differs, so
    it's idempotent and a no-op once applied. One-time on-disk backup on first change.
    Folder ids are the canonical donor roots, drive_config.donor_roots() (Avanti's
    private config)."""
    import drive_config
    REPOINT = drive_config.donor_roots()
    base = "https://drive.google.com/drive/folders/"
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
            return
        acols = [r[1] for r in c.execute("PRAGMA table_info(accounts)").fetchall()]
        if "folder_link" not in acols or "account_id" not in acols:
            return
        if not c.execute("SELECT 1 FROM accounts LIMIT 1").fetchone():
            return  # accounts not loaded — don't write a half-baked DB
        acc_changes = []
        for aid, fid in REPOINT.items():
            want = base + fid
            row = c.execute("SELECT folder_link FROM accounts WHERE account_id=?", (aid,)).fetchone()
            if row is not None and (row["folder_link"] or "") != want:
                acc_changes.append((aid, want))
        # grant-level: each restructured donor's grants point their (broken, often
        # since-trashed) folder_link at the donor root. proposal/budget links are file
        # ids → stable across the move, untouched. account_id -> name to match grants.account.
        grant_changes = []
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            gcols = [r[1] for r in c.execute("PRAGMA table_info(grants)").fetchall()]
            if "folder_link" in gcols and "account" in gcols:
                name_by_id = {r["account_id"]: (r["account_name"] or "").strip()
                              for r in c.execute("SELECT account_id, account_name FROM accounts").fetchall()}
                for aid, fid in REPOINT.items():
                    nm = name_by_id.get(aid)
                    if not nm:
                        continue
                    want = base + fid
                    for r in c.execute("SELECT grant_id, folder_link FROM grants WHERE account=?", (nm,)).fetchall():
                        if (r["folder_link"] or "") != want:
                            grant_changes.append((r["grant_id"], want))
    if not acc_changes and not grant_changes:
        return  # already correct — no-op

    bak = DB_PATH + ".pre-folderlinks"  # one-time restore point before first write
    if not os.path.exists(bak):
        try:
            b = sqlite3.connect(DB_PATH); b.execute(f"VACUUM INTO '{bak}'"); b.close()
            print(f"[webdb] folder-links: backup → {bak}")
        except Exception as e:
            print(f"[webdb] folder-links: backup skipped ({type(e).__name__}: {e})")

    with _conn() as c:
        for aid, want in acc_changes:
            c.execute("UPDATE accounts SET folder_link=? WHERE account_id=?", (want, aid))
        for gid, want in grant_changes:
            c.execute("UPDATE grants SET folder_link=? WHERE grant_id=?", (want, gid))
    print(f"[webdb] folder-links: repointed {len(acc_changes)} account + {len(grant_changes)} grant folder_link(s)")


def _migrate_stripe_receipts_ours():
    """Clear the "platform-issued" sentinel off AF USA Stripe gifts so they get AF's own
    receipt (receipts.variant_for → 'tax'; receipt_queue.autogenerate files it on the next
    money run). _migrate_receipt_links used to stamp every receipt-less Stripe gift — three
    in 2026, Donorbox ones among them. Upgrade-only and idempotent: once cleared, nothing
    re-stamps a Stripe row, so this is a no-op on every later startup."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='donations'").fetchone():
            return
        n = c.execute("UPDATE donations SET receipt_link='' WHERE entity='AF USA' AND platform='Stripe' "
                      "AND receipt_link='platform-issued'").rowcount
    if n:
        print(f"[webdb] stripe-receipts: {n} Stripe gift(s) now get AF's own receipt")


def _migrate_receipt_links():
    """Populate donations.receipt_link so the app shows each AF USA gift's donor
    receipt (or that one is missing).

    Two sources, both idempotent (absolute SETs; only writes rows that differ):
      1. Platform gifts (Benevity / Crowdrise / Give-Freely / Bonterra / Fidelity) →
         sentinel "platform-issued": the platform sends the donor receipt, so these are
         never a gap. NOT Stripe: Stripe is AF USA's own processor (Donorbox and the
         giving pages charge through it), so AF is the donee and issues the receipt —
         Donorbox's own email isn't a proper receipt (Nov 2026). Stamping Stripe here
         blocked every new Stripe gift's receipt; _migrate_stripe_receipts_ours undoes it.
      2. Bank (Chase) gifts → the Drive URL of the AF-issued receipt, from
         qb/receipt_links.json ({donation_id: url}, built by qb/receipt_plan.py from
         the Drive receipt inventory matched on amount + donor + date).

    A blank receipt_link on a non-platform AF USA gift is therefore a real gap — a
    receipt AF still owes / hasn't filed. See qb/receipt_plan.py for the matching."""
    PLATFORMS = ("Benevity-USA", "Crowdrise", "Give-Freely", "Bonterra", "Fidelity")
    links_path = os.path.join(os.path.dirname(__file__), "data", "sources", "receipt_links.json")
    links = {}
    try:
        with open(links_path) as f:
            links = json.load(f)
    except (OSError, ValueError):
        links = {}

    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='donations'").fetchone():
            return
        cols = [r[1] for r in c.execute("PRAGMA table_info(donations)").fetchall()]
        if "receipt_link" not in cols:
            return
        if not c.execute("SELECT 1 FROM donations LIMIT 1").fetchone():
            return  # donations not loaded — don't write a half-baked DB
        # FILL-ONLY: only touch a BLANK receipt_link — never overwrite a real one. This
        # migration is a one-time gap-filler; receipts are now live-managed (generateReceipt
        # files a Drive PDF + sets the link). Re-asserting 'platform-issued' / stale JSON URLs
        # every startup used to clobber freshly generated receipts (incl. platform acks).
        qmarks = ",".join("?" * len(PLATFORMS))
        plat = [r["donation_id"] for r in c.execute(
            f"SELECT donation_id FROM donations WHERE entity='AF USA' "
            f"AND platform IN ({qmarks}) AND COALESCE(receipt_link,'')=''",
            PLATFORMS).fetchall()]
        # bank rows still MISSING a link (blank) → seed from the historical plan
        bank = []
        for did, url in links.items():
            row = c.execute("SELECT receipt_link FROM donations WHERE donation_id=?", (did,)).fetchone()
            if row is not None and (row["receipt_link"] or "") == "":
                bank.append((did, url))
    if not plat and not bank:
        return  # already correct — no-op

    bak = DB_PATH + ".pre-receiptlinks"  # one-time restore point before first write
    if not os.path.exists(bak):
        try:
            b = sqlite3.connect(DB_PATH); b.execute(f"VACUUM INTO '{bak}'"); b.close()
            print(f"[webdb] receipt-links: backup → {bak}")
        except Exception as e:
            print(f"[webdb] receipt-links: backup skipped ({type(e).__name__}: {e})")

    with _conn() as c:
        c.executemany("UPDATE donations SET receipt_link='platform-issued' WHERE donation_id=?",
                      [(d,) for d in plat])
        c.executemany("UPDATE donations SET receipt_link=? WHERE donation_id=?",
                      [(u, d) for d, u in bank])
    print(f"[webdb] receipt-links: {len(plat)} platform-issued + {len(bank)} bank receipt link(s)")


def _migrate_receipt_backfill():
    """Back-link the pre-existing manual receipts in Drive ("Donation Receipts") to
    their gifts + assign each a receipt number, from data/sources/receipt_backfill.json
    (not in git; canonical copy gs://avantifellows-avanti-crm/data/sources/receipt_backfill.json — a missing
    file is a no-op, the links and numbers it describes are already in the DB)
    (built by the reviewed matcher: HIGH donor-name + tight amount+date matches only;
    platform/DAF-batch files excluded). Also seeds the per-year AFU tax counters so the
    live generator continues past these historical numbers.

    Idempotent absolute-SET (only writes rows that differ) → no-op once applied;
    reversible by editing/removing the JSON. Numbers: AFU-<year>-#### (4-digit)."""
    path = os.path.join(os.path.dirname(__file__), "data", "sources", "receipt_backfill.json")
    try:
        with open(path) as f:
            bf = json.load(f)
    except (OSError, ValueError):
        return
    links = bf.get("links", {}); numbers = bf.get("numbers", {}); counters = bf.get("counters", {})
    if not links and not numbers:
        return
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='donations'").fetchone():
            return
        cols = [r[1] for r in c.execute("PRAGMA table_info(donations)").fetchall()]
        if "receipt_link" not in cols or "receipt_no" not in cols:
            return
        if not c.execute("SELECT 1 FROM donations LIMIT 1").fetchone():
            return
        n_link = n_no = 0
        for did, url in links.items():
            r = c.execute("SELECT receipt_link FROM donations WHERE donation_id=?", (did,)).fetchone()
            if r is not None and (r["receipt_link"] or "") != url:
                c.execute("UPDATE donations SET receipt_link=? WHERE donation_id=?", (url, did)); n_link += 1
        for did, no in numbers.items():
            r = c.execute("SELECT receipt_no FROM donations WHERE donation_id=?", (did,)).fetchone()
            if r is not None and (r["receipt_no"] or "") != no:
                c.execute("UPDATE donations SET receipt_no=? WHERE donation_id=?", (no, did)); n_no += 1
        # Seed the tax counters so the generator's next number continues past the
        # historical block. Raw SQL (NOT config_set — that calls ensure_schema and
        # would recurse into this migration); only raise, never lower.
        now = now_iso()
        for year, mx in counters.items():
            key = f"receipt_seq_tax_{year}"
            row = c.execute("SELECT value FROM app_config WHERE key=?", (key,)).fetchone()
            cur = int((row["value"] if row else "0") or "0")
            if int(mx) > cur:
                c.execute("INSERT OR REPLACE INTO app_config(key,value,updated_by,updated_at) "
                          "VALUES(?,?,?,?)", (key, str(int(mx)), "system", now))
    if n_link or n_no:
        print(f"[webdb] receipt-backfill: linked {n_link}, numbered {n_no}, counters {counters}")


def _migrate_year_carry():
    """The carried-balance column, walked to its year-keyed name. Before _migrate_columns.

    Two renames, chained, because prod may be sitting at either stop:

        opening_balance  ->  carry_forward  ->  fy27_carry

    Renames, never add-and-copy, so the figures ride along untouched and no dead column is
    left behind. `_migrate_columns` then adds fy26 and fy28..fy32 beside it.

    WHY THE NAME KEPT MOVING, in one place so the next reader gets it for free:
      - `opening_balance` was displayed APART from the year's amount and explicitly never
        added to it. Two figures for the same money on one screen, and for a rolled-over
        donor the prior grant had usually already booked one of them as its FY27 amount.
      - `carry_forward` fixed the display (it is a COMPONENT: Funds available = Budgeted +
        Carry forward) but was still undated — one column meaning "carried into the current
        year". That definition rots. On 1 April 2027 the same value would have been added to
        fy28_amount, silently, with nothing anywhere to notice it.
      - `fy27_carry` cannot be attributed to a year that is not its own.

    Every value in the column today is an FY26 closing balance, i.e. FY27's opening, so the
    rename lands them all on the right year with no per-row decision to make.

    No run-once flag: "does the old column still exist, and the new one not" is the guard,
    and it is exact — a second pass finds nothing to do.
    """
    hops = [("opening_balance", "carry_forward"), ("carry_forward", "fy27_carry")]
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return
        for old, new in hops:
            cols = {r[1] for r in c.execute('PRAGMA table_info("grants")').fetchall()}
            if old in cols and new not in cols:
                c.execute(f"ALTER TABLE grants RENAME COLUMN {old} TO {new}")
                print(f"[webdb] renamed grants.{old} -> grants.{new}")


def _migrate_reverse_mis_carry():
    """Undo the carry-forward the MIS backfill wrote into fy27_amount.

    WHAT WENT WRONG. mis_grant_backfill.py --carry-forward computed (commitment - spend)
    INDEPENDENTLY FOR EACH YEAR and added every year's gap to fy27_amount. But a year's
    unspent balance is consumed by the NEXT year's spending — the audited "Project Grants"
    schedule chains it, opening + received - used = closing. Summing the yearly gaps counts
    the same money again and again. It wrote Rs 7.33 cr into FY27 when the audited unspent
    across ALL donors at 31-Mar-2025 was Rs 1.53 cr — nearly 5x too much, and it missed
    one donor's real Rs 74 L entirely because that donor had no year that disagreed.

    So: subtract the carry back out. The exact per-grant amount is in the changelog under
    'mis-grant-backfill-carry', so this is a reversal and not a re-derivation.

    This used to place the audited FY25 closing balances in `grants.opening_balance` as
    well, and grant_opening_balance.py then rolled them forward to the FY26 closings. Both
    are gone (2026-09-09) — `grant_carry_forward` (archived) replaced them. Only
    the reversal survives, because the inflated fy27_amount it undoes was a real error.

    Idempotent via a run-once flag in app_config, NOT via "does fy27_amount look right" —
    the subtraction is relative, so a second unguarded pass would take the carry off
    twice. A test caught exactly that."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return

        done = c.execute("SELECT value FROM app_config WHERE key='carried_balance_fixed'"
                         ).fetchone() if c.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_config'").fetchone() else None
        if done and str(done[0] or "") == "1":
            return

        undone = 0
        for gid, old, new in c.execute(
                "SELECT row_id, old, new FROM changelog "
                "WHERE action='mis-grant-backfill-carry'").fetchall():
            g = c.execute("SELECT fy27_amount FROM grants WHERE grant_id=?", (gid,)).fetchone()
            if not g:
                continue
            carried = _money(new) - _money(old)
            if carried <= 0:
                continue
            c.execute("UPDATE grants SET fy27_amount=? WHERE grant_id=?",
                      (str(int(round(_money(g[0]) - carried))), gid))
            undone += 1

        c.execute("INSERT OR REPLACE INTO app_config(key,value,updated_by,updated_at) "
                  "VALUES('carried_balance_fixed','1','system',?)", (now_iso(),))
        if undone:
            print(f"[webdb] carried-balance: reversed {undone} bad carry(ies)")


def _money(v):
    """Parse a TEXT money column ('1,50,000' / '' / None) to a float."""
    import re as _re
    try:
        return float(_re.sub(r"[^\d.\-]", "", str(v or "")) or 0)
    except ValueError:
        return 0.0


def _migrate_strip_orphan_account_tags():
    """Drop account names from each contact's comma-list `account` that match no
    existing account — stranded by past merges/renames before the cascade became
    list-aware (showed as dead, unclickable chips). Idempotent; skips if the
    accounts table looks unpopulated so a half-loaded DB can't nuke every tag."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='accounts'").fetchone():
            return
        valid = {(r["account_name"] or "").strip().lower()
                 for r in c.execute("SELECT account_name FROM accounts").fetchall()
                 if (r["account_name"] or "").strip()}
        if not valid:
            return  # accounts not loaded yet — don't strip every contact's tags
        for r in c.execute("SELECT contact_id, account FROM contacts WHERE IFNULL(account,'') <> ''").fetchall():
            names = [s.strip() for s in str(r["account"] or "").split(",") if s.strip()]
            kept = [nm for nm in names if nm.lower() in valid]
            if len(kept) != len(names):
                c.execute("UPDATE contacts SET account=? WHERE contact_id=?",
                          (", ".join(kept), r["contact_id"]))


def _migrate_archived_flag():
    """Normalise the `archived` flag: legacy imports wrote the string '0' (which
    is TRUTHY in JS, so those records were wrongly hidden from the lists). Blank
    every not-archived sentinel so only '1' means archived."""
    with _conn() as c:
        for tbl in ("accounts", "contacts", "grants"):
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                continue
            cols = {r[1] for r in c.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            if "archived" not in cols:
                continue
            c.execute(f"UPDATE \"{tbl}\" SET archived='' "
                      "WHERE LOWER(IFNULL(archived,'')) IN ('0','false','no','n')")


def _migrate_flag_columns():
    """Same '0'/'false' → '' normalisation as archived, for the other TEXT flags
    (only '1' = true). '0' is truthy in JS *and* Python, so a literal '0' was read
    as on (e.g. target_gifts.manual='0' wrongly looked manually-edited). Idempotent;
    only rewrites the false-sentinels, never touches '1'."""
    targets = {"contacts": ["champion", "avanti_alum", "collaborator"], "donor_notes": ["pinned"],
               "contact_notes": ["pinned"], "target_gifts": ["manual"], "team": ["active", "agent_write"]}
    with _conn() as c:
        for tbl, flags in targets.items():
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                continue
            cols = {r[1] for r in c.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            for col in flags:
                if col in cols:
                    c.execute(f'UPDATE "{tbl}" SET "{col}"=\'\' '
                              f"WHERE LOWER(IFNULL(\"{col}\",'')) IN ('0','false','no','n')")


def _migrate_rename_qualified_lead():
    """Rename the first ask-ladder rung 'Marked for outreach' → 'Qualified lead' on any
    existing grants. Idempotent (no-op once renamed)."""
    with _conn() as c:
        c.execute("UPDATE grants SET status='Qualified lead' WHERE status='Marked for outreach'")


def _migrate_trim_account_links():
    """Strip leading/trailing whitespace from the by-name account link fields. Grants and
    contacts link to an account by its NAME (no FK), so a stray trailing space on either
    side silently breaks the match — e.g. accounts.account_name 'Example Bank ' vs grants.account
    'Example Bank' showed "No linked account" and lost the donations-by-year. Idempotent absolute
    SET; only rows that actually differ are touched. (A real account_id FK is the durable fix —
    tracked separately.)"""
    with _conn() as c:
        for sql in ("UPDATE accounts SET account_name=TRIM(account_name) WHERE account_name<>TRIM(account_name)",
                    "UPDATE grants   SET account=TRIM(account)           WHERE account<>TRIM(account)",
                    "UPDATE contacts SET account=TRIM(account)           WHERE IFNULL(account,'')<>TRIM(IFNULL(account,''))"):
            n = c.execute(sql).rowcount
            if n:
                print(f"[webdb] migrate: trimmed {n} row(s) — {sql.split()[1]}")


def _migrate_drop_grant_program():
    """Drop the defunct grants.program column — grants are tagged to cost centres now and
    program no longer gates completeness or shows in the UI. One-shot, idempotent; the
    deploy gate snapshots /data first. Wrapped so an old SQLite (no DROP COLUMN) just skips."""
    with _conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("grants")').fetchall()}
        if "program" not in cols:
            return
        try:
            c.execute("ALTER TABLE grants DROP COLUMN program")
            print("[webdb] migrate: dropped defunct grants.program column")
        except Exception as e:
            print("[webdb] migrate: could not drop grants.program (%s) — leaving it" % e)


_POSTURE_COLS = ("stage", "potential_support", "focus_area", "application_timeline",
                 "orgs_supported", "fund_size", "cultivation_link", "cultivation_entity",
                 "primary_contact_id")


def _migrate_drop_posture_columns():
    """Drop the retired stored-posture / cultivation columns from accounts. The pipeline
    is fully derived now (cultivation = a 'Qualified lead' ask), so nothing reads these —
    see the posture-layer retirement. One-shot, idempotent; the deploy gate snapshots
    /data first. Wrapped so an old SQLite (no DROP COLUMN) just skips."""
    with _conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("accounts")').fetchall()}
        for col in _POSTURE_COLS:
            if col not in cols:
                continue
            try:
                c.execute(f'ALTER TABLE accounts DROP COLUMN "{col}"')
                print(f"[webdb] migrate: dropped retired accounts.{col} column")
            except Exception as e:  # noqa: BLE001
                print(f"[webdb] migrate: could not drop accounts.{col} ({e}) — leaving it")


def _migrate_drop_todos_table():
    """Retire the derived `todos` table (September 2026).

    The nightly pipeline's step 8c wrote it — one "awaiting reply" row per unanswered
    inbound thread — but `server.getTodos`, the one list the Tasks page and every account
    page render, stopped reading it when `account_tasks` superseded it. So it accumulated
    1,481 rows that no view could show, and the only thing still counting them was the ⚠
    needs badge, which read AF USA as 697 against 2 real open tasks. Step 8c is deleted,
    the badge now counts getTodos, and this drops the table.

    Sits beside _migrate_drop_prospects_table because it is the same operation on the same
    kind of retired sidecar; a module for one DROP TABLE would be worse. One-shot,
    idempotent (a rebuilt DB simply never has the table); the deploy gate snapshots /data
    first, and nothing reads the rows, so there is nothing to preserve."""
    with _conn() as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='todos'").fetchone():
            n = c.execute("SELECT COUNT(*) FROM todos").fetchone()[0]
            c.execute("DROP TABLE todos")
            print(f"[webdb] migrate: dropped retired todos table ({n} unrendered row(s))")


def _migrate_drop_prospects_table():
    """Retire the prospects sidecar for good — its data was folded onto accounts.* by
the retired stored-posture model (its data was folded onto accounts long ago, and the
    posture columns are dropped by _migrate_drop_posture_columns). One-shot, idempotent;
    the deploy gate snapshots /data first."""
    with _conn() as c:
        if c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='prospects'").fetchone():
            c.execute("DROP TABLE prospects")
            print("[webdb] migrate: dropped retired prospects table")


def _migrate_donor_files_pk():
    """Rebuild donor_files with `file_id TEXT PRIMARY KEY`.

    Prod's table was created by pandas `to_sql`, so its DDL is quoted-identifier columns with NO
    primary key at all. Nothing at the database level stopped the same Drive file being inserted
    twice — which is uncomfortable for a table whose whole job is one row per immutable Drive
    file_id, and whose duplicate-detection feature depends on that being true.

    There are 0 duplicates today, so this is closing the door rather than cleaning up after it.
    INSERT OR REPLACE would collapse any that appeared, keeping the last.

    Same atomic pattern as _migrate_target_gifts_pk: an explicit BEGIN so a crash mid-copy cannot
    leave the RENAME+CREATE committed while the rows sit stranded in the _old table."""
    with _conn() as c:
        row = c.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='donor_files'").fetchone()
        if not row:
            return
        if "PRIMARY KEY" in (row[0] or "").upper():
            return                                    # already correct (fresh DBs get it from DDL)
        old = [dict(r) for r in c.execute("SELECT * FROM donor_files").fetchall()]
        c.execute("BEGIN")
        oldcols = [r[1] for r in c.execute("PRAGMA table_info(donor_files)").fetchall()]
        c.execute("ALTER TABLE donor_files RENAME TO _donor_files_old")
        c.execute(HUMAN_DDL["donor_files"])
        # HUMAN_DDL IS NOT THE WHOLE SCHEMA. Columns added later live in _COLUMN_MIGRATIONS and
        # are ALTERed in *after* this runs, so a table rebuilt from HUMAN_DDL alone is MISSING
        # them — and copying by the NEW table's column list silently drops their data. That is
        # exactly what happened on 2026-08-04: this migration destroyed 6,580 pass-1 and 6,580
        # pass-2 model verdicts (llm_type/llm_confidence/llm_reason/llm_seen/llm2_*), which had
        # to be restored from the pre-deploy backup. Carry over every column the old table had.
        newcols = {r[1] for r in c.execute("PRAGMA table_info(donor_files)").fetchall()}
        for col in oldcols:
            if col not in newcols:
                c.execute(f'ALTER TABLE donor_files ADD COLUMN "{col}" TEXT')
        cols = oldcols
        for r in old:
            c.execute("INSERT OR REPLACE INTO donor_files(%s) VALUES(%s)"
                      % (",".join(f'"{k}"' for k in cols), ",".join("?" * len(cols))),
                      [r.get(k, "") for k in cols])
        kept = c.execute("SELECT COUNT(*) FROM donor_files").fetchone()[0]
        c.execute("DROP TABLE _donor_files_old")
        print(f"[webdb] migrate: donor_files → file_id PRIMARY KEY "
              f"({len(old)} rows in, {kept} kept)")


def _migrate_target_gifts_pk():
    """Rebuild target_gifts from account_id-PK (one ask per account) to
    target_id-PK (one ask per account+entity). target_id = '<account_id>:<entity>'."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='target_gifts'").fetchone():
            return
        cols = [r[1] for r in c.execute("PRAGMA table_info(target_gifts)").fetchall()]
        if "target_id" in cols:
            return  # already migrated (fresh DBs create it with target_id from HUMAN_DDL)
        old = [dict(r) for r in c.execute("SELECT * FROM target_gifts").fetchall()]
        # Make the RENAME+CREATE+INSERT+DROP one atomic unit. In sqlite3's legacy
        # isolation mode DDL runs in autocommit unless a transaction is already open,
        # so without this explicit BEGIN a crash mid-INSERT would leave the RENAME +
        # CREATE committed (new table has target_id → the check above then reports
        # "already migrated") while rows stayed stranded in _target_gifts_old. The
        # explicit transaction rolls the whole rebuild back on any failure; _conn()'s
        # `with c:` commits it on clean exit.
        c.execute("BEGIN")
        c.execute("ALTER TABLE target_gifts RENAME TO _target_gifts_old")
        c.execute(HUMAN_DDL["target_gifts"])
        newcols = ["target_id", "account_id", "contact_id", "amount", "currency", "entity",
                   "expected_date", "basis_date", "basis_amount", "status", "owner",
                   "manual", "updated_by", "updated_at"]
        for r in old:
            r["target_id"] = (r.get("account_id") or "") + ":" + (r.get("entity") or "")
            c.execute("INSERT OR REPLACE INTO target_gifts(%s) VALUES(%s)"
                      % (",".join(newcols), ",".join("?" * len(newcols))),
                      [r.get(k) for k in newcols])
        c.execute("DROP TABLE _target_gifts_old")
        print(f"[webdb] migrate: target_gifts → per-entity PK ({len(old)} rows)")


# Columns that may be missing on an already-created table (CREATE TABLE IF NOT
# EXISTS won't add them). Added in place via ALTER — non-destructive, existing
# rows keep their data. e.g. an old changelog lacking field/old/new caused
# "no column named field"; accounts predating discord_channel lacked it.
_COLUMN_MIGRATIONS = {
    # source = where the edit came from: 'web' (the website, the default) or 'agent' (the Avanti
    # connector, via agent_rpc.py). Blank on rows written before it existed and by one-shot migrations.
    "changelog": ["table_name", "row_id", "action", "field", "old", "new", "source"],
    # dli = the donor line item a projection row is booked against (budget_api derives the
    # grant allocations from it). Older rows are blank until the next pull rewrites the FY.
    # cost_centre_id = the budget app's own id for the centre, carried by BOTH live feeds
    # (projection.csv's trailing "Cost Centre ID", cost-centres.csv's leading
    # cost_centre_id). Stored so the CRM can stop joining cost centres by NAME — the
    # current matcher is a >=6-char substring test, and there are now 100 live centres
    # against the 87 that used to name-match. Nothing reads it yet; landing the column
    # first keeps the join swap a separate, revertable change.
    # m_apr..m_mar = the 12 monthly figures behind amount_inr (the annual total). On an
    # EXISTING prod table CREATE TABLE IF NOT EXISTS does not add them, so they are listed
    # here too; they stay 0 until the next wholesale pull rewrites the FY, which the nightly
    # does. Existing consumers read amount_inr and are unaffected.
    "budget_projection": ["dli", "cost_centre_id"] + MONTH_COLS,
    "cost_centre_budgets": ["cost_centre_id"],
    "user_activity": ["gcal_decided", "gcal_decided_at"],   # calendar connect-or-decline
    "private_contacts": ["resource_name"],   # Google's contact id, set by google_contacts sync
    # google_contacts push (Phase 2): the user's "Avanti CRM" group, the live flag (TEXT "1"/""),
    # and the last push's mode, counts and (owner-only) report.
    "google_sync_state": ["group_resource", "live", "last_push_at", "push_mode", "push_counts", "push_report"],
    # field-post tagging v2: JSON lists for multiple centres + direct donor tags
    # (legacy single `cost_centre` kept as fallback when `cost_centres` empty).
    "comms_tags": ["cost_centres", "account_ids"],
    # Enrich v2: donor_kb.detail = the master Detail markdown (Layer 1 RAG corpus);
    # facts = the voiced Summary (Layer 2).
    "donor_kb": ["detail"],

    # dismissed="1" hides a wrongly-pulled/irrelevant meeting; ingestCalendar's update
    # doesn't touch this column, so a dismissal survives the nightly calendar re-pull.
    "grant_meetings": ["dismissed"],
    # sub_type = finer doc class within Type (80G / 10BE / UC / FCRA / NDA …).
    # confidence/class_note = how the Type was decided. The classifier always computed
    # these (reorg.classify_section returns them, including notes like "unclassified
    # default — review") but the seed threw them away, so in the CRM a wild guess looked
    # exactly like a certain match — a school-visit video showed as "Receipt / 80G / 10BE"
    # with nothing saying it was a fallback. Persisting them makes the review queue rankable.
    "donor_files": [
                    # A document can COVER more than one year — a 3-year MoU, a multi-year
                    # proposal. `fy` stays the FIRST year and `fy_to` the last, rather than `fy`
                    # becoming a set: everything downstream reads one year off `fy`
                    # (donor_file_grant_fix._period_year, the dedupe blank-fill, doc_sweep's link
                    # ranking) and a span keeps all of that working. Blank fy_to = a single year.
                    "fy_to",
                    "sub_type", "confidence", "class_note",
                    # The model's own read of the file, kept SEPARATE from type_section so a
                    # bad run can never damage the classification. llm_seen is a hash of the
                    # description the verdict was formed from, which makes the pass resumable
                    # and re-reads it only when the description itself changes.
                    "llm_type", "llm_confidence", "llm_reason", "llm_seen",
                    # An INDEPENDENT second read. Promotion requires both passes to agree at
                    # high confidence: adjudication put a single high-confidence read at 84%,
                    # and after being wrong at scale twice a second cheap opinion is worth more
                    # than the tokens it costs.
                    "llm2_type", "llm2_confidence", "llm2_seen",
                    # Which revision of a document this file is (donor_file_versions). Kept off
                    # review_status for the same reason as llm_type: two independent reads must
                    # agree before anything a human sees is written. ver_final holds the file_id
                    # of the revision that supersedes this one; ver_seen is a hash of the whole
                    # cluster, so adding a file to the family forces a re-read.
                    "ver_family", "ver_final", "ver_confidence", "ver_reason", "ver_seen",
                    "ver2_family", "ver2_final", "ver2_confidence", "ver2_seen"],
    # series_id groups the N rows a recurring reporting obligation fans out into
    # (addReportingSeries), so the whole cadence can be edited/deleted as a unit. Blank
    # for a one-off row. Non-destructive ALTER for tables predating the column.
    # needs_program / needs_finance: which teams the report needs input from (reporting_inputs).
    # proof_link / submitted_on / proof_note: proof of submission recorded when an item is
    # marked done (compliance.proof_fields); cleared on reopen, kept in the change log.
    "reporting_timelines": ["series_id", "needs_program", "needs_finance",
                            "proof_link", "submitted_on", "proof_note",
                            "notes"],   # free-text remarks, typed in the Tasks grid (task_grid.py)
    # Tasks linked to a grant flag, and the note a task closed with (flag_tasks.py, grant page
    # redesign PR 5, Dec 2026). flag_code + flag_item = the flag "+ Task" made it from (one open
    # task per grant, flag and item); close_note / closed_by / closed_at = why, who and when it
    # closed. On an OPEN task close_note may hold "Flag cleared: check …" (the flag cleared with
    # no edit behind it, decision 7). All TEXT, blank on every task made before.
    "tasks": ["flag_code", "flag_item", "close_note", "closed_by", "closed_at"],
    # NOTE: one entry per table — a second "comms_engagements" key later in this dict would
    # silently replace this list and its columns would never be added.
    "comms_engagements": ["source_text", "source_link", "source_ts",  # triggering message
                          # Comms deliverables (Aug 2026): an engagement can now be something
                          # we OWE a donor on a specific grant by a specific date, not just a
                          # moment the AI spotted. grant_id ties it to the grant that promised
                          # it, quarter is the FY planning bucket, and due_date is when the
                          # post ships — separate from event_date, since an October visit can
                          # owe a November post. plan_key is the importer's idempotency key
                          # (grant + quarter + hash of the sheet text): a re-pull recognises
                          # its own row instead of duplicating it, and never touches a row a
                          # human created.
                          "grant_id", "quarter", "due_date", "plan_key"],
    "donor_notes": ["pinned"],   # one note per account may be the pinned dossier steer
    "contact_notes": ["pinned"],
    "accounts": ["discord_channel", "summary", "next_steps", "archived", "legal_name", "institution_id", "location", "geoname_id", "location_note", "loc_review", "priority", "summary_override", "engagement", "engagement_tier", "dossier", "engagement_detail", "champion_override", "folder_link", "report", "report_at",
                 # In HUMAN_DDL but were missing here, so an accounts table predating
                 # them never gained the column (repo rule: new columns go here, not
                 # just the DDL). domain = the org's email/web domain; board_poc = the
                 # board sponsor (also filled by _migrate_board_poc's as_vg→board_poc
                 # rename/fold, which runs after _migrate_columns).
                 "domain", "board_poc",
                 # KB gate (June 2026): "kb_ready" only once every non-archived grant
                 # under the account passes the grant-completeness checklist. Empty/NULL
                 # = kb_incomplete = KB refresh/distill hard-blocks. See _grant_completeness.
                 "kb_status",
                 # Public donor-portal token (random, revocable) — a shareable /donor/<token>
                 # page. NEVER expose account_id publicly; regenerate to revoke old links.
                 "public_token",
                 # Donor comms plan, account side (comms_plan.py, from the FY26-27 Donor
                 # Comms Requirements sheet). comms_core_donor = "1"/"" (TEXT flag, never 0):
                 # the handful of donors comms treats as core. comms_engagement = H/M/L/NA/TBD,
                 # how much comms work the relationship carries. sm_handles = the donor's
                 # official LinkedIn/Instagram URLs to tag, newline-separated. comms_poc =
                 # the contact_id of the donor-side person comms routes through (their
                 # LinkedIn lives on the contact, not here).
                 "comms_core_donor", "comms_engagement", "sm_handles", "comms_poc",
                 # Giving vehicle (giving_vehicle.py): '' / 'Family foundation' / 'DAF', and the
                 # contact_id(s) of the person behind it — who counts as an individual donor.
                 "giving_vehicle", "vehicle_people",
                 # Who AF USA receipts for this account are copied to (receipt_recipient.py):
                 # comma-separated addresses; blank = the standard list (receipts.CC_EMAIL),
                 # "none" = no copies at all.
                 "receipt_cc",
                 "reach_notes",    # account_people.py: free-text "who to message and how" for this account
                 "introduced_by", "priority_reason", "funder_interests"],   # cultivation.py: the Cultivation tab's account fields
    "contacts": ["education", "work_history", "photo", "profile_pdf", "profile_summary", "talking_point",   # contact_profile.py
                 "partner", "partner_id", "location", "comm_status", "last_contact_on", "next_steps", "archived", "introduced_by", "owner", "institution_id", "engagement", "engagement_tier", "engagement_detail", "champion", "champion_override",
                 # travels_to: places the contact is often in (free text) — "who's in Delhi often". avanti_alum /
                 # collaborator: TEXT flags, "1" or blank. A collaborator works with us and is not a prospect.
                 "travels_to", "avanti_alum", "collaborator", "goes_by",   # goes_by: name to greet them by, blank = first name
                 # board_poc: the board member / advisor sponsoring this contact, set
                 # independently of the FR owner and of the contact's account (analysis
                 # falls back to the account's board_poc when a contact has none).
                 "board_poc",
                 # Mailchimp mailing state (the internal PLAN-mailing-lists doc, not in this repo). mail_status =
                 # subscribed|unsubscribed|cleaned|'' (suppressed contacts never join an
                 # active list, never emailed). mc_member_id = md5(lowercased email), the
                 # Mailchimp member handle used by the two-way sync.
                 "mail_status", "mc_member_id",
                 # Structured location (GeoNames): geoname_id is the stable key everything
                 # human-readable (city/region/country/lat/lon) resolves from at read time via
                 # gazetteer.py; location_note holds optional nuance and any legacy free text
                 # that didn't resolve; loc_review="1" flags a row for the resolve worklist.
                 # The old free-text `location` column stays through the transition (dual-read).
                 "geoname_id", "location_note", "loc_review",
                 # This contact's part in their account's AF USA receipts (receipt_recipient.py):
                 # "to" = addressed to them, "cc" = copied, blank = not chosen.
                 "receipt_role",
                 "ea_to_contact_id"],   # ea_links.py: the contact_id of the person this contact is the EA of
    "events": ["entity", "created_by", "created_at", "month", "host",
               "geoname_id", "location_note", "loc_review"],
    "event_attendance": ["name"],
    "donations": ["parent_donation_id", "entity", "bank_deposit_id", "legal_entity",
                  "period_end", "source", "tag_suggestion",
                  # Tag provenance (added 2026-05): records who tagged a
                  # row, when, why, and via which source (manual_ui,
                  # legacy_sheet, auto_match_*, etc.). Surfaces in the
                  # Edit-history popover and tag_reason audit trail.
                  "tag_reason", "tag_source", "tagged_by", "tagged_at",
                  # Fee breakdown from Stripe balance_transaction.fee_details:
                  # processing fee vs platform/Donorbox application fee. NOTE affinity
                  # drift: HUMAN_DDL declares these REAL, but _migrate_columns ADDs them
                  # as TEXT on older DBs. No live impact (all readers coerce via _num /
                  # JS Number()), so not worth a rebuild migration — flagged, not fixed.
                  "fee_stripe", "fee_platform",
                  # Drive URL of the donor receipt AF issued (bank/check gifts).
                  # Platform gifts (Stripe/Benevity/Fidelity/DAFs) carry the
                  # sentinel "platform-issued" — the platform sends the receipt, so
                  # a blank is a real gap (a receipt AF still owes), not a non-issue.
                  "receipt_link",
                  # Auto receipt generation (2026-07): the assigned receipt/ack number
                  # (stable across regeneration) + when the receipt email was sent +
                  # an FR-editable payment-method/reference line for the receipt (bank
                  # memos are messy; override wins over the derived Check/Wire/ACH line).
                  "receipt_no", "receipt_sent_at", "receipt_method",
                  # Drive link to the scanned check (from the Virtual Office archive,
                  # matched by virtual_office.py) — shown on the Bank Recon row.
                  "check_scan_link",
                  # The grant this gift pays (donation_grants.py): a tranche of a grant, e.g. an
                  # AF USA → AF India transfer against an AFU-* grant. Blank = a gift in its own
                  # right. A linked gift counts toward its grant, not as the account's giving.
                  "grant_id",
                  # Name to address the receipt to — for checks this is the name ON the
                  # cheque (drawer / DAF recommender, set by virtual_office); otherwise
                  # the receipt falls back to the transaction donor_name.
                  "receipt_donor",
                  # Explicit, editable receipt type — OVERRIDES receipts.variant_for's
                  # derivation. tax | daf | ack | none (blank = derive). Lets the FR fix a
                  # mis-classified gift (e.g. a DAF the keyword list didn't catch).
                  "receipt_type",
                  # Workplace-Match soft credit (2026-07): the EMPLOYER's account id
                  # (the legal payer / DAF), resolved from legal_entity/company text at
                  # tag/ingest. account_id stays the EMPLOYEE (donor-primary); this only
                  # links the match to the employer's account for a display-only
                  # soft-credit view — never summed into giving totals (no double-count).
                  "employer_account_id",
                  # Dual receipts for a Workplace-Match (2026-07, phase 2C): the PRIMARY
                  # receipt_no/receipt_link/receipt_sent_at above go to the EMPLOYER/DAF
                  # (the legal payer); these ack_* columns hold the second document — a
                  # non-deductible acknowledgement to the EMPLOYEE whose gift triggered
                  # the match. Only Workplace-Match rows use the ack_* set.
                  "ack_receipt_no", "ack_receipt_link", "ack_receipt_sent_at",
                  # Did the receipt really go out? Set by receipt_queue.check_sent (nightly +
                  # the Receipts view's Check email): "found <date> in <mailbox>" or
                  # "missing (checked <date>)". Blank = not checked yet.
                  "receipt_verified",
                  # Taken off the Receipts queue's Ready list without sending (receipt_queue.
                  # skipReceipt): "<date> by <user> — <reason>". Blank = not skipped.
                  "receipt_skipped",
                  # Retired 10 Nov 2026, the day it shipped: who a receipt goes to is now set
                  # on the account's contacts (contacts.receipt_role). Kept so the column
                  # exists everywhere; nothing reads it.
                  "receipt_to",
                  # Who this untagged credit is probably from (donor_hints.py, Dec 2026): JSON
                  # {account_id, account_name, name, source, how, label, link, others, at}
                  # from the weekly donation report or a cheque scan. A
                  # suggestion only — Bank Recon shows it, a person tags. Blank = no clue.
                  "tag_hint",
                  # A receipt that stopped standing (receipt_void.py, Dec 2026): "<date> — <why>"
                  # once the row was refunded / re-tagged Reimbursement. The number stays on the
                  # row so the sequence is accounted for. Blank = the receipt stands.
                  "receipt_void"],
    # fyNN_carry: unspent money the grant brings INTO year NN. The second half of "Funds
    # available" — Budgeted (fyNN_amount) + Carry forward (fyNN_carry) — stored apart so the
    # split survives, summed at read time so there is one number to plan against.
    #
    # KEYED BY YEAR, and that is the point. Its ancestors were one undated column
    # (`opening_balance`, then `carry_forward`) meaning "carried into the current year",
    # which is a definition that rots: on 1 April 2027 the same value would have been added
    # to fy28_amount, silently, with nothing to notice. A carry now cannot be attributed to
    # a year other than its own, and the FY picker reads a past year's carry instead of
    # having to zero it.
    #
    # Only FY26 onward: the two current-year fields (AF USA books on the calendar year =
    # fy26, AF India on the fiscal = fy27) and the future. No back-years, because no carry
    # was ever recorded for them and an empty column per historical year is clutter.
    #
    # The rule that governs which grant holds one: the grant STILL SPENDING the money, never
    # the new agreement that replaced it. Putting it on the successor while the prior grant
    # still books the spend is what double-counted in September 2026.
    # fy27_carry is listed here as well as being the rename's destination: on prod the rename
    # has already created it (with its figures) and this is a no-op, but a FRESH database has
    # nothing to rename, and leaving it out gave every new DB a grants table with no FY27
    # carry column at all. Order makes both safe — _migrate_year_carry runs first.
    "grants": ["fy26_carry", "fy27_carry", "fy28_carry", "fy29_carry", "fy30_carry",
               "fy31_carry", "fy32_carry",
               "fy21_amount", "fy22_amount", "fy23_amount", "fy24_amount", "fy25_amount",
                "fy28_amount", "fy29_amount", "fy30_amount", "fy31_amount", "fy32_amount", "reports_link", "archived", "grant_type", "app_deadline", "decision_date", "period", "folder_link", "mou_summary",
                "ops_poc", "comms_cadence",
                # Term as structured dates (June 2026): replaces the free-text `period`.
                # Backfilled from the FY span by _migrate_grant_term_dates; the gate's
                # term check reads these. `period` is retired (kept only as legacy data).
                "start_date", "end_date",
                # KB gate (June 2026): "ready" once the grant passes _grant_completeness
                # (amount reconciled to budget_lines, docs present, reporting logged).
                # Empty/NULL = incomplete = blocks the account's KB.
                "review_status",
                # Stage model (June 2026): rejection is a grant outcome, not an account
                # state — free-text reason on a Rejected grant. (Period dates already
                # exist as start_date/end_date above and drive the org-Lapsed signal.)
                "rejection_reason",
                # Reporting cadence + per-cadence due dates, synced from the FY26-27
                # cash-flow sheet (sync_grants_from_sheet). Sheet is source of truth.
                "reporting_frequency", "monthly_report_date", "quarterly_report_date",
                "half_yearly_report_date", "annual_report_date",
                # The sheet's "Grant Code" when it differs from grant_id (web-created
                # grants get a GR-xxxx id, not the code). Lets the sync match by code.
                "grant_code",
                # Grant flexibility, synced from the FY26-27 sheet: whether unspent funds
                # can carry forward / be redeployed, and the free-text description when so.
                "grant_flexibility", "flexibility_description",
                # Does the DONOR hold us to the line items (Yes / No / blank = not set yet)?
                # Set by the FR owner from the MoU; sent to the Budget app in /api/budget/grants
                # so finance knows which grants can move spend between lines (Oct 2026).
                "line_item_adherence",
                # Must the grant be spent in full in its period ("Full utilisation"), or may
                # unspent money roll forward ("Carry forward allowed")? Blank = not set yet.
                # Same vocabulary as the Budget app's grant policy; sent in the feed (Oct 2026).
                "utilisation",
                # Can this grant's money go to reserves / surplus (Yes / No / blank = not set)?
                # Narrower than flexibility: flexible money can still be committed to the
                # programme. The fundraising projection reads it (budget-projections, Oct 2026).
                "surplus_use",
                # MoU status (Attached / Draft / WIP / No MoU) and the utilised amount + its
                # as-of date — grant_mou_utilised.py explains both (Dec 2026).
                "mou_status", "utilised_amount", "utilised_as_of",
                # Donor comms plan, grant side (comms_plan.py). The quarterly deliverables
                # we owe this donor (committed + anticipated posts/events, one free-text
                # block per quarter of the CURRENT FY) plus comms_ask = what the donor
                # asked for in their own words, including hard restrictions ("no social
                # media mentions per the MoU"). Deliverables are the PLAN; execution stays
                # in comms_engagements.
                "comms_q1", "comms_q2", "comms_q3", "comms_q4", "comms_ask",
                # FC / NFC per grant (grant_fcra.py); was account-only. Filled once from the account.
                "fc_nfc",
                # Renewals (grant_renewals.py): the grant this one renews, and "1" when an
                # ending grant will not be renewed (clears its Renewal not started warning).
                "renews_grant_id", "no_renewal"],
    # 'manual' = "1" when a human edited the amount/date via saveTargetGift, so the
    # nightly recompute leaves the row alone. (updated_by can't carry this — the
    # recompute itself stamps the caller.)
    "target_gifts": ["manual"],
    # People model (June 2026): department gates the FR-POC vs Ops-POC pickers;
    # role drives edit access (admin/editor/viewer); active hides ex-staff.
    # board_role (Board Member/Advisor/Executive/Other) is independent of department
    # (AS/VG are Fundraising AND board members) and gates the board_poc picker.
    # team_id is the stable identity; `initials` stays as the display handle (see
    # the internal PLAN-team-identity doc, not in this repo). `archived`: a departing member is archived, never
    # deleted, so their records stay attributed and the changelog stays readable.
    # agent_write: "1" = may edit the CRM through the Avanti connector (agent_rpc.py). Set by an admin
    # on the Team page; never backfilled, so it starts off for everyone.
    "team": ["department", "role", "active", "board_role", "team_id", "archived", "agent_write"],
}

# Grant status vocabulary moved to a 3-stage funnel: Prospect → Proposal Stage
# (uncommitted) → Approved (committed). Remap any pre-existing canonical rows.
_GRANT_STATUS_REMAP = {"Committed": "Approved", "Exploration": "Proposal Stage",
                       "Proposal Submitted": "Proposal Stage"}


def _migrate_grant_status():
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return
        for old, new in _GRANT_STATUS_REMAP.items():
            c.execute('UPDATE grants SET status=? WHERE status=?', (new, old))


def _migrate_grant_codes():
    with _conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("grants")')}
    if "grant_code" not in cols:
        return
    with _conn() as c:
        # Seed every remaining grant's code = its id, so grant_code is never blank (the
        # budget sync + API key on it). Idempotent: fills only empties, so an admin's
        # later human-readable edit (EXF-ALM, …) is preserved. grant_id stays
        # the immutable PK/URL; grant_code is the editable, human-facing key.
        c.execute("UPDATE grants SET grant_code=grant_id WHERE IFNULL(grant_code,'')=''")


def _migrate_park_dup_grant_codes():
    """One code, one live owner. Any ARCHIVED grant squatting a code a LIVE grant holds is
    parked (`EXF-COE` -> `EXF-COE-OLD`). Idempotent — the rule lives in grant_guards, which
    also runs it on every write, so this only cleans up dups created before that guard.

    Needed because the old in-line guard "freed" a squatter by resetting its code to its own
    grant_id, a no-op when the squatter's id *was* the code: two codes each had
    two owners for weeks, and `_grant_cc_owners` keys on the code with last-one-wins.
    """
    import grant_guards as _gg
    with _conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("grants")')}
    if "grant_code" not in cols:
        return
    grants = rows("grants")
    live_codes = {_gg.key(g.get("grant_code")) for g in grants if not _gg.is_archived(g)}
    plan = []
    for code in sorted(live_codes):
        keep = _gg.live_owner(grants, code)
        plan += _gg.park_plan(grants, code, (keep or {}).get("grant_id", ""))
    for gid, parked in plan:
        update_fields("grants", "grant_id", gid, {"grant_code": parked})
        log("grants", str(gid), "code-parked", f"grant_code parked\u2192{parked} (archived dup)", "system")
    if plan:
        print(f"[webdb] migrate: parked {len(plan)} duplicate grant code(s): "
              + ", ".join(f"{g}\u2192{c}" for g, c in plan))


def _migrate_wm_employer_account():
    """Backfill donations.employer_account_id for Workplace-Match rows from their
    employer text (legal_entity/company) → the employer's LIVE account. Fill-only
    (never overwrites a set value) so it's idempotent; a row whose employer isn't a
    CRM account yet stays blank until that account exists. account_id stays the
    EMPLOYEE (donor-primary) — this only adds the soft-credit link to the employer."""
    with _conn() as c:
        cols = {r[1] for r in c.execute('PRAGMA table_info("donations")')}
        if "employer_account_id" not in cols:
            return
        # live accounts by lowercased name → id (a stray archived/"0" flag = not archived)
        name2id = {}
        for aid, nm, arch in c.execute(
                "SELECT account_id, account_name, IFNULL(archived,'') FROM accounts"):
            if nm and str(arch).strip().lower() in ("", "0", "false", "no", "n"):
                name2id.setdefault(nm.strip().lower(), aid)
        n = 0
        for did, legal, company in c.execute(
                "SELECT donation_id, IFNULL(legal_entity,''), IFNULL(company,'') FROM donations "
                "WHERE tag_type='Workplace-Match' AND IFNULL(employer_account_id,'')=''").fetchall():
            aid = name2id.get((legal or company or "").strip().lower())
            if aid:
                c.execute("UPDATE donations SET employer_account_id=? WHERE donation_id=?", (aid, did))
                n += 1
        if n:
            print(f"[webdb] wm-employer-backfill: linked {n} Workplace-Match rows to employer accounts")


def _migrate_normalize_other_emails():
    """Normalize `contacts.other_emails` to a clean comma-separated list. The field is
    documented as comma-separated, but legacy rows hold newline- or semicolon-jammed
    blobs (the same malformation the primary_email cleanup fixed — that pass only
    looked at primary_email, so this class survived in the secondary field). Also drops
    any address that merely repeats the row's own primary_email, and de-dupes.
    Rule-driven, not a row list, so a future jammed value self-heals on the next boot.
    Only rewrites a row when the normalized value actually differs."""
    logged = []
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='contacts'").fetchone():
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("contacts")')}
        if "other_emails" not in cols:
            return
        rows = c.execute(
            "SELECT contact_id, IFNULL(primary_email,''), IFNULL(other_emails,'') FROM contacts "
            "WHERE IFNULL(other_emails,'')<>''").fetchall()
        for cid, primary, others in rows:
            prim = primary.strip().lower()
            seen, keep = set(), []
            for part in re.split(r"[,;\s]+", others):
                addr = part.strip()
                low = addr.lower()
                if "@" not in addr or low == prim or low in seen:
                    continue      # not an address (a note's words), a repeat of primary, or listed
                seen.add(low)
                keep.append(addr)
            new = ", ".join(keep)
            if new != others:
                c.execute("UPDATE contacts SET other_emails=? WHERE contact_id=?", (new, cid))
                logged.append((cid, [{"field": "other_emails", "old": others, "new": new}]))
    for cid, changes in logged:
        log_change("contacts", cid, "edit", "migration:normalize-other-emails", changes)
    if logged:
        print(f"[webdb] normalize-other-emails: normalized {len(logged)} contacts")


def _migrate_grant_term_dates():
    """Backfill start_date/end_date from the FY span (India fiscal: Apr 1 of the
    first FY's start year → Mar 31 of the last FY's end year, e.g. FY26-FY27 →
    2025-04-01 to 2027-03-31). One-time; skips grants that already have a
    start_date. The team refines exact dates later. Lets the new dates-based gate
    term check stay satisfied for grants that previously passed on `period`."""
    with _conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'").fetchone():
            return
        cols = {r[1] for r in c.execute('PRAGMA table_info("grants")').fetchall()}
        if "start_date" not in cols or "end_date" not in cols:
            return
        fy_cols = [f"fy{y}_amount" for y in range(21, 33) if f"fy{y}_amount" in cols]
        rows = c.execute("SELECT grant_id, start_date, " + ",".join(fy_cols) + " FROM grants").fetchall()
        for r in rows:
            gid, start = r[0], r[1]
            if (start or "").strip():
                continue
            ys = []
            for i, k in enumerate(fy_cols):
                try:
                    if float(r[2 + i] or 0) > 0:
                        ys.append(int(k[2:4]))
                except (TypeError, ValueError):
                    pass
            if not ys:
                continue
            a, b = min(ys), max(ys)
            c.execute("UPDATE grants SET start_date=?, end_date=? WHERE grant_id=?",
                      (f"{2000 + a - 1:04d}-04-01", f"{2000 + b:04d}-03-31", gid))


def _migrate_columns():
    with _conn() as c:
        for tbl, cols in _COLUMN_MIGRATIONS.items():
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)).fetchone():
                continue
            have = {r[1] for r in c.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            for col in cols:
                if col not in have:
                    c.execute(f'ALTER TABLE "{tbl}" ADD COLUMN "{col}" TEXT')
                    print(f"[webdb] migrate: added {tbl}.{col}")


# --- Whole-table read cache ---------------------------------------------------------------
# Profiled on prod (21 Nov 2026): getDashboard spent 912 of 1,057 ms in rows() — 15 full-table
# reads, contacts three times in a row — and getTodos read accounts nine times. Each read is a
# fresh connection, a SELECT *, and a Row→dict per row. Copying cached dicts is ~25x cheaper.
#
# Correctness rests on SQLite's own change counter, not on our write paths remembering to
# invalidate: `PRAGMA data_version` on a long-lived connection changes whenever ANY other
# connection commits — this process's _conn() writes, a cron process, Litestream restore
# tooling, a raw sqlite3 shell. The file's (inode, device, mtime, size) is in the key too, so a
# database copied over this path or swapped for a new file is never served from the old one.
# Callers get fresh dict copies (several mutate their rows), never the cached objects.
import threading as _threading

_ROWS_CACHE: dict = {}                # (db path, table) -> (stamp, [row dicts])
_ROWS_CACHE_MAX_ROWS = 20_000         # bigger tables (changelog, activity) are read uncached
_ver_lock = _threading.Lock()
# ONE connection for every thread: data_version is a per-connection counter, so two threads'
# connections give values that cannot be compared (a stamp taken on one would match a stale
# entry stored from the other). Held under a lock; the PRAGMA is microseconds.
_ver_held = None                      # (path, (inode, device), connection)


def _db_stamp():
    """A value that changes whenever the database at DB_PATH may have changed, or None
    when it cannot be known (no file yet) — None disables caching for that call."""
    global _ver_held
    path = DB_PATH
    try:
        st = os.stat(path)
    except OSError:
        return None
    sig = (st.st_ino, st.st_dev)
    with _ver_lock:
        held = _ver_held
        if held is None or held[0] != path or held[1] != sig:
            if held is not None:
                try:
                    held[2].close()
                except Exception:  # noqa: BLE001 — closing a stale handle; nothing to recover
                    pass
                _ver_held = None
            try:
                held = (path, sig, sqlite3.connect(path, timeout=30, check_same_thread=False))
            except sqlite3.Error:
                return None
            _ver_held = held
        try:
            dv = held[2].execute("PRAGMA data_version").fetchone()[0]
        except sqlite3.Error:
            _ver_held = None
            return None
    return (path, sig, st.st_mtime_ns, st.st_size, dv)


def rows_cache_clear() -> None:
    """Drop every cached table (tests; or after an out-of-band file swap)."""
    _ROWS_CACHE.clear()


def _has_table_uncached(name: str) -> bool:
    with _conn() as c:
        return c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def has_table(name: str) -> bool:
    stamp = _db_stamp()
    if stamp is not None:
        hit = _ROWS_CACHE.get((DB_PATH, "\0has", name))
        if hit and hit[0] == stamp:
            return hit[1]
    out = _has_table_uncached(name)
    if stamp is not None:
        _ROWS_CACHE[(DB_PATH, "\0has", name)] = (stamp, out)
    return out


def rows(table: str, where: str | None = None, params: tuple = ()) -> list[dict]:
    if where:
        if not has_table(table):
            return []
        with _conn() as c:
            return [dict(r) for r in c.execute(f'SELECT * FROM "{table}" WHERE {where}', params).fetchall()]
    stamp = _db_stamp()
    key = (DB_PATH, table)
    if stamp is not None:
        hit = _ROWS_CACHE.get(key)
        if hit and hit[0] == stamp:
            return [dict(r) for r in hit[1]]
    if not has_table(table):
        return []
    with _conn() as c:
        out = [dict(r) for r in c.execute(f'SELECT * FROM "{table}"').fetchall()]
    if stamp is not None and len(out) <= _ROWS_CACHE_MAX_ROWS:
        # Store the stamp taken BEFORE the read: a commit that lands during the read bumps
        # data_version, so the next call misses rather than trusting a half-old snapshot.
        _ROWS_CACHE[key] = (stamp, out)
        return [dict(r) for r in out]
    return out


def one(table: str, idcol: str, idval) -> dict | None:
    r = rows(table, f'"{idcol}"=?', (idval,))
    return r[0] if r else None


def insert(table: str, d: dict) -> None:
    if table == "accounts":   # backstop: a comma in a name orphans the account's contacts
        account_names.check(d.get("account_name"))
    if table == "contacts" and d.get("full_name"):   # backstop: mail sends 'Name' quoted
        d = {**d, "full_name": contact_hygiene.unquote_name(d["full_name"])}
    cols = list(d)
    cn = ",".join(f'"{c}"' for c in cols)
    ph = ",".join(["?"] * len(cols))
    with _conn() as c:
        c.execute(f'INSERT INTO "{table}" ({cn}) VALUES ({ph})', [d[k] for k in cols])


def update_fields(table: str, idcol: str, idval, fields: dict) -> int:
    """UPDATE one row; returns the number of rows matched (0 = the id wasn't there).
    Callers that care whether the write landed (e.g. the account_tasks two-way sync,
    which silently no-ops when a task_id is absent) use the count to surface a miss."""
    if not fields:
        return 0
    if table == "accounts" and "account_name" in fields:   # same backstop as insert()
        account_names.check(fields["account_name"])
    sets = ",".join(f'"{k}"=?' for k in fields)
    with _conn() as c:
        return c.execute(f'UPDATE "{table}" SET {sets} WHERE "{idcol}"=?',
                         list(fields.values()) + [idval]).rowcount


def config_get(key: str, default: str | None = None) -> str | None:
    """Read a value from the app_config key→value store (None/default if absent)."""
    r = one("app_config", "key", key)
    return r["value"] if r else default


def config_set(key: str, value: str, user: str = "system") -> None:
    """Upsert a value into the app_config key→value store."""
    ensure_schema()
    now = now_iso()
    if one("app_config", "key", key):
        update_fields("app_config", "key", key,
                      {"value": value, "updated_by": user, "updated_at": now})
    else:
        insert("app_config", {"key": key, "value": value,
                              "updated_by": user, "updated_at": now})


def ensure_columns(table: str, cols: list) -> None:
    """Best-effort: add missing TEXT columns (default '') to a table. Used for the
    derived account_tasks table the web writes back to (owner_override) before a
    reconcile/refresh re-imports the parquet that carries the column."""
    if not has_table(table):
        return
    with _conn() as c:
        have = {row[1] for row in c.execute(f'PRAGMA table_info("{table}")')}
        for col in cols:
            if col not in have:
                c.execute(f'ALTER TABLE "{table}" ADD COLUMN "{col}" TEXT DEFAULT \'\'')


def delete(table: str, idcol: str, idval) -> int:
    with _conn() as c:
        return c.execute(f'DELETE FROM "{table}" WHERE "{idcol}"=?', (idval,)).rowcount


def replace_cost_centre_budgets(fy: str, rows: list, source: str = "csv") -> int:
    """Refresh the cost_centre_budgets table for one FY — the seam a future
    Budget-Dashboard API pull calls (pass it parsed rows instead of CSV ones).
    Each row: cost_centre, business_unit, department, budget_owner,
    annual_budget, (opt) dash_allocated, dash_remaining. Replaces the FY wholesale."""
    ensure_schema()
    now = now_iso()
    with _conn() as c:
        c.execute("DELETE FROM cost_centre_budgets WHERE fy=?", (fy,))
        for r in rows:
            c.execute(
                "INSERT OR REPLACE INTO cost_centre_budgets(fy,cost_centre,business_unit,"
                "department,budget_owner,cost_centre_id,annual_budget,dash_allocated,"
                "dash_remaining,source,updated_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (fy, r.get("cost_centre", ""), r.get("business_unit", ""), r.get("department", ""),
                 r.get("budget_owner", ""), r.get("cost_centre_id", ""),
                 int(r.get("annual_budget") or 0),
                 int(r.get("dash_allocated") or r.get("allocated") or 0),
                 int(r.get("dash_remaining") or r.get("remaining") or 0), source, now))
    return len(rows)


def upsert_expense_head_map(source_value: str, expense_head: str, expense_type: str = "",
                            confidence: str = "", source: str = "fuzzy") -> None:
    """Insert/replace one raw-line → canonical-head mapping (a human override). Callers
    guard the 'don't overwrite a manual row with a fuzzy one' rule (see server)."""
    ensure_schema()
    with _conn() as c:
        c.execute("INSERT OR REPLACE INTO expense_head_map"
                  "(source_value,expense_head,expense_type,confidence,source,updated_at)"
                  " VALUES(?,?,?,?,?,?)",
                  (source_value, expense_head, expense_type, confidence, source, now_iso()))


def seed_expense_head_map(rows: list) -> int:
    """Bulk-seed fuzzy mappings in ONE transaction. `rows` = (source_value, head, type,
    confidence) tuples. INSERT OR IGNORE keyed on source_value, so it only fills lines that
    have no mapping yet — existing rows (including manual overrides) are left untouched.
    One transaction (one fsync) instead of N: the per-row path made the first Budgets load
    do ~170 separate writes, which timed out on the memory-capped staging VM."""
    ensure_schema()
    now = now_iso()
    with _conn() as c:
        c.executemany("INSERT OR IGNORE INTO expense_head_map"
                      "(source_value,expense_head,expense_type,confidence,source,updated_at)"
                      " VALUES(?,?,?,?,'fuzzy',?)",
                      [(sv, h, t, conf, now) for (sv, h, t, conf) in rows])
        return c.total_changes


def replace_budget_projection(fy: str, rows: list, source: str = "csv") -> int:
    """Refresh the budget_projection table for one FY, wholesale — the same seam a
    future token-authed Budget-Dashboard pull calls (pass it parsed rows). Each row is
    already normalised to the table's lean column set (see refresh_budget_projection)."""
    ensure_schema()
    now = now_iso()
    with _conn() as c:
        c.execute("DELETE FROM budget_projection WHERE fy=?", (fy,))
        for r in rows:
            c.execute(
                "INSERT INTO budget_projection(fy,cost_centre,business_unit,department,"
                "budget_owner,expense_type,expense_head,line_item,employee,donor,grant_id,"
                "cost_centre_id,amount_inr,pct_line,source,updated_at,dli,"
                + ",".join(MONTH_COLS) + ")"
                " VALUES(" + ",".join(["?"] * (17 + len(MONTH_COLS))) + ")",
                (fy, r.get("cost_centre", ""), r.get("business_unit", ""), r.get("department", ""),
                 r.get("budget_owner", ""), r.get("expense_type", ""), r.get("expense_head", ""),
                 r.get("line_item", ""), r.get("employee", ""), r.get("donor", ""),
                 r.get("grant_id", ""), r.get("cost_centre_id", ""),
                 float(r.get("amount_inr") or 0),
                 float(r.get("pct_line") or 0), source, now, r.get("dli", ""),
                 *(float(r.get(m) or 0) for m in MONTH_COLS)))
    return len(rows)


# grant_allocations' monthly columns are the shared MONTH_COLS (kept under the old name
# for the callers and tests that read it).
ALLOC_MONTH_COLS = MONTH_COLS


def replace_grant_allocations(fy: str, rows: list, source: str = "csv",
                              measures: list | None = None) -> int:
    """Refresh grant_allocations for one FY. Rows come from budget_api.derive_allocations
    (the two Allocated measures) or budget_utilisation.committed_rows (Committed): grant x
    line item x measure, annual + 12 months. Without `measures` the FY is replaced wholesale;
    with it, only those measures are deleted and rewritten — how each feed rewrites its own
    measures and leaves the other's alone.
    Rows carrying a measure outside `measures` are refused, not silently duplicated.
    Never merged into budget_lines — see the DDL comment for why."""
    ensure_schema()
    now = now_iso()
    if measures is not None:
        stray = {r.get("measure") for r in rows} - set(measures)
        if stray:
            raise ValueError(f"rows carry measures outside the replace set: {sorted(stray)}")
    cols = ("donor", "donor_code", "fc_nfc", "grant_code", "grant_name",
            "commitment_status", "carry_forward", "line_item", "measure")
    nums = ("annual_inr", "months_total_inr") + tuple(ALLOC_MONTH_COLS)
    sql = ("INSERT INTO grant_allocations(fy," + ",".join(cols + nums) +
           ",source,updated_at) VALUES(" + ",".join(["?"] * (len(cols) + len(nums) + 3)) + ")")
    with _conn() as c:
        if measures is None:
            c.execute("DELETE FROM grant_allocations WHERE fy=?", (fy,))
        else:
            c.execute("DELETE FROM grant_allocations WHERE fy=? AND measure IN (" +
                      ",".join("?" * len(measures)) + ")", (fy, *measures))
        for r in rows:
            c.execute(sql, (fy, *[r.get(k, "") for k in cols],
                            *[float(r.get(k) or 0) for k in nums], source, now))
    return len(rows)


# ---------------------------------------------------------------------------
# Import watermark + provisional rows
#
# A "provisional" donation is a placeholder pulled from a bank EMAIL ALERT
# before the canonical statement exists (source prefix below). It is meant to
# be superseded when the matching statement (PDF/CSV) imports. Provisional
# rows never advance an import watermark.
PROVISIONAL_SOURCE_PREFIXES = ("chase_email:",)


def is_provisional_source(source: str | None) -> bool:
    s = source or ""
    return any(s.startswith(p) for p in PROVISIONAL_SOURCE_PREFIXES)


def import_watermark(source_like: str = "chase_%") -> str | None:
    """High-water mark = latest CANONICAL import date for a source family
    (e.g. 'chase_pdf:%', 'chase_csv:%', or 'chase_%' for both). Provisional
    email-alert stubs are excluded so they never advance it. Returns
    'YYYY-MM-DD' or None if nothing canonical imported yet."""
    clauses = ["date IS NOT NULL", "date <> ''", "source LIKE ?"]
    params: list = [source_like]
    for p in PROVISIONAL_SOURCE_PREFIXES:
        clauses.append("source NOT LIKE ?")
        params.append(p + "%")
    with _conn() as c:
        r = c.execute(
            f"SELECT MAX(date) FROM donations WHERE {' AND '.join(clauses)}",
            params).fetchone()
    return r[0] if r and r[0] else None


def email_stub_allowed(date: str, source_like: str = "chase_%") -> bool:
    """True if a provisional email-alert stub for `date` is worth creating —
    i.e. the canonical statement import hasn't already covered that date.
    Stops us stubbing a transaction a statement already holds."""
    wm = import_watermark(source_like)
    return not (wm and date and date <= wm)


def resolve_contact_for_account(account_id: str) -> str:
    """Return the contact_id that should be paired with this account_id on
    a new donation, or '' if no clean 1:1 match exists.

    Rules:
      - Account must exist and have type='Individual' (or ACC-IND prefix).
      - Account must have exactly one contact (matched by contacts.account
        text == accounts.account_name, case-insensitive).
    For Institutions / Corporates / Foundations / Anonymous we never set
    contact_id automatically — they have many possible contacts and
    auto-pairing would be wrong.

    Used by every importer (Chase/Stripe/Razorpay/Benevity/etc.) and the
    mapDonation RPC so Individual donations show up on the contact page
    without a display-side union hack.
    """
    if not account_id:
        return ""
    with _conn() as c:
        a = c.execute(
            "SELECT account_name, type FROM accounts WHERE account_id=?",
            (account_id,)).fetchone()
        if not a:
            return ""
        is_individual = (str(a["type"] or "") == "Individual"
                         or str(account_id).startswith("ACC-IND"))
        if not is_individual:
            return ""
        contacts = c.execute(
            "SELECT contact_id FROM contacts WHERE LOWER(account)=LOWER(?)",
            (a["account_name"],)).fetchall()
        if len(contacts) == 1:
            return contacts[0]["contact_id"]
        return ""


def ensure_contact_for_individual(account_id: str, donor_name: str = "",
                                  donor_email: str = "") -> str:
    """Like resolve_contact_for_account but auto-creates a contact when an
    Individual account has zero contacts. Returns the contact_id.

    Used by mapDonation as a safety net so manually-tagging a donation to
    a freshly-imported Individual donor (e.g. via Tag UI) always lands a
    contact record too. Does NOT auto-create when there are already
    multiple contacts — ambiguous, needs human input.
    """
    if not account_id:
        return ""
    cid = resolve_contact_for_account(account_id)
    if cid:
        return cid
    with _conn() as c:
        a = c.execute(
            "SELECT account_name, type FROM accounts WHERE account_id=?",
            (account_id,)).fetchone()
        if not a:
            return ""
        is_individual = (str(a["type"] or "") == "Individual"
                         or str(account_id).startswith("ACC-IND"))
        if not is_individual:
            return ""
        existing = c.execute(
            "SELECT 1 FROM contacts WHERE LOWER(account)=LOWER(?) LIMIT 1",
            (a["account_name"],)).fetchone()
        if existing:
            return ""  # multiple contacts — ambiguous
        new_id = "C-AUTO-" + str(account_id).replace("ACC-", "").replace("-", "")
        c.execute(
            "INSERT INTO contacts(contact_id, account, full_name, "
            "primary_email, created_by, created_at) "
            "VALUES(?,?,?,?,?,?)",
            (new_id, a["account_name"],
             donor_name or a["account_name"], donor_email or "",
             "system", now_iso()))
        return new_id


STAFF_EMAIL_DOMAIN = "avantifellows.org"   # internal staff — never auto-create donor accounts
INDIV_MIN_INR = 100.0                       # skip trivial / test gifts below this (INR-equivalent)
_USD_TO_INR = 83.0                          # coarse rate, ranking-only (matches listDonors)


def _name_from_email(email: str) -> str:
    """Best-effort display name from an email local part (team can rename).

    One definition, shared with contact discovery: `contact_hygiene.name_from_email`
    drops bare initials, because 'v.kapur@' means the FIRST name is unknown, not that
    it is 'V' — this local copy used to return 'V Kapur' and that shape ended up on 20
    contacts. Unlike discovery, a de-anonymized donation must still land on a named
    account, so an unsplittable local part is used verbatim rather than left blank."""
    import contact_hygiene
    local = (email or "").split("@", 1)[0]
    return contact_hygiene.name_from_email(email) or local.capitalize() or email


def ensure_individual_accounts(created_by: str = "system") -> dict:
    """Ensure every Individual-tagged donation with a named donor is attributed
    to its own Individual account (+ a contact holding the email). Dedups donors
    by email, then by normalized name, so a repeat giver gets ONE account.

    Excludes: anonymous / blank-name rows, internal staff (@avantifellows.org),
    and gifts below INDIV_MIN_INR (INR-equivalent — filters ₹1 test gifts).
    Idempotent — safe to run after every ingest/reconcile. Returns counts.

    This is the "every individual gift becomes an Individual account" rule,
    applied to the canonical SQLite donations (build_model's old ≥50k CSV
    threshold only ever seeded the first cold start)."""
    def _norm(s):
        return re.sub(r"[^a-z0-9]", "", (s or "").lower())
    def _inr(amount, currency):
        return float(amount or 0) * (_USD_TO_INR if (currency or "").upper() == "USD" else 1.0)
    created, contacts_made, linked = [], 0, 0
    with _conn() as c:
        name2acc = {(r["account_name"] or "").strip().lower(): r["account_id"]
                    for r in c.execute("SELECT account_id, account_name FROM accounts").fetchall()}
        email2contact, name2contact = {}, {}
        for ct in c.execute("SELECT contact_id, full_name, primary_email, account FROM contacts").fetchall():
            em = (ct["primary_email"] or "").strip().lower()
            if em:
                email2contact.setdefault(em, dict(ct))
            nm = _norm(ct["full_name"])
            if nm:
                name2contact.setdefault(nm, dict(ct))
        groups: dict = {}
        for d in c.execute(
                "SELECT donation_id, donor_name, donor_email, amount, currency FROM donations "
                "WHERE tag_type='Individual' AND COALESCE(donor_name,'')<>'' "
                "AND COALESCE(account_id,'')='' AND COALESCE(amount,0)>0 "
                "AND LOWER(COALESCE(donor_email,'')) NOT LIKE ?",
                ("%@" + STAFF_EMAIL_DOMAIN,)).fetchall():
            if _inr(d["amount"], d["currency"]) < INDIV_MIN_INR:
                continue  # trivial / test gift
            em = (d["donor_email"] or "").strip().lower()
            nm = _norm(d["donor_name"])
            key = ("e:" + em) if em else ("n:" + nm)
            g = groups.setdefault(key, {"name": (d["donor_name"] or "").strip(), "email": em, "ids": []})
            g["ids"].append(d["donation_id"])

        # Pass B — DE-ANONYMIZE: a gift with a REAL email but an anonymous/blank
        # donor_name (incl. those parked on an Anonymous account) has a real
        # identity, so it must not stay anonymous. Key on email; derive a name.
        anon_acc = {r["account_id"] for r in c.execute(
            "SELECT account_id FROM accounts WHERE LOWER(COALESCE(type,''))='anonymous' "
            "OR account_name LIKE 'Anonymous%'").fetchall()}
        for d in c.execute(
                "SELECT donation_id, donor_email, amount, currency, account_id FROM donations "
                "WHERE tag_type='Individual' AND COALESCE(amount,0)>0 "
                "AND INSTR(LOWER(COALESCE(donor_email,'')), '@')>0 "
                "AND LOWER(COALESCE(donor_email,'')) NOT LIKE ? "
                "AND (COALESCE(donor_name,'')='' OR LOWER(donor_name) LIKE '%anonymous%')",
                ("%@" + STAFF_EMAIL_DOMAIN,)).fetchall():
            aid0 = (d["account_id"] or "").strip()
            if aid0 and aid0 not in anon_acc:
                continue  # already on a real (named) account — leave it
            if _inr(d["amount"], d["currency"]) < INDIV_MIN_INR:
                continue
            em = (d["donor_email"] or "").strip().lower()
            if not em:
                continue
            g = groups.setdefault("e:" + em, {"name": _name_from_email(em), "email": em, "ids": []})
            if not g["name"]:
                g["name"] = _name_from_email(em)
            g["ids"].append(d["donation_id"])

        # Pass C — UN-ABSORB workplace giving: an Individual/Workplace-Match gift
        # with a real PERSON name that's attributed to a company (Corporate/
        # Foundation/etc.) account means the employer absorbed an employee. Move
        # it to the person's own Individual account. SKIP org-aggregate rows
        # where the donor name IS the company/account (the employer's match pool).
        acc_meta = {r["account_id"]: ((r["type"] or ""), (r["account_name"] or ""))
                    for r in c.execute("SELECT account_id, type, account_name FROM accounts").fetchall()}
        for d in c.execute(
                "SELECT donation_id, donor_name, donor_email, amount, currency, company, account_id "
                "FROM donations WHERE tag_type IN ('Individual','Workplace-Match') "
                "AND COALESCE(donor_name,'')<>'' AND LOWER(donor_name) NOT LIKE '%anonymous%' "
                "AND COALESCE(account_id,'')<>'' AND COALESCE(amount,0)>0 "
                "AND LOWER(COALESCE(donor_email,'')) NOT LIKE ?",
                ("%@" + STAFF_EMAIL_DOMAIN,)).fetchall():
            atype, aname = acc_meta.get(d["account_id"], ("", ""))
            if (atype or "").strip().lower() == "individual":
                continue  # already on a person's account
            dn = _norm(d["donor_name"])
            if dn and (dn == _norm(aname) or dn == _norm(d["company"])):
                continue  # org-aggregate row (donor == company/account) — keep on org
            if _inr(d["amount"], d["currency"]) < INDIV_MIN_INR:
                continue
            em = (d["donor_email"] or "").strip().lower()
            key = ("e:" + em) if em else ("n:" + dn)
            g = groups.setdefault(key, {"name": (d["donor_name"] or "").strip(), "email": em, "ids": []})
            g["ids"].append(d["donation_id"])

        for g in groups.values():
            name, email = g["name"], g["email"]
            # 1. reuse an existing account: via a matching contact, then by account name
            ct = (email2contact.get(email) if email else None) or name2contact.get(_norm(name))
            acc_id, acc_name = None, account_names.clean(name)   # "Shah, Ravi" would orphan contacts
            if ct:
                an = (ct["account"] or "").split(",")[0].strip()
                cand = name2acc.get(an.lower()) if an else None
                # Never re-attach a person to a company/employer account — the
                # contact is often tagged to the employer (un-absorb safety).
                if cand and (acc_meta.get(cand, ("", ""))[0] or "").strip().lower() == "individual":
                    acc_id, acc_name = cand, an
            if not acc_id and acc_name.lower() in name2acc \
                    and (acc_meta.get(name2acc[acc_name.lower()], ("", ""))[0] or "").strip().lower() == "individual":
                acc_id = name2acc[acc_name.lower()]
            # 2. else create the Individual account
            if not acc_id:
                base = "ACC-IND" + re.sub(r"[^A-Za-z0-9]", "", name)[:14].upper()
                aid, n = base, 1
                while c.execute("SELECT 1 FROM accounts WHERE account_id=?", (aid,)).fetchone():
                    n += 1
                    aid = f"{base}-{n}"
                c.execute("INSERT INTO accounts(account_id, account_name, type, created_by, created_at) "
                          "VALUES(?,?,?,?,?)", (aid, acc_name, "Individual", created_by, now_iso()))
                name2acc[acc_name.lower()] = aid
                acc_id = aid
                created.append((aid, acc_name))
            # 3. link this donor's donations
            for did in g["ids"]:
                c.execute("UPDATE donations SET account_id=? WHERE donation_id=?", (acc_id, did))
                linked += 1
            # 4. ensure a contact holds the email, linked to the account
            if ct:
                names = [x.strip() for x in (ct["account"] or "").split(",") if x.strip()]
                if acc_name not in names:
                    names.append(acc_name)
                    c.execute("UPDATE contacts SET account=? WHERE contact_id=?",
                              (", ".join(names), ct["contact_id"]))
            elif not c.execute("SELECT 1 FROM contacts WHERE LOWER(account)=LOWER(?) LIMIT 1",
                               (acc_name,)).fetchone():
                cid = bcid = "C-AUTOIND-" + re.sub(r"[^A-Za-z0-9]", "", name)[:14].upper()
                cn = 1
                while c.execute("SELECT 1 FROM contacts WHERE contact_id=?", (cid,)).fetchone():
                    cn += 1
                    cid = f"{bcid}-{cn}"
                c.execute("INSERT INTO contacts(contact_id, account, full_name, primary_email, "
                          "created_by, created_at) VALUES(?,?,?,?,?,?)",
                          (cid, acc_name, name, email, created_by, now_iso()))
                contacts_made += 1
    for aid, name in created:  # audit log (own connection — outside the txn above)
        log("accounts", aid, "create", f"individual donor account (auto, from gift) — {name}", created_by)
    return {"accounts_created": len(created), "contacts_created": contacts_made, "donations_linked": linked}


def ensure_account_for_contact(contact_id: str, created_by: str = "system") -> str:
    """Return the contact's account_id, creating an Individual donor account
    from the contact when it has none. Inverse of ensure_contact_for_individual
    — lets the Tag UI attribute a donation to a contact-only donor in one step
    (donations key on account_id). Idempotent: re-tagging the same contact
    reuses the account it created.
    """
    if not contact_id:
        return ""
    with _conn() as c:
        row = c.execute(
            "SELECT full_name, account FROM contacts WHERE contact_id=?",
            (contact_id,)).fetchone()
        if not row:
            return ""
        # Already linked to an existing account (link is by account_name)?
        acc_name = (row["account"] or "").strip()
        if acc_name:
            a = c.execute(
                "SELECT account_id FROM accounts WHERE LOWER(account_name)=LOWER(?) LIMIT 1",
                (acc_name,)).fetchone()
            if a:
                return a["account_id"]
        name = account_names.clean(row["full_name"] or acc_name)   # no comma in an account name
        if not name:
            return ""
        base = "ACC-" + re.sub(r"[^A-Za-z0-9]", "", name)[:16].upper()
        aid, n = base, 1
        while True:
            ex = c.execute("SELECT account_name FROM accounts WHERE account_id=?",
                           (aid,)).fetchone()
            if not ex:
                break
            if (ex["account_name"] or "").strip().lower() == name.lower():
                # Same donor already has this account — reuse + ensure the link.
                c.execute("UPDATE contacts SET account=? WHERE contact_id=?",
                          (ex["account_name"], contact_id))
                return aid
            n += 1
            aid = f"{base}-{n}"  # different donor, same short id → suffix
        now = now_iso()
        c.execute(
            "INSERT INTO accounts(account_id, account_name, type, created_by, created_at) "
            "VALUES(?,?,?,?,?)", (aid, name, "Individual", created_by, now))
        c.execute("UPDATE contacts SET account=? WHERE contact_id=?", (name, contact_id))
    log("accounts", aid, "create", f"individual donor account from contact {contact_id}", created_by)
    return aid


def auto_fee_adjustments() -> int:
    """Sweep every Chase Bank-Deposit row with children and create a
    synthetic Reconciliation child for any leftover delta (platform fees
    held back by Stripe/Razorpay/Benevity). Donor still gets full gross
    credit. Adjustment rows are excluded from donation totals.

    Self-healing — wipes its own prior auto rows each sweep and recomputes
    from the deposit's current real children, so it stays correct as more
    children link over time and never accumulates duplicates. Manual
    adjustments (source 'manual_adjustment:%') are left untouched; deposits
    that carry one are skipped so the human-entered fee stands.
    Stripe/Razorpay children use net_amount; everything else uses amount.
    Importers call this at the end of each import so newly-linked
    deposits balance automatically.
    """
    from constants import FEE_PLATFORMS, deposit_tolerance
    created = 0
    now = now_iso()
    with _conn() as c:
        # Drop our own prior auto rows up front. The nightly rebuild strips
        # bank_deposit_id off these synthetic rows, so a guard keyed on it
        # used to miss them and add a fresh copy every run. Wiping + recreating
        # is idempotent regardless.
        c.execute("DELETE FROM donations WHERE donation_id LIKE 'DON-ADJUST-%' "
                  "AND source LIKE 'auto_adjustment:%'")
        chase = c.execute(
            "SELECT donation_id, date, amount, currency, entity, bank_ref "
            "FROM donations WHERE platform='Chase' AND tag_type='Bank-Deposit'"
        ).fetchall()
        for cd in chase:
            cid = cd["donation_id"]
            camt = float(cd["amount"] or 0)
            # Real children only — exclude any adjustment rows from the sum.
            children = c.execute(
                "SELECT amount, net_amount, platform FROM donations "
                "WHERE bank_deposit_id = ? AND donation_id NOT LIKE 'DON-ADJUST-%'",
                (cid,)).fetchall()
            if not children:
                continue
            # A human-entered fee on this deposit wins — don't auto-add too.
            # Keyed on parent_donation_id (stable across rebuild, unlike
            # bank_deposit_id).
            if c.execute(
                "SELECT 1 FROM donations WHERE parent_donation_id=? "
                "AND donation_id LIKE 'DON-ADJUST-%' "
                "AND source LIKE 'manual_adjustment:%' LIMIT 1",
                (cid,)).fetchone():
                continue
            def _v(row):
                if (row["platform"] or "") in FEE_PLATFORMS:
                    n = float(row["net_amount"] or 0)
                    if n > 0:
                        return n
                return float(row["amount"] or 0)
            child_sum = sum(_v(r) for r in children)
            delta = camt - child_sum
            if abs(delta) < 0.01:
                continue
            # Only a fee-sized gap is booked as a fee. Uncapped, this booked whatever was left
            # — a Stripe charge linked to the wrong payout read as a "$5,240 fee adjustment" and
            # the deposit as reconciled. A bigger gap stays open for a person to look at.
            if abs(delta) > deposit_tolerance(camt):
                continue
            plat = (children[0]["platform"] or "?")
            did = f"DON-ADJUST-{cid}-01"
            label = (f"{plat} fee adjustment" if delta < 0
                     else f"{plat} adjustment")
            note = (f"Auto-added to close delta on Chase {cd['date']} "
                    f"${camt:.2f} {plat} payout (delta={delta:.2f})")
            c.execute(
                "INSERT INTO donations(donation_id,platform,entity,date,year,"
                "currency,amount,amount_usd,donor_name,account_name,account_id,"
                "tag_type,bank_deposit_id,parent_donation_id,source,"
                "ingested_at,notes,tag_source,tag_reason,"
                "tagged_by,tagged_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (did, plat, cd["entity"] or "AF USA", cd["date"],
                 (cd["date"] or "")[:4], cd["currency"] or "USD", delta,
                 delta if (cd["currency"] or "USD") == "USD" else 0,
                 label, label, "", "Reconciliation", cid, cid,
                 f"auto_adjustment:{plat.lower()}_fees", now, note,
                 "importer", "auto fee adjustment from reconciler delta",
                 "system", now))
            created += 1
    return created


def backfill_contact_ids(source_like: str | None = None,
                          donation_ids: list[str] | None = None) -> int:
    """Sweep donations and set contact_id where account is Individual with
    exactly one contact and contact_id is blank. Returns rows updated.

    Importers call this at the end of an import to wire Individual rows
    to their contact in one pass — no per-row Python lookups needed.

    Args:
        source_like: optional SQL LIKE pattern (e.g. 'chase_pdf:%') to
            limit the sweep to rows from this importer.
        donation_ids: alternatively limit to this exact set of IDs.
    """
    where = ["(contact_id IS NULL OR contact_id='')", "account_id != ''"]
    params: list = []
    if source_like:
        where.append("source LIKE ?")
        params.append(source_like)
    if donation_ids:
        placeholders = ",".join("?" * len(donation_ids))
        where.append(f"donation_id IN ({placeholders})")
        params.extend(donation_ids)
    sql = (
        "UPDATE donations SET contact_id = ("
        "  SELECT c.contact_id FROM contacts c "
        "  WHERE LOWER(c.account)=LOWER(("
        "    SELECT a.account_name FROM accounts a "
        "    WHERE a.account_id=donations.account_id)) LIMIT 1) "
        "WHERE " + " AND ".join(where) + " "
        "AND EXISTS (SELECT 1 FROM accounts a "
        "            WHERE a.account_id=donations.account_id "
        "            AND (a.type='Individual' OR a.account_id LIKE 'ACC-IND%')) "
        "AND (SELECT COUNT(*) FROM contacts c WHERE LOWER(c.account)="
        "     LOWER((SELECT a.account_name FROM accounts a "
        "            WHERE a.account_id=donations.account_id))) = 1"
    )
    with _conn() as c:
        return c.execute(sql, params).rowcount


def _swap_account_in_contacts(c, old: str, new: str) -> int:
    """Repoint contacts whose comma-separated `account` list contains `old`:
    replace old→new within the list (or drop old when `new` is blank), deduping
    and preserving order. A whole-field `UPDATE … WHERE account=?` misses any
    multi-account contact, stranding the old name (dead chips after a merge)."""
    old = (old or "").strip()
    if not old:
        return 0
    n = 0
    for r in c.execute("SELECT contact_id, account FROM contacts WHERE account LIKE ?",
                       ("%" + old + "%",)).fetchall():
        names = [s.strip() for s in str(r["account"] or "").split(",") if s.strip()]
        if old not in names:
            continue  # LIKE substring false-positive (e.g. 'Sun' inside 'Sunil')
        out, seen = [], set()
        for nm in names:
            repl = (new or "").strip() if nm == old else nm
            if repl and repl.lower() not in seen:
                seen.add(repl.lower())
                out.append(repl)
        new_val = ", ".join(out)
        if new_val != str(r["account"] or ""):
            c.execute("UPDATE contacts SET account=? WHERE contact_id=?", (new_val, r["contact_id"]))
            n += 1
    return n


def rename_account(old_name: str, new_name: str) -> int:
    """Cascade an account rename to every table that references it by name."""
    account_names.check(new_name)   # a comma would split every contact link in two
    n = 0
    with _conn() as c:
        # comms_engagements keeps account_id too, but its list and grid show the name column
        for t in ("grants", "tasks", "comms_engagements"):
            n += c.execute(f'UPDATE "{t}" SET account=? WHERE account=?', (new_name, old_name)).rowcount
        n += _swap_account_in_contacts(c, old_name, new_name)  # comma-list aware
    return n


def dup_key(kind: str, ids) -> str:
    return f"{kind}:" + ",".join(sorted(str(i) for i in ids if i))


def ignore_merge(kind: str, ids, user: str = "") -> str:
    key = dup_key(kind, ids)
    with _conn() as c:
        c.execute('INSERT OR REPLACE INTO merge_ignores(key, kind, "user", created_at) '
                  'VALUES(?,?,?,?)', (key, kind, user, now_iso()))
    return key


def merge_ignore_keys(kind: str | None = None) -> set:
    with _conn() as c:
        if kind:
            rows = c.execute("SELECT key FROM merge_ignores WHERE kind=?", (kind,)).fetchall()
        else:
            rows = c.execute("SELECT key FROM merge_ignores").fetchall()
    return {r["key"] for r in rows}


def merge_institution(dup_id: str, keeper_id: str, user: str = "") -> dict:
    """Fold a duplicate institution into a keeper: move its accounts + contacts,
    add its domain/name to the keeper's aliases, delete the duplicate."""
    if dup_id == keeper_id:
        raise ValueError("dup and keeper are the same institution")
    with _conn() as c:
        dup = c.execute("SELECT legal_name, domain FROM institutions WHERE institution_id=?", (dup_id,)).fetchone()
        keep = c.execute("SELECT legal_name, domain, aliases FROM institutions WHERE institution_id=?", (keeper_id,)).fetchone()
        if not dup or not keep:
            raise ValueError("dup or keeper institution not found")
        na = c.execute("UPDATE accounts SET institution_id=? WHERE institution_id=?", (keeper_id, dup_id)).rowcount
        nc = c.execute("UPDATE contacts SET institution_id=? WHERE institution_id=?", (keeper_id, dup_id)).rowcount
        al = {x.strip() for x in (keep["aliases"] or "").split(",") if x.strip()}
        for v in (dup["domain"], dup["legal_name"]):
            v = (v or "").strip()
            if v and v != (keep["legal_name"] or "").strip() and v != (keep["domain"] or "").strip():
                al.add(v)
        c.execute("UPDATE institutions SET aliases=? WHERE institution_id=?", (", ".join(sorted(al)), keeper_id))
        c.execute("DELETE FROM institutions WHERE institution_id=?", (dup_id,))
    log("institutions", dup_id, "merge", f"{dup['legal_name']} → {keep['legal_name']} ({keeper_id})", user)
    return {"ok": True, "accounts": na, "contacts": nc, "keeper": keep["legal_name"]}


_INST_GENERIC_DOMAINS = {
    "gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "me.com",
    "mac.com", "aol.com", "googlemail.com", "ymail.com", "live.com", "msn.com",
    "protonmail.com", "comcast.net", "sbcglobal.net", "earthlink.net", "optonline.net",
    "avantifellows.org", "avantifellowsusa.org", "yahoo.es",
}


def _inst_generic_domains() -> set:
    """The domains above plus the org's own list (org config `institution_generic_domains`):
    personal and family domains that would otherwise seed an institution named for a person."""
    import org_config
    return _INST_GENERIC_DOMAINS | {d.lower() for d in org_config.get("institution_generic_domains", []) or []}


def _inst_id(domain: str) -> str:
    return "INST-" + re.sub(r"[^A-Za-z0-9]", "", domain.split(".")[0])[:18].upper()


def _email_domain(email: str) -> str:
    e = (email or "").lower().strip()
    e = re.split(r"[,;\s]+", e)[0]  # multi-value fields: take the first address only
    return e.split("@", 1)[1] if "@" in e else ""


def seed_institutions(created_by: str = "seed") -> dict:
    """Phase-1 high-confidence auto-seed (idempotent, fills only blank
    institution_id — never overrides a manual mapping).

    Signal = email/account DOMAIN (primary) + donation `company` (secondary).
    An institution is created for a domain only when it would group ≥2 members
    (so we don't mint a 1-member institution per org). legal_name/domain come
    from the enriched accounts.parquet org rows. notes/bank_ref mining and the
    workplace split are deferred to later phases (review tier)."""
    import datastore
    generic = _inst_generic_domains()
    # Enriched org identity (domain + legal_name) from the pipeline parquet.
    acct_domain: dict = {}   # account_id -> domain
    dom_legal: dict = {}     # domain -> legal_name (from an org account)
    try:
        pa = datastore.read("accounts").fillna("")
    except Exception:
        pa = None
    if pa is not None and not pa.empty:
        for _, r in pa.iterrows():
            d = str(r.get("domain") or "").lower().strip()
            if not d or d in generic:
                continue
            acct_domain[r["account_id"]] = d
            if str(r.get("type", "")) != "Individual" and d not in dom_legal:
                ln = str(r.get("legal_name") or "").strip() or str(r.get("account_name") or "").strip()
                if ln:
                    dom_legal[d] = ln

    with _conn() as c:
        name2acc = {(r["account_name"] or "").strip().lower(): r["account_id"]
                    for r in c.execute("SELECT account_id, account_name FROM accounts").fetchall()}
        acc_type = {r["account_id"]: (r["type"] or "")
                    for r in c.execute("SELECT account_id, type FROM accounts").fetchall()}

        # --- gather members per domain ---
        dom_accounts: dict = {}   # domain -> set(account_id)
        dom_contacts: dict = {}   # domain -> set(contact_id)
        def _mappable(aid):
            # Anonymous / placeholder accounts never belong to an institution.
            t = (acc_type.get(aid) or "").strip().lower()
            return t != "anonymous"
        for aid, d in acct_domain.items():
            if _mappable(aid):
                dom_accounts.setdefault(d, set()).add(aid)
        for ct in c.execute("SELECT contact_id, account, primary_email FROM contacts").fetchall():
            d = _email_domain(ct["primary_email"])
            if not d or d in generic:
                continue
            dom_contacts.setdefault(d, set()).add(ct["contact_id"])
            an = (ct["account"] or "").split(",")[0].strip().lower()
            aid = name2acc.get(an)
            if aid and _mappable(aid):
                dom_accounts.setdefault(d, set()).add(aid)
        # workplace company → domain (via the org account that owns the domain)
        norm = lambda s: re.sub(r"[^a-z0-9]", "", (s or "").lower())
        legal_norm = {norm(ln): d for d, ln in dom_legal.items()}
        for row in c.execute("SELECT DISTINCT company FROM donations WHERE COALESCE(company,'')<>''").fetchall():
            co = norm(row["company"])
            if len(co) < 4:
                continue
            d = next((dd for nk, dd in legal_norm.items() if co in nk or nk in co), None)
            if not d:
                continue
            for r in c.execute("SELECT DISTINCT account_id FROM donations WHERE company=? AND COALESCE(account_id,'')<>''",
                               (row["company"],)).fetchall():
                if _mappable(r["account_id"]):
                    dom_accounts.setdefault(d, set()).add(r["account_id"])

        # --- create institutions only where they group ≥2 members, then map ---
        # durability: a domain already folded into a keeper's aliases (via a prior
        # merge) must NOT be recreated — map its members to that keeper instead.
        alias_owner = {}
        for r in c.execute("SELECT institution_id, aliases FROM institutions").fetchall():
            for a in (r["aliases"] or "").split(","):
                a = a.strip().lower()
                if a:
                    alias_owner[a] = r["institution_id"]
        stats = {"institutions": 0, "accounts_mapped": 0, "contacts_mapped": 0, "domains": 0}
        for d in sorted(set(dom_accounts) | set(dom_contacts)):
            members = len(dom_accounts.get(d, set())) + len(dom_contacts.get(d, set()))
            ln = dom_legal.get(d) or d.split(".")[0].capitalize()
            if members < 2:
                continue
            stats["domains"] += 1
            row = c.execute("SELECT institution_id FROM institutions WHERE lower(domain)=?", (d,)).fetchone()
            if row:
                iid = row["institution_id"]
            elif d in alias_owner:
                iid = alias_owner[d]  # folded into a keeper already — reuse, don't recreate
            else:
                iid = _inst_id(d)
                while c.execute("SELECT 1 FROM institutions WHERE institution_id=?", (iid,)).fetchone():
                    iid += "X"
                c.execute("INSERT INTO institutions(institution_id, legal_name, domain, created_by, created_at) "
                          "VALUES(?,?,?,?,?)", (iid, ln, d, created_by, now_iso()))
                stats["institutions"] += 1
            for aid in dom_accounts.get(d, set()):
                cur = c.execute("SELECT institution_id FROM accounts WHERE account_id=?", (aid,)).fetchone()
                if cur and not (cur["institution_id"] or "").strip():
                    c.execute("UPDATE accounts SET institution_id=? WHERE account_id=?", (iid, aid))
                    stats["accounts_mapped"] += 1
            for cid in dom_contacts.get(d, set()):
                cur = c.execute("SELECT institution_id FROM contacts WHERE contact_id=?", (cid,)).fetchone()
                if cur and not (cur["institution_id"] or "").strip():
                    c.execute("UPDATE contacts SET institution_id=? WHERE contact_id=?", (iid, cid))
                    stats["contacts_mapped"] += 1
    return stats


def _consolidate_row(c, table, key, keeper_id, dupd, keepd, fill=(),
                     notes_field="notes", provenance="") -> None:
    """Fold a dup row's info into the keeper before deletion — never lose data:
    fill the keeper's BLANK `fill` fields from the dup, and append the dup's
    notes (tagged with provenance). Never overwrites a non-blank keeper value."""
    upd = {}
    for f in fill:
        if f in keepd and not str(keepd.get(f) or "").strip() and str(dupd.get(f) or "").strip():
            upd[f] = dupd[f]
    dn = str(dupd.get(notes_field) or "").strip()
    if dn:
        kn = str(keepd.get(notes_field) or "").strip()
        tag = f"[{provenance}] " if provenance else ""
        upd[notes_field] = kn + ("\n\n" if kn else "") + tag + dn
    if upd:
        sets = ", ".join(f'"{k}"=?' for k in upd)
        c.execute(f'UPDATE "{table}" SET {sets} WHERE {key}=?', (*upd.values(), keeper_id))


def merge_account(dup_id: str, keeper_id: str, user: str = "") -> dict:
    """Merge a duplicate account into a keeper: move its donations (by id) and
    by-name references (grants/contacts/tasks) + reporting timelines to the
    keeper, then delete the duplicate row. Returns moved-row counts. The caller
    is responsible for backing up the DB first (this is irreversible)."""
    if dup_id == keeper_id:
        raise ValueError("dup and keeper are the same account")
    with _conn() as c:
        dup = c.execute("SELECT * FROM accounts WHERE account_id=?", (dup_id,)).fetchone()
        keep = c.execute("SELECT * FROM accounts WHERE account_id=?", (keeper_id,)).fetchone()
        if not dup or not keep:
            raise ValueError("dup or keeper account not found")
        dup_name, keep_name = dup["account_name"], keep["account_name"]
        # CONSOLIDATE: fill keeper's blank fields from the dup + append its notes,
        # so a merge never loses information — it folds it into the keeper.
        _consolidate_row(c, "accounts", "account_id", keeper_id, dict(dup), dict(keep),
                         fill=("fr_poc", "domain", "legal_name", "institution_id", "summary",
                               "board_poc", "fc_nfc", "engagement_level", "discord_channel", "next_steps"),
                         provenance=f"merged from {dup_name} ({dup_id})")
        counts = {"donations": c.execute(
            "UPDATE donations SET account_id=?, account_name=? WHERE account_id=?",
            (keeper_id, keep_name, dup_id)).rowcount}
        for t in ("grants", "tasks"):
            counts[t] = c.execute(f'UPDATE "{t}" SET account=? WHERE account=?',
                                  (keep_name, dup_name)).rowcount
        counts["account_people"] = __import__("account_people").merge_into(c, "account", dup_id, keeper_id)
        # contacts.account is a comma-LIST — whole-field match misses multi-account
        # contacts and strands the dup name. Swap it inside each contact's list.
        counts["contacts"] = _swap_account_in_contacts(c, dup_name, keep_name)
        counts["reporting"] = c.execute(
            "UPDATE reporting_timelines SET account_id=? WHERE account_id=?",
            (keeper_id, dup_id)).rowcount
        # donor_files was missed here for a long time, and a merge strands a donor's entire
        # document history when it is: 104 files still pointed at a donor account id, an account
        # deleted by some earlier merge. They carry BOTH an id and a name, and both have to move —
        # doc_sweep joins on the id, the Donor Files page groups by the name.
        counts["donor_files"] = c.execute(
            "UPDATE donor_files SET acc_id=?, donor=? WHERE acc_id=? OR donor=?",
            (keeper_id, keep_name, dup_id, dup_name)).rowcount
        c.execute("DELETE FROM accounts WHERE account_id=?", (dup_id,))
    log("accounts", dup_id, "merge", f"{dup_name} → {keep_name} ({keeper_id})", user)
    if counts.get("donor_files"):
        export_donor_files_to_parquet()      # or the moved rows die on the next reseed
    return {"ok": True, "dup": dup_name, "keeper": keep_name, "moved": counts,
            "warnings": _merge_leftovers(dup_id, dup_name, keeper_id)}


def _merge_leftovers(dup_id: str, dup_name: str, keeper_id: str) -> list[str]:
    """What the merge could NOT fix, said out loud.

    A merge that returns only "ok" reads as "nothing left behind", and twice now something was:
    donor_files kept pointing at a deleted account, and a donor root in `drive_config` kept
    pointing at one too — so every new file under that folder was tagged to an account that no
    longer existed. Neither surfaced anywhere; both were found months later from the outside.
    """
    out: list[str] = []
    # A Drive root is org config, not a table the merge moves — it can only say so.
    import drive_config
    if dup_id in drive_config.donor_roots():
        out.append(
            f"{dup_id} has a donor root in org config donor_drive_roots. Move that folder id to "
            f"'{keeper_id}' (or into donor_drive_extra_roots if {keeper_id} already has one), or every "
            f"new file filed there will be tagged to an account that no longer exists.")
    # Anything still naming the dup, in the tables a merge is supposed to move.
    with _conn() as c:
        def _n(sql, *args):
            try:
                return c.execute(sql, args).fetchone()[0]
            except sqlite3.Error:
                return 0
        left = {
            "grants": _n("SELECT COUNT(*) FROM grants WHERE account=?", dup_name),
            "tasks": _n("SELECT COUNT(*) FROM tasks WHERE account=?", dup_name),
            "donations": _n("SELECT COUNT(*) FROM donations WHERE account_id=?", dup_id),
            "donor_files": _n("SELECT COUNT(*) FROM donor_files WHERE acc_id=? OR donor=?",
                              dup_id, dup_name),
            "reporting_timelines": _n("SELECT COUNT(*) FROM reporting_timelines WHERE account_id=?",
                                      dup_id),
        }
    for table, n in left.items():
        if n:
            out.append(f"{n} {table} row(s) still reference {dup_name} ({dup_id}) after the merge.")
    return out


def merge_grant(dup_id: str, keeper_id: str, user: str = "") -> dict:
    """Merge a duplicate grant into a keeper: fold the dup's blank-filling fields +
    notes into the keeper, move its meetings + reporting timelines (by grant_id),
    then delete the duplicate. Returns moved-row counts. Caller backs up the DB first
    (irreversible). Only BLANK keeper fields are filled — amounts/status already on the
    keeper win, so merging two copies of the same grant never double-counts the money."""
    if dup_id == keeper_id:
        raise ValueError("dup and keeper are the same grant")
    with _conn() as c:
        dup = c.execute("SELECT * FROM grants WHERE grant_id=?", (dup_id,)).fetchone()
        keep = c.execute("SELECT * FROM grants WHERE grant_id=?", (keeper_id,)).fetchone()
        if not dup or not keep:
            raise ValueError("dup or keeper grant not found")
        dupd, keepd = dict(dup), dict(keep)
        _consolidate_row(c, "grants", "grant_id", keeper_id, dupd, keepd,
                         fill=("grant_name", "status", "entity", "likelihood", "fr_poc", "cost_centre",
                               "discord_channel", "proposal_link", "budget_link", "kpi_link", "mou_link",
                               "reports_link", "grant_type", "period", "app_deadline", "decision_date",
                               "currency", "fy26_amount", "fy27_amount", "fy28_amount", "fy29_amount",
                               "fy30_amount", "fy31_amount", "fy32_amount"),
                         provenance=f"merged from {dupd.get('grant_name') or dup_id} ({dup_id})")
        counts = {}
        for t in ("grant_meetings", "reporting_timelines"):
            counts[t] = c.execute(f'UPDATE "{t}" SET grant_id=? WHERE grant_id=?',
                                  (keeper_id, dup_id)).rowcount
        c.execute("DELETE FROM grants WHERE grant_id=?", (dup_id,))
    dn, kn = dupd.get("grant_name") or dup_id, keepd.get("grant_name") or keeper_id
    log("grants", dup_id, "merge", f"{dn} → {kn} ({keeper_id})", user)
    return {"ok": True, "dup": dn, "keeper": kn, "moved": counts}


def merge_contact(dup_id: str, keeper_id: str, user: str = "") -> dict:
    """Merge a duplicate contact into a keeper: move its donations / event
    attendance / notes / lists (by contact_id) to the keeper, plus its phones, target
    gifts, aliases and Google links (contact_merge.move_rows), then delete the duplicate.
    Returns moved-row counts. Caller must back up the DB first."""
    if dup_id == keeper_id:
        raise ValueError("dup and keeper are the same contact")
    with _conn() as c:
        dup = c.execute("SELECT * FROM contacts WHERE contact_id=?", (dup_id,)).fetchone()
        keep = c.execute("SELECT * FROM contacts WHERE contact_id=?", (keeper_id,)).fetchone()
        if not dup or not keep:
            raise ValueError("dup or keeper contact not found")
        dupd, keepd = dict(dup), dict(keep)
        # CONSOLIDATE: fill keeper's blanks + fold the dup's extra email + notes.
        _consolidate_row(c, "contacts", "contact_id", keeper_id, dupd, keepd,
                         fill=("primary_email", "job_title", "organisation", "linkedin",
                               "partner", "partner_id", "location", "priority", "institution_id"),
                         provenance=f"merged from {dupd.get('full_name')} ({dup_id})")
        # union the account-name tags so the keeper ends tagged to BOTH contacts' accounts
        # (a comma-separated name list) — a merge combines links, never drops the dup's.
        seen, merged_accts = set(), []
        for nm in (str(keepd.get("account") or "") + "," + str(dupd.get("account") or "")).split(","):
            nm = nm.strip()
            if nm and nm.lower() not in seen:
                seen.add(nm.lower())
                merged_accts.append(nm)
        new_acct = ", ".join(merged_accts)
        if new_acct != str(keepd.get("account") or ""):
            c.execute("UPDATE contacts SET account=? WHERE contact_id=?", (new_acct, keeper_id))
        # fold the dup's primary email into the keeper's other_emails if distinct
        dep = str(dupd.get("primary_email") or "").strip().lower()
        kep = str(keepd.get("primary_email") or dupd.get("primary_email") or "").strip().lower()   # a blank keeper took the dup's via fill
        if dep and dep != kep:
            # split on ANY separator — a legacy other_emails can be newline- or
            # semicolon-jammed, and splitting on ',' alone would treat the whole
            # blob as one address and re-append a duplicate.
            others = {x.strip().lower() for x in re.split(r"[,;\s]+", str(keepd.get("other_emails") or ""))
                      if x.strip()}
            if dep not in others:
                others.add(dep)
                c.execute("UPDATE contacts SET other_emails=? WHERE contact_id=?",
                          (", ".join(sorted(others)), keeper_id))
        counts = {}
        for t in ("donations", "contact_notes"):
            try:
                counts[t] = c.execute(f'UPDATE "{t}" SET contact_id=? WHERE contact_id=?',
                                      (keeper_id, dup_id)).rowcount
            except sqlite3.OperationalError:
                counts[t] = 0
        counts["account_people"] = __import__("account_people").merge_into(c, "contact", dup_id, keeper_id)
        # attendance, like lists below: an event they were both on stays one row, at the
        # stronger status — a blind UPDATE put the keeper on that guest list twice.
        import event_attendance_rpc   # late: it imports webdb
        try:
            counts["event_attendance"] = event_attendance_rpc.merge_into(c, dup_id, keeper_id)
        except sqlite3.OperationalError:
            counts["event_attendance"] = 0
        # contact_lists can't be repointed with a blind UPDATE: (contact_id, list_name)
        # is effectively unique, so moving the dup onto a list the keeper is already on
        # would duplicate the membership. Move only the lists the keeper is NOT on, then
        # drop the rest — otherwise the dup's rows survive it and point at a contact that
        # no longer exists. 260 past merges had left 29 such orphans, which is how the
        # mailing-list counts came to exceed the number of contacts on them.
        try:
            counts["contact_lists"] = c.execute(
                'UPDATE contact_lists SET contact_id=? WHERE contact_id=? AND list_name NOT IN '
                '(SELECT list_name FROM contact_lists WHERE contact_id=?)',
                (keeper_id, dup_id, keeper_id)).rowcount
            c.execute("DELETE FROM contact_lists WHERE contact_id=?", (dup_id,))
        except sqlite3.OperationalError:
            counts["contact_lists"] = 0
        import contact_merge   # late: contact_merge → contact_phones imports webdb
        counts.update(contact_merge.move_rows(c, dup_id, keeper_id, user, now_iso()))   # phones, gifts, aliases, Google links
        c.execute("UPDATE contacts SET partner_id=? WHERE partner_id=?", (keeper_id, dup_id))   # their partner now points at the keeper
        c.execute("DELETE FROM contacts WHERE contact_id=?", (dup_id,))
    log("contacts", dup_id, "merge", f"{dup['full_name']} → {keep['full_name']} ({keeper_id})", user)
    if counts["contact_phones"]:   # THAT the keeper's phone changed, never the number (admin-only)
        log_change("contacts", keeper_id, "edit", user, [{"field": "phone", "old": "", "new": "(merged)"}])
    return {"ok": True, "dup": dup["full_name"], "keeper": keep["full_name"], "moved": counts}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")


def now_ts() -> str:
    """Microsecond-precision UTC timestamp. Use where the value is also a row key —
    e.g. notes key on `ts`, and minute-precision `now_iso()` collides for two notes
    added in the same minute (edit/delete/pin would then hit both)."""
    return datetime.now(timezone.utc).isoformat()


# US state name → 2-letter code, so "City, California" / "City, CALIF" converge on
# "City, CA". (India locations have no such code — their region is just Title-Cased.)
_US_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA",
    "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA",
    "kansas": "KS", "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV", "new hampshire": "NH",
    "new jersey": "NJ", "new mexico": "NM", "new york": "NY", "north carolina": "NC",
    "north dakota": "ND", "ohio": "OH", "oklahoma": "OK", "oregon": "OR", "pennsylvania": "PA",
    "rhode island": "RI", "south carolina": "SC", "south dakota": "SD", "tennessee": "TN",
    "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY", "calif": "CA", "mass": "MA",
    "district of columbia": "DC", "washington dc": "DC", "washington d.c.": "DC",
}


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def contact_kinds() -> dict:
    """{contact_id: kind} for every contact — the shared classifier used by the
    Contacts view, the Mailchimp push, and the nightly sync (constants.contact_kind).
    'real' (mailable) = kind != 'imported'. See constants.CONTACT_KINDS."""
    import constants
    non = set(getattr(constants, "NON_DONATION_TAGS", ()))
    team_emails = {(t.get("email") or "").strip().lower() for t in rows("team")
                   if (t.get("email") or "").strip()}
    donor_cids, donor_acc = set(), set()
    for d in rows("donations"):
        if (d.get("tag_type") or "") in non:
            continue
        if _num(d.get("amount")) <= 0:
            continue
        if d.get("contact_id"):
            donor_cids.add(d["contact_id"])
        for k in ("account_name", "account_id"):
            if d.get(k):
                donor_acc.add(str(d[k]).strip())
    event_cids = {a.get("contact_id") for a in rows("event_attendance") if a.get("contact_id")}
    out = {}
    for c in rows("contacts"):
        cid = c["contact_id"]
        accs = {a.strip() for a in (c.get("account") or "").split(",") if a.strip()}
        is_donor = cid in donor_cids or bool(accs & donor_acc)
        interaction = bool(
            accs or (c.get("organisation") or "").strip() or (c.get("job_title") or "").strip()
            or (c.get("linkedin") or "").strip() or (c.get("owner") or "").strip()
            or (c.get("last_contact_on") or "").strip() or _num(c.get("engagement")) > 0)
        pe = (c.get("primary_email") or "").strip().lower()
        out[cid] = constants.contact_kind(
            is_staff=bool(pe and pe in team_emails),
            is_donor=is_donor,
            attended_event=cid in event_cids,
            has_interaction=interaction,
            raw_import=constants.is_raw_import(c.get("created_by")))
    return out


# Where the current edit came from, stamped on every changelog row. agent_rpc.py sets 'agent' for the
# length of a connector call. A ContextVar, not a global: RPCs run concurrently on worker threads (and
# beside the Discord bot), and asyncio.to_thread copies the context, so each call sees its own value.
CHANGE_SOURCE: contextvars.ContextVar[str] = contextvars.ContextVar("change_source", default="web")


_HAS_SOURCE: dict = {}   # DB path -> changelog.source exists (only True is cached)


def log_change(table: str, row_id: str, action: str, user: str, changes: list[dict] | None = None) -> None:
    """Append edit-log rows: one per changed field (or a single action row).

    `source` is written only once the column exists. A script run against a DB that has not been
    migrated yet would otherwise raise here AFTER its own write committed: a change with no log row."""
    ts = now_iso()
    recs = changes or [{"field": "", "old": "", "new": ""}]
    with _conn() as c:
        if not _HAS_SOURCE.get(DB_PATH):
            _HAS_SOURCE[DB_PATH] = any(r[1] == "source" for r in c.execute("PRAGMA table_info(changelog)"))
        src = _HAS_SOURCE[DB_PATH]
        for ch in recs:
            vals = (ts, user, table, str(row_id), action,
                    ch.get("field", ""), str(ch.get("old", "")), str(ch.get("new", "")))
            if src:
                c.execute('INSERT INTO changelog (ts,"user",table_name,row_id,action,field,old,new,source) '
                          'VALUES (?,?,?,?,?,?,?,?,?)', vals + (CHANGE_SOURCE.get(),))
            else:
                c.execute('INSERT INTO changelog (ts,"user",table_name,row_id,action,field,old,new) '
                          'VALUES (?,?,?,?,?,?,?,?)', vals)


# back-compat: simple action log
def log(table: str, row_id: str, action: str, detail: str, user: str) -> None:
    log_change(table, row_id, action, user, [{"field": "", "old": "", "new": detail}])


# ---------------------------------------------------------------------------
# account_tasks (L4) two-way sync
#
# account_tasks.parquet is written nightly by the pipeline's reconcile step and
# imported into SQLite by refresh_derived. A web status change must (a) reflect
# immediately in SQLite and (b) be written back to the GCS parquet so the next
# reconcile sees the close as authoritative (reconcile never reopens a "done")
# and the next refresh re-imports it instead of clobbering it.
def _account_tasks_writeback(task_id, fields: dict) -> bool:
    """Mirror a web edit into the account_tasks parquet (the source the nightly
    reconcile reads). Returns True iff the task_id was found and written — a False
    means the edit won't survive the next refresh, which the caller surfaces."""
    import datastore
    import gcs_sync
    p = datastore.path("account_tasks")
    try:
        gcs_sync.pull_file(p)  # authoritative latest (job may have rewritten it)
        if not os.path.exists(p):
            return False
        df = pd.read_parquet(p)
        m = df["task_id"] == task_id
        if not m.any():
            return False
        for k, v in fields.items():
            df.loc[m, k] = v
        df.to_parquet(p, index=False)
        gcs_sync.push_file(p)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[webdb] account_tasks writeback failed: {type(e).__name__}: {e}")
        return False


def account_task_set_status(task_id, status: str, user: str) -> dict:
    """Close/reopen an L4 task in SQLite + the parquet. Returns where it landed
    ({sqlite: rows, parquet: bool}) so the RPC can warn when nothing matched."""
    now = now_iso()
    sqlite_n = 0
    if has_table("account_tasks"):
        sqlite_n = update_fields("account_tasks", "task_id", task_id, {"status": status, "updated_at": now})
    log("account_tasks", str(task_id), "status", status, user)
    parquet_ok = _account_tasks_writeback(task_id, {"status": status, "updated_at": now})
    return {"sqlite": sqlite_n, "parquet": parquet_ok}


def account_task_set_owner(task_id, initials: str, user: str) -> dict:
    """Transfer an L4 task to a new owner. Writes both `owner` (effective owner, used
    by the read paths) and `owner_override` (the human choice the reconcile preserves
    instead of re-deriving from the account PoC). Returns where it landed."""
    now = now_iso()
    fields = {"owner": initials, "owner_override": initials, "updated_at": now}
    sqlite_n = 0
    if has_table("account_tasks"):
        ensure_columns("account_tasks", ["owner_override"])
        sqlite_n = update_fields("account_tasks", "task_id", task_id, fields)
    log("account_tasks", str(task_id), "owner", initials, user)
    parquet_ok = _account_tasks_writeback(task_id, fields)
    return {"sqlite": sqlite_n, "parquet": parquet_ok}


# ---------------------------------------------------------------------------
# canonical → pipeline parquet export
#
# The CRM SQLite is the source of truth for accounts/contacts/grants. The
# nightly pipeline (matching, timeline, reconcile, enrich, digests) reads
# accounts.parquet / contacts.parquet. This is the inverse of build_sheet_views:
# it projects the canonical master tables into the pipeline's schema so a donor
# created/edited in the web app is visible to the pipeline. Grant rollups
# (committed_status, n_grants, FY totals, cost_centres) are re-derived from the
# canonical grants table — grants link to accounts by name (resolved here).
# Replaces the retired CSV build (build_model.run_build_crm).
ACCOUNT_PARQUET_COLS = [
    "account_id", "account_name", "account_type", "source", "fr_poc_initials",
    "new_fr_poc", "board_poc", "committed_status", "fc_nfc", "engagement_level",
    "grant_codes", "n_grants", "total_grant_approved_fy26",
    "total_grant_approved_fy27", "cost_centres", "created_at", "domain", "legal_name",
    "n_committed_grants",
]
CONTACT_PARQUET_COLS = [
    "contact_id", "account_id", "first_name", "last_name", "full_name",
    "primary_email", "other_emails", "organisation", "job_title", "city_region",
    "state", "country", "primary_avanti_contact", "legal_entity", "priority",
    "tags", "linkedin", "introduced_by", "next_steps", "notes", "asks",
    "donations_2024", "donations_2025", "donations_2026",
    "total_donations_till_date", "created_at", "collaborator",
]


def _to_num(v) -> float:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return 0.0
    s = str(v).replace(",", "").strip()
    if s in ("", "-", "–"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def _active(df: pd.DataFrame) -> pd.DataFrame:
    """Drop archived rows (archived is NULL/0/'' = active)."""
    if "archived" not in df.columns:
        return df
    a = df["archived"]
    return df[a.isna() | a.isin([0, "0", "", "false", "False"])].copy()


def _name_resolver(accounts: pd.DataFrame):
    """Return f(label)->account_id: exact normalized match, then distinctive
    substring (≥4 chars), matching the pipeline's own name-token logic."""
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s or "").lower())
    by_norm = {norm(n): i for i, n in zip(accounts["account_id"], accounts["account_name"])}

    def resolve(label: str):
        n = norm(label)
        if not n:
            return None
        if n in by_norm:
            return by_norm[n]
        for an, aid in by_norm.items():
            if an and len(an) >= 4 and (an in n or n in an):
                return aid
        return None

    return resolve


def export_canonical_to_parquet(push: bool = False) -> dict:
    """Project canonical accounts+contacts (+grant rollups) → pipeline parquet.

    The pipeline's single source for accounts/contacts. Idempotent. Pass
    push=True on the web VM to ship the result to GCS for the next pipeline run.
    """
    ensure_schema()
    with _conn() as c:
        acc = pd.read_sql("SELECT * FROM accounts", c)
        grn = pd.read_sql("SELECT * FROM grants", c)
        con = pd.read_sql("SELECT * FROM contacts", c)
    acc, grn, con = _active(acc), _active(grn), _active(con)
    resolve = _name_resolver(acc)

    # --- grant rollups per account_id ---
    import grant_funnel                    # late: grant_funnel imports list_admin, which imports webdb
    _fz = grant_funnel.funnel()
    roll: dict[str, dict] = {}
    for _, g in grn.iterrows():
        aid = resolve(g.get("account"))
        if not aid:
            continue
        r = roll.setdefault(aid, {"codes": [], "n": 0, "fy26": 0.0, "fy27": 0.0,
                                  "ccs": set(), "committed": False, "n_committed": 0})
        r["codes"].append(str(g.get("grant_id") or ""))
        r["n"] += 1
        r["fy26"] += _to_num(g.get("fy26_amount"))
        r["fy27"] += _to_num(g.get("fy27_amount"))
        cc = str(g.get("cost_centre") or "").strip()
        if cc:
            r["ccs"].add(cc)
        if str(g.get("status") or "").strip().lower() == "approved":
            r["committed"] = True
        # Committed as grant_funnel.bucket() says (Approved, Signed, or an admin-added committed
        # status). Separate from `committed_status` above, which predates Signed and counts
        # Approved only; the pipeline's concerns step needs the real set.
        if grant_funnel.is_committed(g.get("status"), _fz):
            r["n_committed"] += 1

    def _s(v):
        return None if v is None or (isinstance(v, float) and pd.isna(v)) else (str(v).strip() or None)

    arows = []
    for _, a in acc.iterrows():
        aid = a["account_id"]
        r = roll.get(aid)
        arows.append({
            "account_id": aid,
            "account_name": _s(a.get("account_name")),
            "account_type": _s(a.get("type")),
            "source": "crm",
            "fr_poc_initials": _s(a.get("fr_poc")),
            "new_fr_poc": _s(a.get("fr_poc")),
            "board_poc": _s(a.get("board_poc")),
            "committed_status": ("Committed" if r and r["committed"] else "Uncommitted") if r else None,
            "fc_nfc": _s(a.get("fc_nfc")),
            "engagement_level": _s(a.get("engagement_level")),
            "grant_codes": ",".join(r["codes"]) if r else "",
            "n_grants": r["n"] if r else 0,
            "total_grant_approved_fy26": r["fy26"] if r else 0.0,
            "total_grant_approved_fy27": r["fy27"] if r else 0.0,
            "cost_centres": ",".join(sorted(r["ccs"])) if r else "",
            "created_at": _s(a.get("created_at")),
            "domain": _s(a.get("domain")),
            "legal_name": _s(a.get("legal_name")),
            "n_committed_grants": r["n_committed"] if r else 0,
        })
    accounts_out = pd.DataFrame(arows, columns=ACCOUNT_PARQUET_COLS)

    crows = []
    for _, ct in con.iterrows():
        # contacts.account is a comma-separated name list; link to the first
        # name that resolves to a live account (blank = unlinked, account_id NULL).
        aid = None
        for part in str(ct.get("account") or "").split(","):
            aid = resolve(part)
            if aid:
                break
        full = _s(ct.get("full_name")) or ""
        parts = full.split()
        crows.append({
            "contact_id": ct.get("contact_id"),
            "account_id": aid,
            "first_name": parts[0] if parts else (full or None),
            "last_name": " ".join(parts[1:]) if len(parts) > 1 else None,
            "full_name": full or None,
            "primary_email": _s(ct.get("primary_email")),
            "other_emails": _s(ct.get("other_emails")),
            "organisation": _s(ct.get("organisation")),
            "job_title": _s(ct.get("job_title")),
            # Structured location from the geoname_id (falls back to the legacy free-text
            # `location` for a contact not yet backfilled). Fills the reserved state/country cols.
            "city_region": _s(gazetteer.display(ct.get("geoname_id")) or ct.get("location")),
            "state": _s(gazetteer.by_id(ct.get("geoname_id")).get("admin1")) if ct.get("geoname_id") else None,
            "country": _s(gazetteer.by_id(ct.get("geoname_id")).get("country_name")) if ct.get("geoname_id") else None,
            "primary_avanti_contact": _s(ct.get("owner")),
            "legal_entity": None,
            "priority": _s(ct.get("priority")),
            "tags": None,
            "linkedin": _s(ct.get("linkedin")),
            "introduced_by": _s(ct.get("introduced_by")),
            "next_steps": _s(ct.get("next_steps")),
            "notes": _s(ct.get("notes")),
            "asks": None,
            "donations_2024": 0.0,
            "donations_2025": 0.0,
            "donations_2026": 0.0,
            "total_donations_till_date": 0.0,
            "created_at": _s(ct.get("created_at")),
            # "1" = works with us, not a donor (e.g. a consultancy partner). Read off-app by the inbox triage
            # sweep (an inbox-rules script outside this repo) so collaborators don't get the Donor label.
            "collaborator": "1" if str(ct.get("collaborator") or "") == "1" else "",
        })
    contacts_out = pd.DataFrame(crows, columns=CONTACT_PARQUET_COLS)

    datastore.write(accounts_out, "accounts")
    datastore.write(contacts_out, "contacts")
    print(f"[webdb] export_canonical → accounts.parquet ({len(accounts_out)}) · "
          f"contacts.parquet ({len(contacts_out)}, {contacts_out['account_id'].notna().sum()} linked)")

    if push:
        try:
            import gcs_sync
            gcs_sync.push_file(datastore.path("accounts"))
            gcs_sync.push_file(datastore.path("contacts"))
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] export push failed: {type(e).__name__}: {e}")
    n_team = export_team_to_parquet(push=push)   # keep the durable roster snapshot current
    n_mail = export_mailing_to_parquet(push=push)   # durable mailing-list snapshot
    return {"accounts": len(accounts_out), "contacts": len(contacts_out),
            "team": n_team, "mailing": n_mail}


def export_team_to_parquet(push: bool = False) -> int:
    """Snapshot the live team roster → team.parquet (+ GCS) so it survives a full DB
    reseed. `_seed_team` restores from this — the CURRENT roster, including members
    added in-app via the Team page — in preference to the static `sheet_team` seed
    (which only carried the original list, so in-app adds were lost on a rebuild).
    Never overwrites the snapshot with an empty roster."""
    ensure_schema()
    try:
        with _conn() as c:
            t = pd.read_sql("SELECT * FROM team", c)
    except Exception as e:  # noqa: BLE001
        # Skip this snapshot cycle on a read error — but log: a persistent failure
        # silently stops the durable roster snapshot (the team-roster-durability gap).
        print(f"[team-snapshot] read failed, skipping: {type(e).__name__}: {e}")
        return 0
    if t.empty:
        return 0
    datastore.write(t, "team")
    if push:
        try:
            import gcs_sync
            gcs_sync.push_file(datastore.path("team"))
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] team export push failed: {type(e).__name__}: {e}")
    return len(t)


def export_donor_files_to_parquet(push: bool = False) -> int:
    """Snapshot the live donor_files table → donor_files.parquet (+ GCS) so the
    human classification edits (grant_id/fy/file_type/review_status/tag/notes)
    survive a full DB reseed. `_seed_donor_files` restores from this. Never
    overwrites the snapshot with an empty table (same guard as team)."""
    ensure_schema()
    try:
        with _conn() as c:
            t = pd.read_sql("SELECT * FROM donor_files", c)
    except Exception as e:  # noqa: BLE001
        print(f"[donor-files-snapshot] read failed, skipping: {type(e).__name__}: {e}")
        return 0
    if t.empty:
        return 0
    # Write the parquet FILE directly — never datastore.write. Under the sqlite backend a
    # datastore.write is a to_sql(replace) at AVANTI_SQLITE_PATH, and donor_files is a
    # protected table, so on prod (dest == the live canonical DB) it raises the H1 guard
    # instead of snapshotting. The caller had already written its rows, so the RPC failed
    # *after* doing its work and the durable snapshot silently fell behind: on 2026-07-31
    # one donor's reclassify + duplicate marking landed in SQLite while the parquet still
    # held the pre-run types, which a full reseed would have restored.
    import pathlib
    dest = pathlib.Path(datastore.path("donor_files"))   # datastore.path returns a str
    dest.parent.mkdir(parents=True, exist_ok=True)
    t.to_parquet(dest, index=False)
    if push:
        try:
            import gcs_sync
            gcs_sync.push_file(datastore.path("donor_files"))
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] donor_files export push failed: {type(e).__name__}: {e}")
    return len(t)


def _seed_donor_files():
    # Only ever seeds an EMPTY donor_files (fresh/rebuilt DB or first deploy of the
    # feature). Restores the durable snapshot incl. in-app classification edits.
    if rows("donor_files"):
        return
    p = datastore.TABLES_DIR / "donor_files.parquet"
    if not p.exists():
        return
    try:
        t = pd.read_parquet(p)
    except Exception as e:  # noqa: BLE001
        print(f"[webdb] donor_files.parquet restore failed: {type(e).__name__}: {e}")
        return
    if t.empty:
        return
    with _conn() as cn:
        cols = [r[1] for r in cn.execute('PRAGMA table_info(donor_files)')]
        for c in cols:
            if c not in t.columns:
                t[c] = ""
        t[cols].fillna("").astype(str).to_sql("donor_files", cn, if_exists="append", index=False)
    print(f"[webdb] seeded donor_files ({len(t)}) from parquet snapshot")


_MAILING_TABLES = ("mailing_lists", "contact_lists")


def export_mailing_to_parquet(push: bool = False) -> dict:
    """Snapshot the mailing-list catalog + memberships → parquet (+ GCS) so they
    survive a full DB reseed. Writes the parquet FILE directly (not datastore.write)
    because the web runs the sqlite backend with dest==canonical, where a
    datastore.write of a human-owned table trips the H1 anti-clobber guard — the
    snapshot must be a parquet regardless of backend. Never overwrites with empty."""
    ensure_schema()
    out: dict[str, int] = {}
    for name in _MAILING_TABLES:
        try:
            with _conn() as c:
                t = pd.read_sql(f"SELECT * FROM {name}", c)
        except Exception as e:  # noqa: BLE001
            print(f"[mailing-snapshot] read {name} failed, skipping: {type(e).__name__}: {e}")
            continue
        if t.empty:
            continue
        p = datastore.path(name)   # …/data/tables/<name>.parquet
        os.makedirs(os.path.dirname(p), exist_ok=True)
        t.to_parquet(p, index=False)
        out[name] = len(t)
        if push:
            try:
                import gcs_sync
                gcs_sync.push_file(p)
            except Exception as e:  # noqa: BLE001
                print(f"[webdb] {name} export push failed: {type(e).__name__}: {e}")
    return out


def _seed_mailing():
    """Restore the mailing catalog + memberships from their parquet snapshots on a
    fresh/rebuilt DB. Only ever seeds an EMPTY table (never clobbers live edits)."""
    for name in _MAILING_TABLES:
        if rows(name):
            continue
        p = datastore.TABLES_DIR / f"{name}.parquet"
        if not p.exists():
            continue
        try:
            t = pd.read_parquet(p)
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] {name}.parquet restore failed: {type(e).__name__}: {e}")
            continue
        if t.empty:
            continue
        with _conn() as cn:
            cols = [r[1] for r in cn.execute(f"PRAGMA table_info({name})")]
            for c in cols:
                if c not in t.columns:
                    t[c] = ""
            t[cols].fillna("").astype(str).to_sql(name, cn, if_exists="append", index=False)
        print(f"[webdb] seeded {name} ({len(t)}) from parquet snapshot")


def _import_derived(conn, only=None) -> dict:
    """to_sql the genuinely-derived parquet tables into SQLite (not canonical/human).

    `only`: import just these tables (the ones refresh_derived actually re-downloaded), plus
    any derived table SQLite doesn't have yet. None = all of them. Each table commits on its
    own, so the write lock is released between tables: one transaction across ~30 imports
    held every other writer (a Skip, a tag, a save) waiting for the whole refresh."""
    out: dict[str, int] = {}
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for p in sorted(datastore.TABLES_DIR.glob("*.parquet")):
        name = p.stem
        if name in _SKIP_SQL or name in CANONICAL or name in _RETIRED_TABLES:
            continue
        if only is not None and name not in only and name in have:
            continue
        try:
            df = pd.read_parquet(p)
            df.to_sql(name, conn, if_exists="replace", index=False)
            conn.commit()
            out[name] = len(df)
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] import skip {name}: {type(e).__name__}: {e}")
    return out


def _migrate_canonical():
    """One-time migration: a pre-canonical master table (imported in the old
    derived schema, no created_by column) is dropped so ensure_schema +
    _seed_canonical rebuild it as the web-owned table. Human tables untouched.
    Idempotent — once migrated (has created_by) it's left alone, preserving
    web edits."""
    with _conn() as c:
        for t in CANONICAL:
            if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone():
                continue
            cols = [r[1] for r in c.execute(f'PRAGMA table_info("{t}")').fetchall()]
            if "created_by" not in cols:
                c.execute(f'DROP TABLE "{t}"')
                print(f"[webdb] migrate: dropped pre-canonical {t} (will reseed from sheet_*)")


def _seed_canonical():
    """Populate canonical master tables from the sheet_* web-schema parquet,
    once (only while a table is empty)."""
    for canon, (src, cols) in _SEED_SRC.items():
        if rows(canon):
            continue
        src_p = datastore.TABLES_DIR / f"{src}.parquet"
        if not src_p.exists():
            continue
        df = pd.read_parquet(src_p)
        for c in cols:
            if c not in df.columns:
                df[c] = ""
        df = df[cols].fillna("").astype(str)
        with _conn() as cn:
            df.to_sql(canon, cn, if_exists="append", index=False)
        print(f"[webdb] seeded canonical {canon} ({len(df)}) from {src}")


def _seed_team():
    # Only ever seeds an EMPTY team (a fresh/rebuilt DB). Prefer the durable live
    # snapshot (team.parquet — the current roster, incl. in-app Team-page adds), so a
    # reseed no longer loses anyone; fall back to the static sheet_team seed.
    if rows("team"):
        return
    p = datastore.TABLES_DIR / "team.parquet"
    if p.exists():
        try:
            t = pd.read_parquet(p)
            if not t.empty:
                cols = [k for k in ("initials", "name", "email", "other_emails",
                                    "discord_id", "department", "role", "active", "board_role",
                                    "agent_write")
                        if k in t.columns]
                with _conn() as c:
                    t[cols].to_sql("team", c, if_exists="append", index=False)
                return
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] team.parquet restore failed, falling back to sheet_team: {type(e).__name__}: {e}")
    if not has_table("sheet_team"):
        return
    with _conn() as c:
        t = pd.read_sql_query('SELECT * FROM "sheet_team"', c)
    for _, r in t.iterrows():
        insert("team", {k: ("" if k not in t.columns or pd.isna(r.get(k)) else str(r.get(k)))
                        for k in ("initials", "name", "email", "other_emails", "discord_id")})


def seed() -> dict:
    """Build crm.sqlite from the local parquet snapshot: import derived tables,
    seed canonical master tables (from sheet_* if empty), seed team."""
    _migrate_canonical()
    ensure_schema()
    # sheet_* are seed sources only — load them transiently for _seed_*.
    for src in ("sheet_team",):
        p = datastore.TABLES_DIR / f"{src}.parquet"
        if p.exists():
            with _conn() as c:
                pd.read_parquet(p).to_sql(src, c, if_exists="replace", index=False)
    with _conn() as c:
        out = _import_derived(c)
    _seed_canonical()
    _seed_team()
    _seed_donor_files()
    _seed_mailing()
    return out


def _table_blob_names(cli, bucket_name: str) -> list[str]:
    """The parquet TABLES directly under data/tables/, as bare names.

    Only the top level. `data/tables/` also holds per-entity subfolders — 52 of the 82 parquet
    blobs there are `data/tables/discord_channels/<channel id>.parquet` — and taking
    os.path.basename() of those flattened them to `<channel id>`, which was then re-requested at
    `data/tables/<channel id>.parquet`. That object cannot exist, so every one was a guaranteed
    404 (with retries) on every refresh: 52 pointless round trips at each startup and again
    daily, logged as "download skip" as if something were wrong with them.
    """
    return list(_table_blobs(cli, bucket_name))


def _table_blobs(cli, bucket_name: str) -> dict:
    """{table name: GCS generation} for the top-level parquet tables (see _table_blob_names)."""
    out = {}
    for b in cli.list_blobs(bucket_name, prefix="data/tables/"):
        rest = b.name[len("data/tables/"):]
        if rest.endswith(".parquet") and "/" not in rest:
            out[rest[:-len(".parquet")]] = getattr(b, "generation", None)
    return out


_GENERATIONS = ".gcs_generations.json"   # in TABLES_DIR: the GCS generation each parquet came from


def refresh_derived(bucket_name: str) -> dict:
    """Re-import the pipeline's *derived* tables from GCS into the live DB, and
    download the accounts/grants/contacts parquet locally (for the web's
    field overlay). Canonical + human tables are never touched.

    Incremental: a table is downloaded and re-imported only when its GCS generation differs
    from the one recorded last time (TABLES_DIR/.gcs_generations.json). It ran on every
    restart and re-imported all ~30 tables whether or not the pipeline had touched them —
    minutes of pandas work inside the web process after each deploy, during which every page
    crawled (Giving took 55 s, Bank Recon 11 s, Nov 2026). Re-downloading an unchanged file
    also bumped its mtime, which threw away the warm overlay cache for nothing."""
    import json as _json
    from google.cloud import storage
    cli = storage.Client()
    bkt = cli.bucket(bucket_name)
    datastore.TABLES_DIR.mkdir(parents=True, exist_ok=True)
    gen_path = datastore.TABLES_DIR / _GENERATIONS
    try:
        seen = _json.loads(gen_path.read_text())
    except (OSError, ValueError):
        seen = {}
    changed = []
    for name, gen in _table_blobs(cli, bucket_name).items():
        local = datastore.TABLES_DIR / f"{name}.parquet"
        if gen is not None and seen.get(name) == gen and local.exists():
            continue
        try:
            bkt.blob(f"data/tables/{name}.parquet").download_to_filename(str(local))
            seen[name] = gen
            changed.append(name)
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] download skip {name}: {type(e).__name__}: {e}")
    gen_path.write_text(_json.dumps(seen))
    with sqlite3.connect(DB_PATH, timeout=60) as c:
        c.execute("PRAGMA busy_timeout=10000")
        out = _import_derived(c, only=set(changed))
    return out


def seed_from_gcs(bucket_name: str) -> dict:
    """Cold start: download the parquet snapshot from GCS then seed()."""
    from google.cloud import storage
    cli = storage.Client()
    bkt = cli.bucket(bucket_name)
    datastore.TABLES_DIR.mkdir(parents=True, exist_ok=True)
    names = [f"{t}.parquet" for t in _table_blob_names(cli, bucket_name)]   # top level only
    n = 0
    for fn in names:
        try:
            bkt.blob(f"data/tables/{fn}").download_to_filename(str(datastore.TABLES_DIR / fn))
            n += 1
        except Exception as e:  # noqa: BLE001
            print(f"[webdb] seed skip {fn}: {type(e).__name__}: {e}")
    print(f"[webdb] pulled {n} parquet tables from gs://{bucket_name}/data/tables/")
    return seed()


if __name__ == "__main__":
    import json
    print(json.dumps(seed(), indent=2))
