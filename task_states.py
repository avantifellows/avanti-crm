"""Which task and reporting statuses count as closed, and what Cancelled means.

Why it exists (5 Dec 2026). On 5 Dec, 39 items from the fundraising team's sheets went into the CRM
through the connector. Nothing could cancel a task or a reporting row, so the only way to take a
wrong write back was to mark it done, and every such undo inflated the done counts. Cancelled is
the honest close: the row stays (no hard delete, the change log keeps who and when), it leaves
every open and overdue list, and it is not counted as done either.

The three stores spell their statuses differently, so every check lower-cases first:
  * tasks (human)            Open / Doing / Done / Cancelled   (ENUMS["task_status"])
  * account_tasks (nightly)  open / done / dismissed / cancelled (reconcile keeps a close sticky)
  * reporting_timelines      open / done / cancelled            (compliance.STATUSES)

Use is_open() wherever a list or count means "still to do", and is_done() wherever it means
"finished": a check written as `status != "done"` silently counts a cancelled row as open work.
"""
from __future__ import annotations

CANCELLED = "cancelled"
DONE = "done"
# "dismissed" is the older account_tasks close (and a compliance state); it reads like cancelled.
CLOSED = frozenset({DONE, "dismissed", CANCELLED})


def norm(status) -> str:
    """The status lower-cased and trimmed; '' for None."""
    return "" if status is None else str(status).strip().lower()


def is_closed(status) -> bool:
    """Done, dismissed or cancelled: off every open / overdue list."""
    return norm(status) in CLOSED


def is_open(status) -> bool:
    """Still to do. A blank status is open (tasks are created that way)."""
    return not is_closed(status)


def is_done(status) -> bool:
    """Finished. Cancelled is NOT done, so it never adds to a done count."""
    return norm(status) == DONE


def is_cancelled(status) -> bool:
    return norm(status) == CANCELLED
