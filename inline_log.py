"""Inline edits: write one field and log it with the value it had before.

WHY. server.setInlineField logged `field=value` and nothing else, so the Edit log could say what a
field became but never what it was: a note cleared by mistake was gone, and the grant page's
activity log (grant_log.py) could not tell a note added from a note edited. bulkSetGrantStatus
logged the new status only, and never that it had also set the MoU link.

THE ROW'S SHAPE STAYS. `field` is still blank and `new` still reads `field=value`: summaries.py
(new LIKE 'notes=%'), flag_tasks._sets and donor_file_classify read it that way. Only the `old`
column, blank until 22 Dec 2026, now holds the previous value.
"""
from __future__ import annotations

import grant_rename
import webdb


def _s(v) -> str:
    return "" if v is None else str(v)


def write(table: str, key: str, row_id, field: str, value, user: str) -> dict:
    """Set one field on one row, logged as an inline edit. The caller has validated it. Returns what
    else the save did, for the caller to pass on: a grant's name takes its tasks along
    (grant_rename.py)."""
    before, more = webdb.one(table, key, row_id) or {}, {}
    if (table, field) == ("grants", "grant_name"):
        more = grant_rename.save(row_id, {field: value}, user)
    else:
        webdb.update_fields(table, key, row_id, {field: value})
    webdb.log_change(table, str(row_id), "inline-edit", user,
                     [{"field": "", "old": _s(before.get(field)), "new": f"{field}={value}"}])
    return more


def bulk_status(grant_id: str, fields: dict, user: str) -> None:
    """Move one grant to a status as part of a bulk move. `fields` holds the status, and the MoU
    link when one was given: the link gets a row of its own."""
    before = webdb.one("grants", "grant_id", grant_id) or {}
    webdb.update_fields("grants", "grant_id", grant_id, fields)
    rows = [{"field": "", "old": _s(before.get("status")), "new": fields["status"]}]
    rows += [{"field": k, "old": _s(before.get(k)), "new": v} for k, v in fields.items() if k != "status"]
    webdb.log_change("grants", grant_id, "bulk-status", user, rows)
