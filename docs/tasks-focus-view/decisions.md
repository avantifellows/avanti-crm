# Tasks "My focus" view: decisions

## D1. Split by lane, keep one list
- **Decision:** `getTodos` stays the single source and stamps each row `lane = focus | suggestion`.
  The UI adds two tabs; nothing is removed.
- **Rationale:** it keeps the "one place every pending task is visible" invariant (All, the
  badge). The change is display-only and cheap to reverse.
- **Alternatives:** a separate focus RPC (which would drift from getTodos); hiding the AI lanes
  entirely (which loses work).
- **Consequences:** the `store`-to-lane mapping lives in `task_focus.py`, mirrored in
  `_ND_FOCUS_STORES` as the client fallback.

## D2. Grant submission deadlines count as focus ("My action items")
- **Rationale:** they are dated, human-owned deadlines from grant records, not AI output.
- **Consequences:** they appear in the morning view next to manual tasks and meetings.

## D3. Reporting stays on the 14-day window; nothing is dropped any more
- **Decision:** a report is "soon" (near-term) when due or overdue within 14 days, as on main
  (`REPORTING_LEAD_DAYS`). Later and undated rows return with near_term=False instead of being dropped.
- **Rationale:** keep the team's existing meaning of "soon" and the ⚠ badge unchanged (the CRM developer, 1 Dec 2026);
  dropping rows hid real obligations.
- **Alternatives:** a 30-day window (rejected: changed the ⚠ badge on 6 accounts).
- **Consequences:** none for the badge, account card or digest; later reports visible under Later dates too.

## D4. Unknown stores default to suggestion
- **Rationale:** a future AI lane must opt in to the focus view, not land in it by accident.

## D6. Reports on dead grants never reach Tasks; one owner for "due soon"
- **Decision:** `_reporting_items` skips (via `task_focus.reporting_owed`) reports whose grant is archived, missing, Rejected or
  Deprioritized (account-level reports still show). `task_focus.reporting_todos` takes the
  "soon" check as `is_soon=server._reporting_due_soon` instead of keeping its own copy.
- **Rationale:** every open report now reaches the page (later ones under Later dates too), so a
  series left on a dead grant would surface. Two copies of the 14-day rule could drift.
- **Alternatives:** compliance.TRACKED_STATUSES (#738) as the rule — switch to it once #738 is in.
- **Consequences:** none on today's data (every open report is on an Approved/Signed/Ended grant
  or account-level).

## D7. The page reads the lane; it keeps no copy of the split
- **Decision:** `_ndLane` returns the server's `lane` (`task_focus.py`); a row without one is a
  suggestion. The browser's fallback list of focus sources is removed.
- **Rationale:** one owner for the focus/suggestion split; `getTodos` always sets `lane`.
- **Consequences:** a new focus source is added in `task_focus.FOCUS_STORES` only.
