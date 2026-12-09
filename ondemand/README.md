# On-demand Google-Sheet readers

**Read-only. Manual. Never scheduled.** Nothing in this package is imported by
[`pipeline.py`](../pipeline.py) or run by Cloud Scheduler / the VM service. The
nightly job no longer touches Google Sheets at all — it reads the CRM SQLite
master and writes derived parquet to GCS. These scripts exist only to *pull* a
sheet by hand and to preserve knowledge of each sheet's tab/column structure.

> Writes were intentionally removed. We retain the **read** path + structure
> here; any push-back-to-sheets is to be built on demand when a concrete need
> appears — not run on a timer.

## Auth

Same service account as the rest of the repo, but **read-only scope**
(`spreadsheets.readonly`): `GOOGLE_SERVICE_ACCOUNT_JSON` env, else
`service_account.json`. See [`_client.py`](_client.py).

Dumps land in `ondemand/dumps/<tab>.json` (git-ignored).

## Scripts

| Script | Pulls | Notes |
|---|---|---|
| [`read_sheet.py`](read_sheet.py) | any sheet, all tabs or one | generic dumper; defaults to the CRM master sheet, `--dashboard` for the published dashboard |
| [`read_af_usa_budget.py`](read_af_usa_budget.py) | `CY 2026 AF USA` donor/budget tab | header auto-detected at the "Name of the Donor" row; skips Total/Subtotal footers |
| [`read_individuals.py`](read_individuals.py) | `master_contact_list` | accepts `--csv` too |
| [`read_donations_sheet.py`](read_donations_sheet.py) | legacy donations sheet, all tabs | ingest retired (CSV/API canonical); `chase_clue.py` still mines it by hand |

```bash
python -m ondemand.read_sheet                      # CRM sheet, every tab → dumps/
python -m ondemand.read_sheet --dashboard          # published dashboard sheet
python -m ondemand.read_sheet --sheet <id> --tab Accounts
python -m ondemand.read_af_usa_budget
python -m ondemand.read_individuals --sheet <id>
```

## Sheet structure (institutional knowledge)

### CRM master — `AVANTI_CRM_SHEET_ID` (default `1Kd5stK…8cDA`)

Tabs the retired pipeline code read/wrote:

| Tab | Old purpose | Key columns |
|---|---|---|
| `Accounts` | account mirror + derived cols | `account_id`, `summary`, `action_items`, `research`, `last_contact_on`, `contacted_by`, `comm_status` |
| `Contacts` | contact mirror + derived cols | `contact_id`, `summary`, `last_contact_on`, `contacted_by`, `comm_status` |
| `Grants` | grant mirror | `grant_id`, `summary` |
| `Activity` | per-entity activity feed | `entity_type`, `entity_id`, `ts`, `source`, `direction`, `who`, `subject`, `snippet` |
| `Research` | Gemini CSR/giving research | research columns + `summary` pushed onto Accounts |
| `Todos` | auto-todo mirror | `todo_id`, `type`, `entity_type`, `entity_id`, `entity_name`, `owner`, `text`, `ask`, `age_days`, `source_thread`, `status` |
| `TodoActions` | team dismissals (sheet → pipeline) | `todo_id`, `action` (`dismiss`), `processed` |
| `Instructions` | free-form team instructions (sheet → pipeline) | `instruction_id`, `text`, `user`, `status` (`pending`/`done`), `outcome` |
| `Donor_Profile` | appended account notes | `account_id`, note text |
| `Contact_Profile` | appended contact notes | `contact_id`, note text |

> `TodoActions` and `Instructions` are now handled natively by the web app
> (SQLite): `server.dismissTodo`, `server.addInstruction`,
> `server._apply_instruction_sqlite`. The sheet tabs are legacy input paths.

### Published dashboard — `AVANTI_DASHBOARD_SHEET_ID`

One tab per table, mirrored read-only from parquet by the old
`notify.run_sheets_publish`: `Account Brief`, `Accounts`, `Contacts`, `Grants`,
`Matched Emails`, `Reminders` (open `account_tasks`), `Open Questions`.

### AF USA budget — `AVANTI_BUDGET_SHEET_ID`, tab `CY 2026 AF USA`

See [`read_af_usa_budget.py`](read_af_usa_budget.py) docstring for the columns.

### Individuals — `master_contact_list`

See [`read_individuals.py`](read_individuals.py) docstring for the columns.
