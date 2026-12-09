"""Set a guest's status on an event from the event page.

Until this existed, `event_attendance` had no write path in the app: every RSVP that arrived
by message, and every Luma export, became a one-off `migrate_*` file and a deploy. This is the
one RPC the event page's status menu calls, so the team can mark invited / rsvped / attended /
declined (or take someone off the list) in the browser, and each change lands in the change log.

Editor-only by default: it is not in server._READ_RPCS, so a viewer is refused at the gate.

The table has no primary key and some events carry two rows for one person (an `invited` row
and a later `attended` row from separate loads). Setting a status therefore collapses that
person's rows for the event into one.

`collapse` does the same for every such person at once, keeping the strongest status
(constants.ATTENDANCE_RANK), and `merge_into` is the attendance step of a contact merge.
"""
from __future__ import annotations

import webdb
from constants import ATTENDANCE_RANK

STATUSES = ("invited", "rsvped", "attended", "declined")

_RANK_SQL = ("CASE LOWER(TRIM(IFNULL(status, ''))) "
             + " ".join(f"WHEN '{s}' THEN {r}" for s, r in ATTENDANCE_RANK.items())
             + f" ELSE {len(ATTENDANCE_RANK)} END")

# Every row that repeats an (event, contact) pair and is not that pair's strongest. Ties go to
# the older row. A blank contact_id is not a person (event_attendees.py writes one per staff
# guest it skipped), so those rows are never treated as one another's duplicates.
_EXTRA_ROWS = (
    "SELECT rid, event_id, contact_id, status FROM ("
    " SELECT rowid AS rid, event_id, contact_id, status, ROW_NUMBER() OVER ("
    f"  PARTITION BY event_id, contact_id ORDER BY {_RANK_SQL}, rowid) AS rn"
    " FROM event_attendance WHERE IFNULL(contact_id, '') != '' {where}"
    ") WHERE rn > 1 ORDER BY event_id, contact_id, rid")


def extra_rows(c, contact_id: str | None = None) -> list[tuple]:
    """(rowid, event_id, contact_id, status) of each row `collapse` would delete."""
    if contact_id is None:
        return [tuple(r) for r in c.execute(_EXTRA_ROWS.format(where=""))]
    return [tuple(r) for r in c.execute(_EXTRA_ROWS.format(where="AND contact_id = ?"), (contact_id,))]


def collapse(c, contact_id: str | None = None) -> int:
    """Leave one row per (event, contact), the one with the strongest status; returns rows
    deleted. Scoped to `contact_id` when given, else the whole table. Never lowers a status."""
    rids = [r[0] for r in extra_rows(c, contact_id)]
    for i in range(0, len(rids), 500):
        chunk = rids[i:i + 500]
        c.execute(f"DELETE FROM event_attendance WHERE rowid IN ({','.join('?' * len(chunk))})", chunk)
    return len(rids)


def merge_into(c, dup_id: str, keeper_id: str) -> int:
    """Carry `dup_id`'s attendance to `keeper_id` on the merge's open connection `c`.

    An event only the dup was on moves across. An event they were both on stays one row, at
    the stronger of the two statuses, so a keeper who was invited and a dup who attended ends
    up attended, never on the guest list twice. Returns the events the keeper gained."""
    gained = c.execute(
        "SELECT COUNT(DISTINCT d.event_id) FROM event_attendance d WHERE d.contact_id = ? AND NOT EXISTS "
        "(SELECT 1 FROM event_attendance k WHERE k.contact_id = ? AND k.event_id = d.event_id)",
        (dup_id, keeper_id)).fetchone()[0]
    c.execute("UPDATE event_attendance SET contact_id = ? WHERE contact_id = ?", (keeper_id, dup_id))
    collapse(c, keeper_id)
    return gained


def setEventAttendance(user, event_id, contact_id, status):
    """Set `contact_id`'s status on `event_id`; a blank status removes them from the event.

    Returns {"ok", "event_id", "contact_id", "status", "name"}. Raises ValueError for an
    unknown event, an unknown or archived contact, or a status outside STATUSES."""
    eid = str(event_id or "").strip()
    cid = str(contact_id or "").strip()
    st = str(status or "").strip().lower()
    if st and st not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)} (or blank to remove)")
    with webdb._conn() as c:
        if not c.execute("SELECT 1 FROM events WHERE event_id = ?", (eid,)).fetchone():
            raise ValueError(f"no event {eid}")
        row = c.execute("SELECT full_name, archived FROM contacts WHERE contact_id = ?", (cid,)).fetchone()
        if row is None:
            raise ValueError(f"no contact {cid}")
        if str(row["archived"] or "").strip() and st:
            raise ValueError(f"{row['full_name'] or cid} is archived - restore them first")
        old = [r["status"] or "" for r in c.execute(
            "SELECT status FROM event_attendance WHERE event_id = ? AND contact_id = ?", (eid, cid))]
        c.execute("DELETE FROM event_attendance WHERE event_id = ? AND contact_id = ?", (eid, cid))
        if st:
            c.execute("INSERT INTO event_attendance (event_id, contact_id, status, name) VALUES (?,?,?,?)",
                      (eid, cid, st, row["full_name"] or ""))
    before = ", ".join(sorted(set(old)))
    if before != st:
        webdb.log_change("event_attendance", f"{eid}:{cid}", "edit" if st else "delete", user,
                         [{"field": "status", "old": before, "new": st}])
    return {"ok": True, "event_id": eid, "contact_id": cid, "status": st, "name": row["full_name"] or ""}
