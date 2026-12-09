# Compliance Tracker — plan

## DONE
- Requirement analysed; prod snapshot profiled (2026-11-04).
- requirements / architecture / decisions written.
- v1 backend: `compliance.getComplianceTracker`; `owner_team` / `owner_person` columns;
  `setInlineField` kind `reporting`.
- v1 tests: `tests/test_compliance_tracker.py` (17).
- v1 UI: Compliance → Compliance Tracker (tabs, filters, month groups, tiles, inline owner
  edit, mark done / reopen, CSV); Agreements "all reports →" link.
- v1 docs: help page, manifest, whats-new, MODULES.md.
- Verified locally against the 2026-11-04 snapshot.
- **Owner simplified** (2026-11-25): Owner = donor's FR owner, read-only; owner team/person and
  their two columns removed (decision D7).
- **Proof of submission** (built 2026-11-19, **mandatory since 2026-11-27**): proof box on tracker
  row, grant card, Tasks row; Proof column (submitted doc / reports folder / "+ add"); folder links
  refused. Tracker bulk mark-done removed; Tasks-page bulk done skips report items. FR marks items
  done for now. "Not applicable (with reason)" dropped for now (D8).
- **PR #738 review fixes** (2026-11-30): status limited to open / done (`compliance.check_status`),
  so the connector cannot close an item without proof; "+ add" proof on a grant page no longer
  breaks after the tracker was opened; mobile Drive folder links refused; docs aligned with D8.
- **the CRM developer's PR #738 review fixes** (2026-12-02): reopen asks first when the item has proof; reports
  folder offered only on grant pages; "closed" grants count as ended (statuses compared loosely);
  onclick values passed safely (quote / script injection); refused proof shown once; status and
  proof rules moved to `compliance.status_fields`, so `server.py` is the same size as on main.

- **Live in prod** (2026-12-03, PRs #738 + #739). Demoed to finance and operations on 2026-12-03.

## IN PROGRESS
- **Feedback from the 2026-12-03 demo** (branch `claude/compliance-tracker-ui`): separate Action
  column (Mark done / Reopen); Status colours Overdue red, Done green, the rest grey; a green popup
  naming the item and whether its proof was saved or removed, on the tracker, Reporting card and
  Tasks page.
- Demoed to the finance lead (2026-11-12): "right direction". Discussing the feedback:
  - Type column naming + cleaning up the 34 report-type spellings (discussion with FR team).

## PARKED (from the finance lead's feedback; discuss after the type clean-up)
- **Who can mark done:** only admin/editor (19 people). Ops staff and the finance lead (role `finance`,
  treated as viewer) cannot. Options: make them editors (no code), or a narrower
  compliance-only permission (code + the CRM owner's sign-off).
- **Proof — still open:** upload-from-CRM instead of pasting a link; MoU date for one-time conditions;
  FCRA / registrations tracked once at organisation level (no org-level item in the data model).
- **Drive access (operations):** Finance/Ops must request access to each document. Not a CRM fix:
  the shared-drive owner decides whether reviewers get standing view access.
- Quick win: make the Type filter case-insensitive.

## NEXT
- Demo feedback branch: local check → staging → PR → merge → prod.
- Data-assistant repo: tell the connector guide that marking a report done needs `proofLink`
  (`submittedOn`, `proofNote` optional).
- Small follow-ups from the PR review: pass the grant's reports folder to the proof box from the
  Tasks page; strip the grant's `account` before matching it to an account (owner lookup);
  hide "+ add" proof on the read-only account roll-up.
- Send open questions 1–7 (requirements.md) to the requester + the CRM owner.

## BLOCKED
- Finance default owner: needs a name (open question 2).
- v2 / v3 on open questions 5–7.
- `Audit` / `MoU condition` report types: suggested in the report-type review sheet; add to
  `list_admin._SEED_EXTRA` only once FR confirms (removed from this release, 2026-11-30).
