# Scripts index

Every module, grouped by role, with a one-line purpose. Names link to source. The nightly **pipeline** ([`pipeline.py`](../pipeline.py)) orchestrates most of these as ordered steps; the **web app** ([`server.py`](../server.py)) and **bot** ([`bot.py`](../bot.py)) run continuously. See [../README.md](../README.md) for the overall flow and [LLM_PROMPTS.md](LLM_PROMPTS.md) for every model call.

## Orchestration & data seam
| Module | Purpose |
|--------|---------|
| [`pipeline.py`](../pipeline.py) | Ordered nightly steps (`--list`, `--only`, `--from`); the run order below |
| [`datastore.py`](../datastore.py) | Single read/write seam — `read/write/path/source`; the only file that knows where tables live |
| [`gcs_sync.py`](../gcs_sync.py) | Pull/push state ↔ the GCS bucket |
| [`constants.py`](../constants.py) | Shared sets — fee platforms, noise tags, bank-coverage windows |
| [`llm_utils.py`](../llm_utils.py) | API-key access, fence-stripping, Gemini helper |

## Ingestion (primary sources)
| Module | Purpose |
|--------|---------|
| [`gmail_pull.py`](../gmail_pull.py) | Pull recent Gmail threads (~9 inboxes) → raw JSON |
| [`ingest.py`](../ingest.py) | Pull Discord history (~84 channels) → **L1** per-channel parquet + **L2** channel metadata (no LLM — prose moved to L4 `reconcile`) — **[full doc → the daily ingest flow](scripts/ingest.md)** |
| [`historical_backfill.py`](../historical_backfill.py) | Backfill Gmail month-by-month from a start date |
| [`budget_api.py`](../budget_api.py) | **budget app → CRM**, three feeds. Live since 2026-09-08 (budget-app API key in `AVANTI_BUDGET_READ_TOKEN`, *not* the outbound feed's token): the per-line **projection** (`/api/v1/projection.csv` → `budget_projection`) and the **annual cost-centre budgets** (`/api/v1/cost-centres.csv` → `cost_centre_budgets`), each with the hand-exported `data/sources/` dump as fallback and the source recorded on every ingest. `grant_allocations`: the two Allocated measures derived live (`--allocations-live`); Committed comes from the daily Budget connector pull (`budget_utilisation.py`), the old `--allocations` export retired 18 Dec 2026. CLI: `--probe` checks both live feeds and exits 0 only if both are usable (run it from the VM); `--cost-centres` refreshes the annual budgets; `--csv-only` forces the dump; `--reconcile` lists the grants + donors the budget app is missing. Contract + status: [BUDGET-APP-INTEGRATION.md](BUDGET-APP-INTEGRATION.md). The **outbound** direction is `budget_feed.py`. |

## Ingestion — donor accounts (no sheet imports)
> Donor **accounts and contacts** come from **donations** (`reconcile_only.py` → `webdb.ensure_individual_accounts` mints an Individual account per gift) and the **web app** (the source of truth). The old Google-Sheets donor loaders `import_af_usa.py` / `import_individuals.py` were **deleted 2026-07** — they respawned merged-away duplicates by ignoring web-app merges. For a one-off manual sheet read (no writes), use the [`ondemand/`](../ondemand/) scripts.

## Donations (manual uploads + API pulls)
> Uploaded/pulled through the web app; reconciled against Chase/BoA bank deposits.

| Module | Purpose |
|--------|---------|
| [`donations_ingest.py`](../donations_ingest.py) | Core donations table + dedup + bank-deposit reconciliation helpers |
| [`stripe_api_import.py`](../stripe_api_import.py) | Stripe charges + fee breakdown + ledger-deterministic payout→deposit linking |
| [`razorpay_api_import.py`](../razorpay_api_import.py) | Razorpay (India) donations via API |
| [`chariot_api_import.py`](../chariot_api_import.py) | AF USA DAF / workplace gifts held in Chariot, via API; links them to the Chase transfer |
| [`chase_csv_import.py`](../chase_csv_import.py) · [`chase_pdf_import.py`](../chase_pdf_import.py) | Chase activity CSV / statement PDF (the bank side) |
| [`boa_pdf_import.py`](../boa_pdf_import.py) | Bank of America statement PDFs (pre-2017 era) |
| [`benevity_csv_import.py`](../benevity_csv_import.py) · [`benevity_promote.py`](../benevity_promote.py) | Benevity (USA/India) disbursements |
| [`bonterra_csv_import.py`](../bonterra_csv_import.py) · [`crowdrise_csv_import.py`](../crowdrise_csv_import.py) · [`fidelity_csv_import.py`](../fidelity_csv_import.py) · [`givefreely_csv_import.py`](../givefreely_csv_import.py) | Other platform CSVs |
| [`benevity_promote.py`](../benevity_promote.py) | Promote untagged Benevity donors into accounts + contacts |
| [`chase_clue.py`](../chase_clue.py) | Attribute bank deposits to donors by name tokens / legacy clues |
| [`reconcile_only.py`](../reconcile_only.py) | Nightly reconciler over the donations table (relink to Chase deposits, reclassify noise). Also runs `webdb.ensure_individual_accounts` so **every individual gift gets its own Individual account** (+ contact) — deduped by email/name, excluding staff + sub-₹100 test gifts |

## Source the model (from the CRM)
| Module | Purpose |
|--------|---------|
| [`webdb.export_canonical_to_parquet`](../webdb.py) | **Source of truth → pipeline.** Project canonical CRM `accounts`/`contacts` into the pipeline parquet schema, re-deriving grant rollups from CRM `grants`. Replaces the retired CSV build. |
| [`build_model.py`](../build_model.py) | `run_enrich_accounts` — fill **blank** `legal_name`/`domain` on the CRM-sourced accounts (contacts-derived domain, else one Claude pass; never overwrites CRM values). `run_build_finance` — read-only cashflows + budget_lines from the budget-workbook CSVs. *(The CSV account/contact build — build_crm/af_usa/classification/corrections/patch — and `build_prospects`/`build_sheet_views` were retired in the 2026-06 CRM-source-of-truth cutover.)* |

## Enrich (incl. keyword search across email)
| Module | Purpose |
|--------|---------|
| [`link_profiles.py`](../link_profiles.py) | Match emails → accounts by **domain + name-token + contact-email + domain aliases**; **grow new contacts from email senders** (`run_enrich_contacts_from_emails`, surfaced as discoveries); build donor profiles and the account brief |
| [`enrich_contacts.py`](../enrich_contacts.py) | **Manual, not in the nightly run** — fill a contact's job title + LinkedIn URL via one Gemini web lookup |
| [`research_accounts.py`](../research_accounts.py) | Gemini + web-search CSR/giving research per org (the per-account narrative also lives here + `webdata.run_summaries`) |
| [`enrich_donor_summaries.py`](../enrich_donor_summaries.py) | Nightly (the `donor_enrich` task in the [`nightly` chain](../vm/cron/chains/nightly.sh)) — Profile + Next-steps summaries for donors (mail-grounded) and short summaries for Individuals without giving (`--apply`). Change-aware since 21 Nov 2026: an account is regenerated only when its CRM inputs change or its summary is 30 days old (`donor_summary_state`), and a next step a person typed is never overwritten. Absorbed `summarize_individuals.py` (deleted). |
| [`contact_personal.py`](../contact_personal.py) | Personal/HNI context per contact |
| [`apply_contact_links.py`](../apply_contact_links.py) · [`link_orphan_contacts.py`](../link_orphan_contacts.py) · [`donor_links.py`](../donor_links.py) | Apply durable contact↔account links; link orphans to their institution, or the account on clearer evidence (`email_match.py`) |
| [`channel_links.py`](../channel_links.py) · [`channel_match.py`](../channel_match.py) | Discord channel → account mapping (durable + fuzzy) |

## Timeline & tasks (L3 / L4)
| Module | Purpose |
|--------|---------|
| [`account_events.py`](../account_events.py) | **L3** — unified per-account timeline (Discord + email + notes) → the Activity feed |
| [`reconcile.py`](../reconcile.py) | **L4** — one LLM pass per account over the L3 timeline emits two structured stores: `account_tasks` (the open/done Needs list, tagged Contact + Owner) and `account_updates` (material-developments feed). An update that completes a task auto-closes it (recorded in `closed_by_update`); human/earlier closes are never reopened. Updates feed bounded to 180d |
| [`donor_log.py`](../donor_log.py) | Append-only human/bot note log per account |
| [`open_questions.py`](../open_questions.py) | Open-question store (stable monotonic numbers, dedup, staleness) |

## Web CRM app (VM)
| Module | Purpose |
|--------|---------|
| [`server.py`](../server.py) | FastAPI app + `/api/rpc` registry — donors, contacts, grants, giving/recon, tasks, tagging, **reporting timelines**, activity feed, **institutions** (`getInstitutions`/`getInstitutionFull`, account rollup), **dedup + merge** (`getDuplicate*`, `mergeAccount`/`mergeContact`/`mergeInstitution` — each backs up the DB first), `setArchived`, `setAccountInstitution`. `listDonors` carries period + lifetime giving and contact priority for the Accounts list |
| [`webdb.py`](../webdb.py) | SQLite layer — canonical master tables (accounts/grants/contacts/**institutions**) + derived overlay + donations; `reporting_timelines`; **`ensure_individual_accounts`** — the donor rule (every individual gift → its own Individual account), now also **de-anonymizes** emailed-but-anonymous gifts and **un-absorbs** workplace giving off employer accounts; **`merge_account`/`merge_contact`/`merge_institution`**, **`seed_institutions`** (confidence-tiered auto-map by domain/company); `ensure_schema` + ALTER migrations run at startup |
| [`webdata.py`](../webdata.py) | Web-derived steps — todos, per-entity summaries, free-form instructions, **discoveries** (triage queue of new auto-added accounts/contacts; status-preserving — dismissed/promoted never resurface) |
| [`apps_script/Preview.html`](../apps_script/Preview.html) | The single-page UI (served at `/`) — Accounts, Contacts, Grants, Tasks, **Institutions**, **Duplicates**, Bank Recon, Edit log. Archive (accounts/contacts/grants) + merge + map-to-institution actions |
| [`scripts/apply_sheets_to_crm.py`](../scripts/apply_sheets_to_crm.py) | One-off (Dec 2026): apply a reviewed sheets-to-CRM plan (tasks, reporting rows, new accounts, blank grant fields) through `/api/agent/rpc` over an SSH tunnel, with a reversible JSONL write log. Plan + log in `gs://avantifellows-avanti-crm/local-state/sheets-to-crm-2026-12/` |

## Delivery & feedback loop
| Module | Purpose |
|--------|---------|
| `notify.py` | **Removed (July 2026, PR-D1).** Was the automated-delivery layer (team digest + per-POC DMs + pipeline-failure DM). The CRM makes no scheduled Discord writes; on-demand posting is `server._post_discord_channel`. |
| [`priorities.py`](../priorities.py) | The few top action items (team + per-owner), scored from the SAME CRM task stores the web list uses (`server.getTodos`/`getMyTasks`) + emails awaiting reply + big uncommitted grants. Caps team 8 / person 6; drops items overdue > `STALE_DAYS`. Consumed by `owner_summary.py` (the read-only `morningPreview` RPC) and, later, a configurable on-demand message (PR-D2). |
| [`discord_in.py`](../discord_in.py) | `match_account` (channel → account, for L3) + `_create_account` (new canonical account from web triage). *(The `#fundraising-crm-bot` reply parser was retired.)* |
| [`bot.py`](../bot.py) | Always-on Discord bot: `/donor` `/contact`, capture replies |
| [`ignore_list.py`](../ignore_list.py) | Durable "ignore this channel/email" store |
| [`owner_summary.py`](../owner_summary.py) | Thin renderer over `priorities.person_items()` — one fundraiser's priority action items for their DM (no longer the full portfolio rollup). |

## Drive reorg (one-off migration, June 2026)
> Reorganised the **AF Fundraising & Comms** shared drive: ~7,000 files across ~120 donors relocated zero-loss into a standardised structure keyed to the CRM. ~58 accounts + ~80 grants backfilled; ~250 grant link columns wired. Full story: [DRIVE_REORG.md](DRIVE_REORG.md).

| Module | Purpose |
|--------|---------|
| [`reorg/reorg.py`](../reorg/reorg.py) | Per-donor CLI: `plan` (classify files → manifest CSV) / `apply` (build folder tree + move) / `verify` (zero-loss check) / `wire` (CRM link columns) / `resweep` (2nd pass, reads file content). [Operational guide](../reorg/README.md) |
| [`reorg/full_drive_reorg.py`](../reorg/full_drive_reorg.py) | Top-level 8-folder restructure + awards/partnerships routing |
| [`reorg/batch_confirmed.py`](../reorg/batch_confirmed.py) · [`build_linkfill.py`](../reorg/build_linkfill.py) | Batch helpers — loop plan/apply/verify over confirmed donors; build link-fill args |
| `reorg/vm_*.py` (22 scripts, archived Dec 2026 to `gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/reorg/`) | One-off prod writes: account/grant backfill, link fills, corrections. Run on the VM via SSH + `webdb`. Idempotent. Historical artifacts — not meant to be re-run. [Prod-write patterns](../reorg/PROD-CHANGES-HANDOFF.md) |

## Infrastructure & maintenance
| Module | Purpose |
|--------|---------|
| [`cleanup.py`](../cleanup.py) | Retention of raw pulls, on the VM **and in GCS**: Gmail dumps 90 days after their newest message, Discord raw 30 days (also clears leftover `data/snapshots/`). `--dry-run` lists what would go |
| [`search.py`](../search.py) | Fuzzy search over accounts + contacts |
| [`backup_db_to_drive.py`](../backup_db_to_drive.py) | Back up the web SQLite to Drive |
| [`authorize_me.py`](../authorize_me.py) | Per-user mail OAuth |

---

## Nightly pipeline order
The steps `pipeline.py` runs (00:30 UTC daily), abbreviated:

```
0a  GCS pull
1   Gmail pull          2  Discord pull (L1)
3   Source accounts+contacts FROM CRM (webdb export)    3d  Finance (read-only)
6   Enrich blank legal_name/domain
7   Match emails → accounts     7a  Grow contacts from email (→ discoveries)
7e2 Build account-event timeline (L3)   7f  Reconcile donor tasks (L4)
8   Account brief               8b  Per-account Gemini summaries
8c1 Build discoveries   8a  Detect → web triage tasks
8b'/8c'/8d  Discord updates digest + finance + per-POC DMs
9   GCS push            9b  Trigger web refresh
```

> **Accounts/contacts/grants are CRM-owned** — sourced (not built) by the pipeline. The CSV build and the Discord reply-loop steps were retired in the 2026-06 cutover.
