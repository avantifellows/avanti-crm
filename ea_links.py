"""Whose EA a contact is: `contacts.ea_to_contact_id` (Dec 2026).

THE PROBLEM. At several funders the way to a decision maker is through their executive
assistant: she books the meeting, he signs. The CRM could tag her `ea` on the account
(account_people.py), but that role says only "the way in to someone", not to whom. With two
partners and three EAs at one firm, nobody could tell from the CRM which EA to write to.

THE MODEL. One nullable TEXT column on contacts, `ea_to_contact_id`: the contact_id of the
person this contact supports. It points one way, EA -> principal. The reverse ("EA: <name>" on
the principal's page) is derived by reading who points at them, never stored, so it cannot
drift. A principal may have several EAs; an EA supports at most one person here (an EA who
works for two people keeps the main one, and the other goes in a note).

  * Not themselves, and not a loop of two (A is B's EA while B is A's EA): both are refused.
  * An archived or missing contact cannot be picked.
  * Unlike a partner, picking never creates a contact: an EA is linked to someone already in the
    CRM. A typed name resolves only when exactly one live contact has it.

Writes:
  * the form for a new contact (SCHEMA field `ea_to_contact_id`, resolved in saveRecord through `resolve`);
  * the "EA to" picker on the contact page (`setContactEA`, editors);
  * the connector (`agentSetEA`, preview then confirm, in the everyday-edits group).
Each is change-logged on the EA's contact row as field `ea_to_contact_id`.

Reads: `for_contact` feeds getContactFull (`p["ea"]`), and account_people.for_account adds
`ea_to_contact_id` / `ea_to_name` to every tagged person, so an EA on the account page
says whom they support. A merge carries the link (`merge_into`).
"""
from __future__ import annotations

import webdb
from apierrors import UserError

COL = "ea_to_contact_id"
_TBL = "contacts"


def _live(cid: str) -> dict | None:
    c = webdb.one(_TBL, "contact_id", str(cid or "").strip()) if str(cid or "").strip() else None
    return c if c and not str(c.get("archived") or "").strip() else None


def _name(c: dict | None) -> str:
    return " ".join(str((c or {}).get("full_name") or "").split())


def resolve(value, self_id: str = "") -> str:
    """The picker's value as a contact_id ("" clears). A contact_id must be a live contact; a
    typed name must match exactly one live contact. Raises UserError rather than guess, and
    when the pick is the contact itself or would make a loop of two."""
    v = str(value or "").strip()
    if not v:
        return ""
    me = str(self_id or "").strip()
    if me and v == str((webdb.one(_TBL, "contact_id", me) or {}).get(COL) or "").strip():
        return v   # unchanged: the form round-trips the stored link, even once its person is archived
    target = _live(v)
    if not target:
        n = v.lower()
        hits = [c for c in webdb.rows(_TBL)
                if not str(c.get("archived") or "").strip() and _name(c).lower() == " ".join(n.split())]
        if len(hits) != 1:
            raise UserError(f"{len(hits)} contacts are named {v!r}; pick the right one from the list"
                             if hits else f"no live contact {v!r} to be the EA of")
        target = hits[0]
    tid = target["contact_id"]
    if me and tid == me:
        raise UserError("a contact cannot be their own EA")
    if me and str(target.get(COL) or "").strip() == me:
        raise UserError(f"{_name(target)} is already this contact's EA; unlink that first")
    return tid


def for_contact(cid: str, contact: dict | None = None) -> dict:
    """{"ea_to": {id, name} | None, "eas": [{id, name, job_title}]} for one contact: whom they
    support, and who supports them (live EAs only, by name)."""
    me = contact or webdb.one(_TBL, "contact_id", cid) or {}
    tid = str(me.get(COL) or "").strip()
    boss = webdb.one(_TBL, "contact_id", tid) if tid else None
    with webdb._conn() as c:
        rows = c.execute(f"SELECT contact_id, full_name, job_title FROM contacts WHERE {COL}=? "
                         "AND IFNULL(archived,'')=''", (cid,)).fetchall()
    eas = sorted(({"id": r[0], "name": _name({"full_name": r[1]}), "job_title": r[2] or ""} for r in rows),
                 key=lambda x: x["name"].lower())
    return {"ea_to": {"id": tid, "name": _name(boss) or tid} if tid else None, "eas": eas}


def _write(user: str, cid: str, new: str, old: str, action: str = "edit") -> None:
    if new == old:
        return
    webdb.update_fields(_TBL, "contact_id", cid, {COL: new})
    webdb.log_change(_TBL, cid, action, user, [{"field": COL, "old": old, "new": new}])


def setContactEA(user, contact_id, ea_to=""):
    """The "EA to" picker on a contact page: make `contact_id` the EA of `ea_to` (a contact_id;
    "" unlinks). Targeted write of one column, never a partial saveRecord (which would blank the
    rest of the contact). Editors only. Returns for_contact, so the page redraws the row."""
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can edit a contact")
    me = _live(contact_id)
    if not me:
        raise UserError(f"no live contact {contact_id}")
    new = resolve(ea_to, me["contact_id"])
    _write(user, me["contact_id"], new, str(me.get(COL) or "").strip())
    return {"ok": True, **for_contact(me["contact_id"])}


def agentSetEA(user, contact_id, ea_to_contact_id, confirm=False, if_unchanged=""):
    """Record that contact_id is the executive assistant of ea_to_contact_id (both contact_ids);
    "" unlinks. The principal's page then shows "EA: <name>", and on the account page a
    tagged EA says whom they support. Preview first (confirm=False), then confirm=True with
    the returned if_unchanged."""
    import agent_rpc
    me = agent_rpc._contact(contact_id)
    try:
        new = resolve(ea_to_contact_id, me["contact_id"])
    except ValueError as e:
        raise agent_rpc.UserError(str(e)) from None
    old = str(me.get(COL) or "").strip()
    boss = _live(new) or {}
    preview = {"record": _name(me), "ea_to": _name(boss), "was": _name(_live(old)) if old else ""}
    gate = agent_rpc._confirmable({"me": old, "new": new}, confirm, if_unchanged, preview)
    if gate:
        return gate
    _write(user, me["contact_id"], new, old)
    return {"ok": True, "record": _name(me), "ea_to": _name(boss), "ea_to_contact_id": new}


def merge_into(c, dup_id: str, keeper_id: str) -> int:
    """On a contact merge, inside the merge's connection: EAs who supported the dup now support
    the keeper; the keeper takes the dup's own link when it has none; and a link that would now
    point at itself is cleared. Returns the rows repointed."""
    cols = {r[1] for r in c.execute('PRAGMA table_info("contacts")')}
    if COL not in cols:
        return 0
    n = c.execute(f"UPDATE contacts SET {COL}=? WHERE {COL}=?", (keeper_id, dup_id)).rowcount
    c.execute(f"UPDATE contacts SET {COL}=(SELECT {COL} FROM contacts WHERE contact_id=?) "
              f"WHERE contact_id=? AND IFNULL({COL},'')=''", (dup_id, keeper_id))
    c.execute(f"UPDATE contacts SET {COL}='' WHERE contact_id=? AND {COL}=?", (keeper_id, keeper_id))
    return n
