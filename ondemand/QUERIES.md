# Queries the team can answer

What the data behind the (now read-only) Google Sheets can answer — and where it
lives now. The nightly job writes the **CRM SQLite** (`crm.sqlite`, source of
truth) and the **derived parquet** in GCS; the old Sheet tabs were just mirrors.
Pull a tab on demand with `ondemand/` when you want the raw grid; otherwise these
questions are answered live in the web CRM.

Use this list to decide which **writes** are worth rebuilding on the fly: a write
back to a sheet only earns its keep if it answers a question here that the web app
can't already show.

Legend — **Source** column:
`CRM` = live web app (SQLite). `parquet` = nightly-derived table. `sheet:<tab>` =
pull via `python -m ondemand.read_sheet --tab <tab>` (CRM master) or the dedicated
reader.

---

## Donors, grants & money

| Question | Source |
|---|---|
| Who are our donors/prospects, by type (Org / Individual / AF USA)? | CRM `accounts` |
| What grants are committed vs in proposal, and for how much (FY26/FY27)? | CRM `grants` |
| Total committed this FY by entity (AF India / AF USA)? | parquet `grants` / finance tables |
| Which AF USA donors are committed vs likelihood High/Med/Low? | `read_af_usa_budget` (`CY 2026 AF USA`) |
| Per-account next steps and one-line grant status? | CRM `accounts.next_steps`, derived `grants.summary` |
| Which individual donors have given > 0 to date, and how much total? | sheet:individuals (`Total Donations Till Date`) → CRM |

## Relationship health & engagement

| Question | Source |
|---|---|
| When were we last in contact with an account / contact, and by whom? | parquet `accounts`/`contacts` (`last_contact_on`, `contacted_by`) |
| Which relationships are Active / Warm / Cold / Dormant? | parquet (`comm_status`: ≤14d / ≤45d / ≤120d / older) |
| Which active accounts have a fresh AI relationship summary + suggested actions? | parquet `accounts.summary` / `action_items` |
| Engagement score + tier per account/contact? | CRM `engagement`, `engagement_tier` |
| Who are our champions / board-advisory intros? | CRM `champion`, `champion_override` |

## Activity & comms

| Question | Source |
|---|---|
| Last ~10 emails for a given account or contact (in/out, who, subject)? | parquet `activity` (feed) |
| Which emails matched which donor accounts? | parquet `emails` (matched ids) |
| What CSR / giving / philanthropy intel do we have on an org? | parquet `research` (Gemini) |
| Candidate contact emails surfaced from comms but not yet tagged? | parquet `research.comms_emails`, discoveries |

## To-dos, questions & triage

| Question | Source |
|---|---|
| What "awaiting reply" to-dos are open, and the specific ask? | parquet `todos` |
| Which to-dos has the team dismissed (won't resurface)? | CRM `dismissTodo` → `todo_dismissals.json` |
| What's unresolved and needs a human (unplaceable email, new Discord channel)? | parquet `open_questions` |
| Brand-new accounts/contacts auto-added from activity, awaiting keep/dismiss? | parquet discoveries |
| Free-form instructions a teammate left ("dismiss the Acme reminder")? | CRM `instructions` (applied in SQLite) |

## Individuals & events

| Question | Source |
|---|---|
| Full individual-donor master list (name, email, org, location, POC, priority)? | `read_individuals` (`master_contact_list`) |
| Who was invited to / attended which event (and which entity)? | sheet:individuals (`Events_Invited` / `Events_Attended`) → CRM `events` |
| Notes / next steps / asks captured against an individual? | sheet:individuals (`Notes`, `Next Steps`, `Asks`, `Action status`) |

## Published dashboard (legacy mirror)

The old `AVANTI_DASHBOARD_SHEET_ID` sheet mirrored, one tab each: Account Brief,
Accounts, Contacts, Grants, Matched Emails, Reminders (open tasks), Open
Questions. Every one of these is now a question answered live in the web CRM or
the derived parquet above. Pull the legacy grid with
`python -m ondemand.read_sheet --dashboard` only if you need the old snapshot.

---

### Reading a sheet on demand

```bash
python -m ondemand.read_sheet                       # CRM master, every tab → ondemand/dumps/
python -m ondemand.read_sheet --tab TodoActions     # one legacy tab
python -m ondemand.read_sheet --dashboard           # published dashboard sheet
python -m ondemand.read_af_usa_budget               # CY 2026 AF USA donors
python -m ondemand.read_individuals --sheet <id>    # master_contact_list
```

Read-only. Nothing here runs on a schedule — see [README.md](README.md).
