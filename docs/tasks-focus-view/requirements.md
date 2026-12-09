# Tasks "My focus" view: requirements

## Goal
Make the Tasks page something a fundraiser opens every morning. Feedback (FR team, 30 Nov 2026):
it is "all over the place", because AI to-dos reconciled from Discord and email drown the things
they want: reports due and their own action items. They track reporting in their heads or in
their own sheets instead.

## Scope (this branch)
1. The default view is **My focus**, with three sections:
   - Reporting due (overdue, plus due in the next 14 days, as before)
   - My action items (manual tasks, meetings, grant submission deadlines)
   - Asks due
2. AI reconcile to-dos, follow-ups, concerns and tagging move to a **Suggestions (email/Discord)**
   tab. They stay fully usable there.
3. Reporting beyond the window is returned (near_term=False) instead of dropped, so **Later dates
   too** shows it.
4. The All tab, the category tabs, bulk actions, the account page's Tasks card, the needs badge's
   intent and getMyTasks keep working.

## Out of scope (next phase)
Reminders: a daily or weekly digest of reporting due, by Discord DM or email. See plan.md.

## Constraints
- `server.py` may only shrink, so new logic goes in `task_focus.py`.
- No schema change and no prod writes.

## Success criteria
- On first load a fundraiser sees only focus rows, reporting first.
- A report due within 14 days appears in My focus. One due later appears under Later dates too. The ⚠ badge is unchanged.
- No row type is lost: All still equals the union of the tabs.
- The test suite passes.
