"""What "overdue" means on the Tasks page and in the Monday overdue email. One definition, used by both.

Worked example (live CRM, 5 Dec 2026). A donor's FY 26-27 programme report, REP-0000abcd, has
deadline 2026-11-23 and status "open". It is a reporting row, it is open, and its deadline is
before today, so it is overdue by 12 days: getTodos stamps it `overdue=True, days_late=12`, the
Tasks page shows it on the Overdue tab under its owner with a "12d late" pill, and the Monday
email lists it for the account's FR POC.

A row is overdue when all three hold:
  1. it is a manual task (`store == "tasks"`) or a reporting row (`store == "reporting"`) —
     the two kinds of thing a person promised to do by a date;
  2. it is open — task_states.is_open: its status, ignoring case, is not done / dismissed /
     cancelled (the table holds both "Open" and "open");
  3. its deadline is before today in India (the team's day, whatever clock the VM keeps).

Deliberately NOT overdue, however late their date: AI suggestions (account_tasks, followups,
concerns — the model guesses their dates), annual asks (target_gifts — 227 past their expected
date on 5 Dec 2026, back to 2012: lapsed donors, not late work) and meeting reviews.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import task_states

STORES = frozenset({"tasks", "reporting"})
IST = ZoneInfo("Asia/Kolkata")


def today_ist() -> date:
    return datetime.now(IST).date()


def _date(deadline) -> date | None:
    try:
        return date.fromisoformat(str(deadline or "")[:10])
    except ValueError:
        return None


def due_within(deadline, lead: int, today: date) -> bool:
    """Deadline on or before today + lead days (past dates included). Undated / unparseable → False.
    server._reporting_due_soon (the ⚠ badge's 14-day reporting window) is this with lead=14."""
    d = _date(deadline)
    return d is not None and d <= today + timedelta(days=lead)


def days_late(deadline, today: date) -> int:
    """Whole days past the deadline; 0 when not past, undated or unparseable."""
    d = _date(deadline)
    return max(0, (today - d).days) if d else 0


def is_overdue(item: dict, today: date) -> bool:
    return (item.get("store") in STORES
            and task_states.is_open(item.get("status"))
            and days_late(item.get("deadline"), today) > 0)


def stamp(items: list[dict], today: date | None = None) -> list[dict]:
    """Stamp `overdue` and `days_late` on every getTodos row (days_late shows on any late row,
    so a late AI suggestion still reads as late; only `overdue` puts it on the Overdue tab)."""
    today = today or today_ist()
    for t in items:
        t["days_late"] = days_late(t.get("deadline"), today)
        t["overdue"] = is_overdue(t, today)
    return items


def owners(item: dict) -> list[str]:
    """getTodos' `owner` can be a comma list (a report owed by FR POC + ops POC: "Asha Example,
    Ravi Test"). Split on commas only: an owner can be a full name with a space in it
    ("Meera Sample"), which a split on spaces turned into two owners that matched nobody."""
    return [o.strip() for o in str(item.get("owner") or "").split(",") if o.strip()]


def by_owner(items: list[dict], today: date | None = None) -> dict[str, list[dict]]:
    """owner token → that owner's overdue rows, worst first. A row with no owner goes under ""."""
    today = today or today_ist()
    out: dict[str, list[dict]] = {}
    for t in items:
        if not is_overdue(t, today):
            continue
        for o in owners(t) or [""]:
            out.setdefault(o, []).append(t)
    for rows in out.values():
        rows.sort(key=lambda t: -days_late(t.get("deadline"), today))
    return out
