"""Team notes on an account or a contact page: add, edit, delete. (Pinning is server.pinNote.)

A note is found by its record's id and its timestamp. TABS fixes, for each page, which table its
notes are in and which column holds the record's id. The page still sends that column's name, and a
call that names any other is refused. The connector's note calls (agent_rpc._note_target) look the
record up by id and never take a column name.
"""
from __future__ import annotations

import sys

import webdb
from apierrors import UserError

TABS = {"Donor_Profile": ("donor_notes", "account_id"),
        "Contact_Profile": ("contact_notes", "contact_id")}


def _target(tab, key) -> tuple[str, str]:
    """(table, id column) for a page's notes; refuses an unknown page or any other column."""
    if tab not in TABS:
        raise UserError("Unknown notes table")
    table, col = TABS[tab]
    if key != col:
        raise UserError("That is not how notes on this page are found. Reload the page and try again.")
    return table, col


def addNote(user, tab, key, idv, note):
    note = str(note or "").strip()
    if not note:
        raise ValueError("Empty note")
    table, col = _target(tab, key)
    webdb.insert(table, {col: idv, "ts": webdb.now_ts(), "user": user, "note": note})
    webdb.log(table, str(idv), "note", note[:80], user)
    # Mirror notes to GCS for the nightly run. The account's AI summary picks the note up in
    # the 10-minute refresh (summaries.refresh_dirty), not here.
    try:
        import webdata
        webdata.export_notes_for_bridge()
    except Exception as e:  # noqa: BLE001 — logged; the note itself is saved
        print(f"[addNote] note bridge skipped: {type(e).__name__}: {e}", file=sys.stderr)
    return {"ok": True}


def deleteNote(user, tab, key, idv, ts):
    """Delete a team note (e.g. an incorrect web-research note) by its timestamp."""
    table, col = _target(tab, key)
    with webdb._conn() as c:
        c.execute(f'DELETE FROM "{table}" WHERE "{col}"=? AND ts=?', (idv, ts))
    webdb.log(table, str(idv), "note-delete", str(ts), user)
    return {"ok": True}


def editNote(user, tab, key, idv, ts, text):
    """Edit a team note's text in place (keeps its timestamp + author)."""
    table, col = _target(tab, key)
    with webdb._conn() as c:
        c.execute(f'UPDATE "{table}" SET note=? WHERE "{col}"=? AND ts=?',
                  ((text or "").strip(), idv, ts))
    webdb.log(table, str(idv), "note-edit", (text or "")[:60], user)
    return {"ok": True}
