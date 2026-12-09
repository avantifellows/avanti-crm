# Tasks "My focus" view: architecture

## Data flow
`getTodos(user, accId)` (server.py) merges the lanes as before. Then:
- **The reporting lane** comes from `task_focus.reporting_todos(_reporting_items(lead), …)`.
  - On the global list `lead=None`: every open row is returned, with
    `near_term = deadline ≤ today + REPORTING_LEAD_DAYS (14)`. Overdue rows count as near-term;
    undated rows are not near-term.
  - On an account card `lead=14`: only rows inside the window, all near-term (unchanged).
- **Every row** then gets `lane` from `task_focus.stamp_lanes`, by `store`:
  - focus: reporting, tasks, meeting, grant_deadline, target_gift
  - suggestion: account_tasks, followup, concern, tagging, and any unknown store

## Frontend (Preview.html, `renderNeedsPage`)
- The tabs are: My focus (the default, first tab) · Suggestions (email/Discord) · All · the
  category tabs.
- `_ndLane(r)` reads `r.lane` and falls back to the store split.
- On the focus tab, `groupBy` returns `_ndSection(r)` with an `order`. The list engine now sorts
  groups by `order` when one is given, otherwise by label (as before).
- The My/Everyone switch, Later dates too and the other filters apply before the tabs, unchanged.

## Other consumers of the changed pieces
| Consumer | Effect |
|---|---|
| `getNeedsCounts` (⚠ badge) | Counts near-term global rows. Reporting near-term is still 14 days, so the badge is unchanged. |
| `priorities.py` (morning Discord digest) | Ranks by deadline and keeps sev ≤ 4 (≤ 1 week), so far reporting rows are filtered out. No change. |
| `getMyTasks`, `_open_tasks_by_account` (Next action) | Still call `_reporting_items()` with the 14-day default. No change. |
| Account Tasks card | Account-scoped path, 14 days. No change. |

## Failure scenarios
- An old cached SPA against the new server: `lane` is ignored and the old tabs still work.
- A new SPA against an old server: `_ndLane` falls back by store.
- A new AI lane added later: it defaults to the suggestion lane, so the focus view can't fill up
  with noise again.
