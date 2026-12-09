# Compliance Tracker — requirements

## Source
Requirement mail to the CTO (Nov 2026). Problem it states: donor compliances (programme and
finance reports, utilisation certificates, audits, special MoU conditions such as a dedicated
bank account) are captured inside each grant/account, so knowing what is due in a month means
opening every account. Finance, Operations and Fundraising have no single view → missed
compliances.

## Goals
1. One **Compliance Tracker** page listing the compliances of all live grants, viewable
   date-wise and month-wise.
2. Each row: donor, grant, compliance type, frequency, due date, status, **owner team**
   (Finance / Operations / Fundraising) **and a named person**.
3. Due dates **generated automatically** from each grant's reporting frequency.
4. **Reminders** to owners before the due date; **escalation** when overdue.

## Scope
- In: programme reports, finance reports, UCs (company-certified and audited), audits,
  special MoU conditions.
- Out: missing documents (MoU / proposal / budget links — the Agreements page owns that),
  statutory filings not tied to a grant.

## Constraints
- Reuse `reporting_timelines` (the existing store) — no parallel table.
- Writes go through the existing validated, change-logged RPCs.
- New backend code goes in `compliance.py`, not `server.py` (server.py may only shrink).
- Ships with a Learn page, `whats-new` entry and MODULES.md section.
- Finance is barely in the CRM: the finance lead has role `finance`, which the app treats as
  read-only (`server._is_editor` allows only admin/editor). There is no Finance department.

## Baseline (prod snapshot, 2026-11-04)
- 64 committed (Approved/Signed) grants; 32 of them have no reporting rows.
- 315 reporting rows: 298 open, 17 done; **51 open rows already overdue**, 16 due in 30 days.
- 16 account-level rows (no grant).
- `report_type` values are inconsistent (e.g. "Audited UC" vs "Utilization Certificate (Audited)").
- Grant cadence fields (`reporting_frequency`, `*_report_date`) are leftovers of the cash-flow
  sheet sync, which was **removed in July 2026** (docs/DAILY_FLOW.md §6b): nothing keeps them
  current. 33 of 64 committed grants carry a value (comma lists like "Monthly Report, Annual
  Report"; newline-separated DD/MM/YYYY dates).
- Reminders today are passive: an item appears in Tasks 14 days ahead. The scheduled Discord
  DMs were removed in July 2026.

## Success criteria
- v1: anyone can answer "what is due this month, for whom, and who owns it" from one page,
  filtered by donor, grant, type, owner team/person, month or date range, and export it.
- v2: every committed grant with a parseable cadence has its due dates without manual entry;
  the rest are listed as "couldn't generate".
- v3: no compliance goes overdue without its owner having been reminded, and overdue items
  escalate.

## Open questions (for the requester + the CRM owner)
1. "Live grant" = Approved + Signed? Ended grants with open final UC/audit stay visible?
2. Who is the Finance owner, and will Finance get CRM access? (Owner team/person per item is
   deferred — v1 shows the donor's FR owner; decision D7.)
3. Is an "In progress" status needed?
4. MoU conditions: one-off dated items, or a separate Met / Not met list?
5. Auto-generation: generate once vs keep syncing with the sheet; manual edits win?
6. Reminders: lead times and channel (CRM task / Discord / email)?
7. Escalation: to whom, after how many days, repeating?
