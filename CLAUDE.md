# Avanti CRM — read this first (every new session)

A donor-pipeline CRM for nonprofit fundraising, built and run by Avanti Fellows. FastAPI `server.py` + a single-page
`apps_script/Preview.html`, backed by SQLite (`crm.sqlite`). The team owns the donor records;
a nightly job derives activity around them.

## PUBLIC REPO: NO PII, EVER

This repository is public under the MIT license. Nothing that identifies a donor, contact,
staff member or funder may enter it: not in code, tests, comments, docs, commit messages or
data files. That covers names, email addresses, phone numbers, PAN/Aadhaar/bank details, ids that
spell a name (`ACC-<DONORNAME>`), real grant codes and amounts tied to a funder, server IPs, and
any data file. Git history is forever: a leaked line cannot be taken back by a later commit.

- **Where Avanti's own data goes instead.** Records live in the CRM database. Configuration that
  names real people or funders (bank domains, funder-type fixes, donor Drive folders, receipt
  CC lists, admin and deployer emails) is **org config**: JSON in `app_config` under `org:<key>`,
  read with `org_config.get(key, default)`. It is seeded on boot from
  `gs://$AVANTI_GCS_BUCKET/config/org_config.json` (`org_config.py --reload` to overwrite). Large
  or raw files go to the deployment's bucket with a manifest, never into git. Images that show
  real data (Learn-page screenshots, students' photos) are served from the bucket too
  (`private_assets.py`, `gs://$AVANTI_GCS_BUCKET/config/assets/`). A
  one-shot data fix that has run on prod is deleted, not kept as history: its record is the
  changelog and the archived copy in GCS.
- **Fake data in tests and examples, always.** People: "Test Donor", "Asha Example", "Ravi Test".
  Organisations: "Example Foundation", "Acme Trust", "Sample Corp". Emails: `@example.com/.org`,
  `*.test`. Indian phones `90000 xxxxx`, US phones `555`. Ids: `ACC-EXAMPLE`, `C-TEST01`, grant codes
  `EXF-ORG`. Tests that need org config use `org_config.override(key=fake_value)`; conftest
  sets `owner_admins=[USER]` with a fake `USER`. Never copy a row from the database into a test.
- **The gate.** `scripts/pii_scan.py` (secrets, emails, phones, PAN, Aadhaar, IFSC, bank accounts,
  public IPs, data files, files over 1 MB, and the names and addresses of real CRM records from a
  private local list) runs:
  - in the pre-commit hook `.githooks/pre-commit`, run through a global delegating hook. Put this
    in `~/.config/git/hooks/pre-commit` (executable), beside the ship-gate `pre-push`:
    `top=$(git rev-parse --show-toplevel) && [ -x "$top/.githooks/pre-commit" ] && exec "$top/.githooks/pre-commit"`.
    Never `git config core.hooksPath .githooks` in a clone: it replaces the global path and
    silently drops the ship gate.
  - and in CI on every PR: `.github/workflows/privacy.yml` (the scan on the tree and on every
    commit in the PR, plus gitleaks) beside `test.yml`. CI has no name list, so it runs every
    rule except the name rule.

  Build the local name list once per machine with
  `python3 scripts/pii_scan.py --refresh-names <path to a CRM snapshot>`. It is written to
  `~/.config/avanti-crm/pii_names.txt` and never committed. A finding is fixed with fake data.
  `.pii-scan-allow` is only for shared role mailboxes, system senders and public organisation
  identifiers, and every line needs a reason.

## Read these, in order
1. **[README.md](README.md)** — what it is, how to run it locally, the one big idea (the web app's
   SQLite database is the source of truth).
2. **[docs/MODULES.md](docs/MODULES.md)** — accounts, contacts, grants, donor renewals, champions,
   dossier, recon, the lifecycle (a *derived* funnel on `accounts.stage`: Contact → Cultivation →
   Pipeline → Committed=Donor → Lapsed).
3. **[docs/DESIGN.md](docs/DESIGN.md)** — the UI: three-area toolbar (search · Filters popover ·
   chips), inline edit, the config-driven bulk-actions module, the detail-page pattern
   (account + grant), the shared relationship-list spine.
4. **[docs/DAILY_FLOW.md](docs/DAILY_FLOW.md)** — what the nightly pipeline does end to end.
5. **[CONTRIBUTING.md](CONTRIBUTING.md)** and **[SECURITY.md](SECURITY.md)**.

## How it's wired
- **One VM runs everything:** the web app (uvicorn `server:app` behind systemd), the nightly pipeline
  (cron) and the Discord bot. DB = `/data/crm.sqlite`, Litestream-replicated to the bucket.
- **Deploy:** `./deploy.sh` rsyncs the code to the VM, backs up `/data`, restarts the service and
  health-gates `/healthz` (rolling back the code, not the DB, on a failed probe). Deploy only a clean
  checkout of merged `main`. A staging instance on the same VM (`./deploy-staging.sh`, port 8081,
  `AVANTI_ENV=staging`, `staging-crm.avantifellows.org`) comes first. It has the same sign-in as prod
  and can only read from outside: a new HTTP library must go through `staging.guard_outbound()`. Offline: `./run_local.sh` / `./run_local_pipeline.sh` with
  `AVANTI_FAKE_LLM=1 AVANTI_FAKE_DRIVE=1`. See [docs/STAGING-STRATEGY.md](docs/STAGING-STRATEGY.md).
- **DB layer:** `webdb.py` — `HUMAN_DDL` + `_COLUMN_MIGRATIONS` (non-destructive ALTERs on startup).
  `_rows(table)` reads SQLite (human tables) or parquet (derived tables). Startup migrations re-run
  every time any job imports `server`, so they must be idempotent and upgrade-only.
- **Frontend ↔ backend:** the SPA calls `run('method',[args],cb)` → `POST /api/rpc` → the `RPC = {…}`
  registry at the bottom of `server.py`. RPC methods take `user` as the first arg (auto-injected).
- **Derived data** (todos, activity, account briefs, channel summaries, emails) is parquet from the
  nightly pipeline; **canonical records** (accounts, contacts, grants) live in SQLite.
- **List views** mostly run through one declarative engine, `_renderListView(cfg)` in `Preview.html`;
  see [docs/DESIGN.md](docs/DESIGN.md). **Tests** that need the parquet-derived layers use the
  `crm_full` fixture in `tests/conftest.py`.
- **A new feature ships its Learn page** (`docs/help/`), a `whats-new` entry and a `docs/MODULES.md`
  section, so the team (and Claude reading them) can find out how it works.

## Hard rules
- **Write data through the API, not raw SQL.** Create/edit via the `saveRecord` RPC (the path the web
  form uses): it applies SCHEMA defaults, enum validation, types and change-logging. Raw
  `webdb.insert` invents values that don't match app conventions (`archived=0` stored as `"0"` is
  **truthy in JS** and hid 51 accounts once). If you must write raw, mirror `saveRecord` defaults
  exactly (blank strings, not `0`) and back up first.
- **`saveRecord` on EDIT is full-record, not a merge.** It re-applies SCHEMA defaults to every field,
  so a *partial* `values` dict **blanks the fields you omit**. Send the complete field set.
- **Loaders that write the DB are upsert-only — never delete canonical rows.** Diff counts before and
  after against a backup.
- **Boolean/flag columns are TEXT.** Only `"1"` means true; write `""` for false, never `0`/`"0"`.
  Filter archived rows with `IFNULL(archived,'') = ''`, never `= 0`.
- **Don't re-derive a number the code already computes — call the function that owns it:** deposit
  balancing → `webdb.auto_fee_adjustments()` (fee platforms reconcile on `net_amount`); what counts as
  giving → `server._is_giving()` / `constants.NON_DONATION_TAGS`; a grant's funnel position →
  `server._grant_phase()`; a grant's fundraising owner → `server._grant_fr_poc()`. Run
  `./finance_check.py` before reporting any deposit/reconciliation anomaly.
- **`server.py` may only shrink.** New RPCs and features go in new modules; any file past ~2,000
  lines, new code goes in a new file.
- **Errors are loud.** No bare `except` that swallows a real error; no HTTP 200 on failure.
- Commit only when asked; end commit messages with the Co-Authored-By trailer.

## Maintainer's internal notes
Prod coordinates, the ship discipline, people and the internal docs are not in this repo. On the
maintainer's machine they are imported here:

@~/.claude/avanti-crm-internal.md
