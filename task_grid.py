"""Tasks page Grid mode: which task and reporting cells can be typed into, and a paste that saves a
block of cells in one round trip.

The team kept going back to Google Sheets because typing an update into a row there is faster
than opening each CRM task. Grid mode turns the Tasks page into editable cells (the list engine's
`cfg.grid`, apps_script/modules/list_grid.js). Every cell saves through server.setInlineField, the
same whitelisted, enum-validated, change-logged path the comms grid and the grant page use. These
are the two kinds it may write:

  task       manual tasks (`tasks`): title, assignee, deadline, status, notes
  reporting  reporting rows (`reporting_timelines`): deadline, notes

A reporting row's STATUS is deliberately not here. Marking one Done needs proof of submission
(compliance.status_fields), so the grid sends that through setReportingStatus / the proof dialog.

Worked example. An FR POC copies two cells from a sheet, "2026-12-12" and "Sent draft to programme",
and pastes them on REP-30d6f749's Due cell. The browser sends
  setInlineCells([{kind:"reporting", id:"REP-30d6f749", field:"deadline", value:"2026-12-12"},
                  {kind:"reporting", id:"REP-30d6f749", field:"notes", value:"Sent draft to programme"}])
and gets back {"saved": 2, "failed": []}. A pasted "next week" in a Due cell would come back in
`failed` with the reason, and the other cells would still be saved.
"""
from __future__ import annotations

import re
import traceback

import webdb

INLINE_KINDS = {
    "task": ("tasks", "task_id", {"title", "assignee", "deadline", "status", "notes"}),
    "reporting": ("reporting_timelines", "reporting_id", {"deadline", "notes"}),
}
MAX_CELLS = 500
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def setInlineCells(user, cells):
    """Save many grid cells at once (a paste). Each cell goes through server.setInlineField on its
    own, so one bad cell fails alone: it is reported in `failed` with the reason, the rest save."""
    import server   # imported here: server imports this module
    if not isinstance(cells, list) or not cells:
        raise ValueError("no cells")
    if len(cells) > MAX_CELLS:
        raise ValueError(f"at most {MAX_CELLS} cells per paste ({len(cells)} sent)")
    saved, failed = [], []
    for i, c in enumerate(cells):
        kind, idv, field = c.get("kind"), c.get("id"), c.get("field")
        value = str(c.get("value") if c.get("value") is not None else "").strip()
        try:
            if field == "deadline" and value and not _ISO.match(value):
                raise ValueError(f"{value!r} is not a date (YYYY-MM-DD)")
            res = server.setInlineField(user, kind, idv, field, value)
            saved.append({"i": i, "value": res.get("value", value)})
        except ValueError as e:          # validation: the person's input, reported per cell
            failed.append({"i": i, "error": str(e)})
        except Exception as e:  # noqa: BLE001 — a real fault: logged loud, still reported per cell
            traceback.print_exc()
            failed.append({"i": i, "error": f"{type(e).__name__}: {e}"})
    return {"ok": not failed, "saved": len(saved), "cells": saved, "failed": failed}


def migrate_status_case():
    """tasks.status holds "open" (139 rows on 5 Dec 2026) beside "Open" (193), plus a few other
    lowercase spellings. The grid's Status dropdown offers the ENUMS spelling, so a lowercase row
    would show as a value the list doesn't carry. Rewrites them to the ENUMS spelling. Idempotent
    and upgrade-only (it never touches a value it doesn't recognise), so the hourly re-run of
    startup migrations is harmless."""
    with webdb._conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='tasks'").fetchone():
            return 0
        n = 0
        for proper in ("Open", "Doing", "Done"):
            n += c.execute("UPDATE tasks SET status=? WHERE lower(status)=? AND status<>?",
                           (proper, proper.lower(), proper)).rowcount
        return n
