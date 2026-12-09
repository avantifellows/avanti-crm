# Tasks "My focus" view: plan

## DONE
- `task_focus.py`: lanes, the reporting horizon, and reporting rows past the window returned
  instead of dropped
- `getTodos` wiring; `_reporting_items(lead)`; server.py shrank by 2 lines
- Tasks page: My focus (default, three sections) and the Suggestions tab; ordered groups in the
  list engine
- Tests: `test_task_aggregation.py` (lanes, horizon, account/getMyTasks unchanged) and
  `test_preview_tasks_focus.py`
- Learn page (`view-tasks.md`), whats-new, MODULES.md

## IN PROGRESS
- Review with the CRM owner and the FR team; staging deploy after review

## NEXT
- Reminders: a weekly digest of "reporting due in the next 14 days" per owner, plus a nudge when a
  report becomes overdue. Probably an extension of the `priorities.py` morning Discord digest
  (reporting rows already flow through it), or an email. Needs the CRM owner's call on the channel and
  cadence.
- Clean up the manual `tasks` backlog: 116 outreach-sweep tasks from June and 165 undated ones
  crowd My action items for two owners. Archive or bulk-close after asking the owners.
- Normalise `tasks.status` ("Open" vs "open") and `tasks.assignee` (names vs TM tokens).

## BLOCKED
- None
