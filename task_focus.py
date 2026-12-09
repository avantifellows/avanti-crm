"""Tasks page "My focus" — which getTodos rows are a fundraiser's real work, and which are
AI suggestions.

The Tasks page used to open on one list that mixed everything: ~260 AI to-dos the nightly
reconcile reads out of Discord and email, plus concerns and tagging triage, beside the dozen
reporting deadlines people actually wanted to see. A fundraiser said she stopped opening it
for that reason (30 Nov 2026). So every row now carries a `lane`:

  focus       reporting deadlines, the team's own tasks, update meetings, grant submission
              deadlines and asks — dated, human-owned work. The page opens here.
  suggestion  what the AI raised from email/Discord (account_tasks, followups, concerns) and
              tagging triage. Still fully usable, on its own tab.

`store` stays the routing key for closing a row; `lane` is display only.

Reporting keeps the same 14-day window as before (server.REPORTING_LEAD_DAYS): a report is
"soon" when due (or overdue) within it, so the ⚠ needs badge counts exactly what it did. What
changes is that reports further out, and undated ones, are no longer dropped from the Tasks page:
they come back marked near_term=False so "Later dates too" shows them. An account's own Tasks
card still lists only the 14-day window.
"""
from __future__ import annotations

import task_overdue


FOCUS_STORES = frozenset({"reporting", "tasks", "meeting", "grant_deadline", "target_gift"})
SUGGESTION_STORES = frozenset({"account_tasks", "followup", "concern", "tagging"})


def lane(store: str) -> str:
    """'focus' or 'suggestion' for a getTodos `store`. An unknown store is treated as a
    suggestion, so a new AI lane can't land in the focus view by default."""
    return "focus" if store in FOCUS_STORES else "suggestion"


def stamp_lanes(items: list[dict]) -> list[dict]:
    """Every getTodos row gets its `lane`, and (task_overdue) `overdue` + `days_late`."""
    for t in items:
        t["lane"] = lane(t.get("store") or "")
    return task_overdue.stamp(items)


# Grant statuses on which nothing is owed: the funder said no, or we passed on it.
DEAD_GRANT_STATUSES = frozenset({"Rejected", "Deprioritized"})


def reporting_owed(grant_id: str, grant: dict | None, is_archived) -> bool:
    """False for a report whose grant is archived, deleted, rejected or deprioritised. Every
    open report now reaches the Tasks page (later ones under "Later dates too"), so a series left
    behind on a dead grant would surface. Account-level reports (no grant_id) are always owed.
    `is_archived` is server._is_archived (the one reading of the TEXT archived flag)."""
    if not grant_id:
        return True
    if grant is None or is_archived(grant.get("archived")):
        return False
    return grant.get("status") not in DEAD_GRANT_STATUSES


def reporting_todos(rows: list[dict], make_item, *, account_scoped: bool, is_soon) -> list[dict]:
    """getTodos' reporting lane. `rows` is server._reporting_items(): every open row on the
    global list (lead=None), only the 14-day window on an account card. On the global list,
    near_term = is_soon(deadline) — server._reporting_due_soon, the one owner of the 14-day
    rule, passed in so this module never keeps its own copy of it."""
    out = []
    for r in rows:
        near = True if account_scoped else is_soon(r.get("deadline"))
        out.append(make_item(
            "reporting", task_id=r["reporting_id"], account_id=r["account_id"],
            account_name=r["account_name"], owner=r["owner"], text=r["text"],
            deadline=r["deadline"], evidence=r.get("notes") or "", source="reporting",
            status="open", near_term=near, grant_id=r["grant_id"]))
    return out
