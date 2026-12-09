# Compliance Tracker — decisions

## D1. A new page, not a tab on Agreements
- **Decision:** separate Compliance → Compliance Tracker page.
- **Rationale:** Agreements is one row per grant (document gaps); the tracker is one row per
  obligation. Mixing grains makes one of them awkward.
- **Alternatives:** an extra Agreements tab; extending the Tasks page.
- **Consequences:** two compliance pages; cross-linked so they don't drift apart.

## D2. Reuse `reporting_timelines` as the store
- **Decision:** a compliance item is a `reporting_timelines` row; add columns, no new table.
- **Rationale:** grant page, Tasks and Agreements already read it; one store keeps them consistent.
- **Alternatives:** a new `compliance_items` table.
- **Consequences:** audits and MoU conditions become report types on the same rows.

## D3. Backend lives in `compliance.py`
- **Decision:** `getComplianceTracker` in `compliance.py`; only an RPC registry line in `server.py`.
- **Rationale:** compliance.py is the only indexer of `reporting_timelines`; server.py may only shrink.
- **Consequences:** overdue logic shared with Agreements and Giving health.

## D4. No new write paths
- **Decision:** reuse `setReportingStatus`, `updateReporting`, `setReportingInputs`, `setInlineField`.
- **Rationale:** they already validate and change-log.

## D5. Ship in three phases
- **Decision:** v1 tracker page; v2 auto-generated due dates; v3 reminders + escalation.
- **Rationale:** v1 is useful alone and low risk; v2/v3 depend on open questions and messy sheet data.
- **Consequences:** v1 shows the 32 unscheduled committed grants as a gap until v2.

## D6. Proof of submission is a per-item link, enforced in one place
- **Decision:** marking an item done records `proof_link`, `submitted_on`, `proof_note` on that item,
  validated in `server.setReportingStatus` (the path every mark-done uses). **Mandatory** via
  `compliance.PROOF_REQUIRED = True` (2026-11-27): MoU-condition proof was answered by operations, the
  tracker's bulk done was removed and the Tasks page bulk done skips report items.
- **Rationale:** each occurrence has its own submitted document; one central check means no screen
  (or the Claude connector) can bypass the rule when it becomes mandatory.
- **Alternatives:** proof on the grant (can't tell which occurrence); accepting folder links (the
  grant's folder is already known, so it proves nothing); uploading files into the CRM (later).
- **Consequences:** a Drive folder link is refused; reopening clears proof (change log keeps it), so
  reopening an item that has proof asks for confirmation first;
  the 19 items done before this have none and can have it added; Drive access for Finance stays a
  separate, non-CRM decision.

## D7. The Owner is the donor's FR owner (per-item owner team/person removed)
- **Decision:** the tracker's Owner is the account's FR POC, read-only. The per-item
  `owner_team` / `owner_person` (with a default guessed from the report type) were removed
  before release (2026-11-25); the columns never reached prod.
- **Rationale:** the guess routed programme reports to Operations, but FR had ticked "needs Program
  input" on only 24 of 144 of them; most grants have no Ops POC, so ~200 items showed Unassigned and
  e.g. the India FR lead's Sample Engineering items vanished from their filter. The FR owner is the one owner the CRM
  records, and the Tasks page already reminds them.
- **Alternatives:** owner team/person with a better default (ticks-based); an extra "FR owner"
  filter beside the per-item owner.
- **Consequences:** the finance lead's "owner team (Finance / Operations / Fundraising) with a named person" is
  not met yet; revisit once FR confirms who prepares each kind of report and a Finance owner exists.

## D8. No "Not applicable (with reason)" status for now
- **Superseded (5 Dec 2026):** the maintainer added a **Cancelled** status (`check_status` allows open /
  done / cancelled): closed but not done, a one-line reason required, reopenable
  (`apps_script/modules/reporting_status.js`, `task_states.py`). The rest of this entry is history.
- **Decision:** an item can only be done (with proof) or open. There is no "Not applicable" status;
  a report that is no longer needed is deleted (2026-11-30).
- **Rationale:** the case is rare, and a new status would need its own rules (who can set it,
  whether it needs a reason, how it counts in the tiles) for little use.
- **Alternatives:** a "Not applicable" status with a required reason, kept in the history.
- **Consequences:** deleting an item loses its history. Revisit
  if FR or Finance hit this often.
