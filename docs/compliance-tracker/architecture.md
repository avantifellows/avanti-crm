# Compliance Tracker — architecture

## Data
One compliance item = one `reporting_timelines` row (`webdb.py` HUMAN_DDL):
`reporting_id, series_id, grant_id, account_id, report_type, report_format, deadline,
status (open|done — `compliance.check_status`; older rows may hold `dismissed`, read as closed), done_on, needs_program, needs_finance, created_by, created_at`.

Added (via `_COLUMN_MIGRATIONS`, not just HUMAN_DDL): `proof_link`, `submitted_on`,
`proof_note` — proof of submission (decision D6).

Derived at read time, never stored:
- **frequency** — `one-off` when no `series_id`; else from the month gap between the
  series' deadlines (1 monthly, 3 quarterly, 6 half-yearly, 12 annual).
- **occurrence** — "n of N" within the series.
- **state** — done / dismissed from `status`; else overdue (deadline < today), due soon
  (≤ 14 days, same lead as Tasks `REPORTING_LEAD_DAYS`), open.
- **owner** — the donor's FR owner: account `fr_poc` (grant rows via `server._grant_fr_poc`).
  Read-only on the tracker (decision D7).

## Components
```
Preview.html  renderComplianceTracker()  ── _renderListView(cfg)
     │  run('getComplianceTracker')            tabs · filters · groupBy month · selection · CSV
     ▼
server.py RPC registry (one line)
     ▼
compliance.getComplianceTracker(user, include_done)
     reads: reporting_timelines, grants, accounts, team
     ▼
writes reuse existing RPCs: setReportingStatus · updateReporting · setReportingInputs
```

Scope of rows: grants with status Approved/Signed, plus any grant with open rows whose
status is Grant Complete / Ended (final UC/audit), plus account-level rows (shown once,
flagged `account_level`).

## UI
- Nav: Compliance → **Compliance Tracker** (beside Agreements).
- Tabs: Overdue · Due soon · This month · This quarter · Upcoming · Done · All.
- Filters: donor, grant, entity, type, frequency, owner (FR), needs input,
  due month, due date range, account-level only.
- Group by due month. Row click → grant page. Mark done per row (no bulk: each item needs its own proof).
- Agreements' "Next report" cell links here filtered to that grant.

## Failure scenarios
- Row whose grant no longer exists, or is archived → left out (nothing is owed on a binned
  grant). Account-level row on an archived account → left out.
- Unparseable deadline → state "no date", sorted last.
- Donor has no FR owner → shown as "No owner", filterable.

## Later phases
- v2: due-date generator. The grant cadence fields are stale (sheet sync removed July 2026), so
  the source must be decided first: a cadence entered on the grant, or read from the MoU.
  Idempotent, manual edits win, "couldn't generate" list.
- v3: reminders + escalation on the nightly run; channel depends on Finance access.
