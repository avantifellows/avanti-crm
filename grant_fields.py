"""Allow-listed partial write to a grant's document and term fields.

`saveRecord` is the wrong path for these: it is full-record (a partial dict blanks the fields
you leave out), and some of these columns, `mou_link` among them, are not on the grant form at
all, so a saveRecord drops them. This writes only the fields named, through `update_fields`,
and change-logs each one the way `setInlineField` does, so the Edit log says who put the link
there.

Callers: `doc_sweep.py` and `mou_link_backfill.py` (bulk link fills), and the `writeGrantFields`
RPC. Until Dec 2026 this lived in server.py and also re-ran the donor-KB completeness gate
after each write; the gate is retired, so a write is now only a write.
"""
from __future__ import annotations

import grant_guards
import webdb

FIELDS = {"mou_link", "proposal_link", "budget_link", "reports_link", "kpi_link",
          "mou_summary", "cost_centre", "start_date", "end_date", "currency"}


def writeGrantFields(user, grantId, fields):
    """Write the allow-listed `fields` (blank values skipped) to one grant. Returns
    {ok, wrote:[field...]}, or {ok: False, error} when nothing in `fields` is writable."""
    g = webdb.one("grants", "grant_id", grantId)
    if not g:
        raise ValueError("no such grant " + str(grantId))
    upd = {k: v for k, v in (fields or {}).items() if k in FIELDS and v not in (None, "")}
    if not upd:
        return {"ok": False, "error": "no writable fields"}
    grant_guards.assert_currency_matches_entity(dict(g, **upd))
    changes = [{"field": k, "old": g.get(k, ""), "new": v} for k, v in upd.items()]
    webdb.update_fields("grants", "grant_id", grantId, upd)
    webdb.log_change("grants", str(grantId), "inline-edit", user, changes)
    return {"ok": True, "wrote": list(upd)}
