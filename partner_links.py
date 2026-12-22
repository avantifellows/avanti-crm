"""A contact's partner is another CONTACT, linked by id, and the link is kept two-way.

`contacts.partner_id` is the link (a contact_id). `contacts.partner` still carries the partner's
name, but only as a copy written here, so the readers that already use the name (the trip
scripts, crm_query users, the contact list) keep working. Nothing should write `partner` itself.

WHY AN ID. The partner used to be a typed name matched to a contact by full_name. On 15 Oct 2026
that resolved for only 81 of 110 couples: 23 names matched two records (the same person entered
twice), and 6 matched nobody - one of them because a startup migration had wrongly
respelled her contact's first name (fixed 21 Nov 2026). A name cannot
say which of two records is meant; an id can.

How the link moves. Saving a contact (server.saveRecord) calls `resolve` before the write and
`sync` after it. `resolve` turns the picker's value into a contact_id: a picked contact is
already one; a typed name becomes the one contact with that name, or a new contact on the same
account when nobody has it (the picker's "+ Create"). `sync` then points the partner back at
this contact, clears a back-link that a change has orphaned, and refreshes both name copies.
It only touches direct neighbours and never re-enters saveRecord, and each write is
change-logged as `partner-sync`.

`migrate()` (run at startup) links every contact that has a partner name but no id, by the same
name rules, so a loader that still writes only `partner` is picked up on the next boot.
"""
from __future__ import annotations

import webdb
from apierrors import UserError

_TBL = "contacts"


def _live() -> dict:
    return {c["contact_id"]: c for c in webdb.rows(_TBL) if not str(c.get("archived") or "").strip()}


def _named(people: dict, name: str, but: str = "") -> list:
    n = " ".join(str(name or "").split()).lower()
    return [c for c in people.values()
            if c["contact_id"] != but and " ".join(str(c.get("full_name") or "").split()).lower() == n]


def options() -> list:
    """Picker options: every live contact, labelled so two people with one name can be told apart."""
    out = []
    for c in _live().values():
        name = (c.get("full_name") or "").strip()
        if not name:
            continue
        tail = (c.get("organisation") or c.get("primary_email") or c.get("account") or "").strip()
        out.append({"value": c["contact_id"], "label": f"{name} · {tail}" if tail else name})
    return sorted(out, key=lambda o: o["label"].lower())


def resolve(value, account: str = "", user: str = "", self_id: str = "") -> str:
    """The picker's value as a contact_id ("" to clear). Raises UserError when a typed name is
    ambiguous, or too short to be a person's name, rather than guess."""
    v = str(value or "").strip()
    if not v:
        return ""
    people = _live()
    if v in people:
        return v
    hits = _named(people, v, but=self_id)
    if len(hits) == 1:
        return hits[0]["contact_id"]
    if hits:
        raise UserError(f"{len(hits)} contacts are named {v!r}; pick the right one from the list")
    if len(v.split()) < 2:
        raise UserError(f"no contact named {v!r}; type their full name to create one")
    import server  # late: server imports this module
    acct = str(account or "").split(",")[0].strip()
    return server.saveRecord(user, {"table": "Contacts", "values": {"full_name": v, "account": acct}})["id"]


def _write(c: dict, pid: str, pname: str, user: str) -> None:
    """Set one contact's link and name copy, if either differs; change-logged."""
    changes = [{"field": f, "old": c.get(f) or "", "new": v}
               for f, v in (("partner_id", pid), ("partner", pname)) if (c.get(f) or "") != v]
    if changes:
        webdb.update_fields(_TBL, "contact_id", c["contact_id"], {"partner_id": pid, "partner": pname})
        webdb.log_change(_TBL, c["contact_id"], "partner-sync", user, changes)


def sync(contact_id: str, new_pid: str, old_pid: str = "", user: str = "") -> dict:
    """Reconcile `contact_id`'s partner link both ways, after its row has been saved.

    - the old partner (if it changed away): clear ITS back-link when it pointed to us.
    - the new partner: point it back at us; if it was paired with someone else, clear that
      someone else's back-link.
    - refresh the name copy on us and on the partner (covers a rename of either).
    Returns what moved, for tests and logging."""
    people = {c["contact_id"]: c for c in webdb.rows(_TBL)}
    me = people.get(contact_id)
    out = {"linked": "", "cleared": []}
    if not me:
        return out
    new_pid = (new_pid or "").strip()
    old_pid = (old_pid or "").strip()
    if new_pid == contact_id:
        new_pid = ""
    np = people.get(new_pid)
    _write(me, new_pid if np else "", (np.get("full_name") or "").strip() if np else "", user)
    if old_pid and old_pid != new_pid and old_pid in people:
        op = people[old_pid]
        if (op.get("partner_id") or "") == contact_id:
            _write(op, "", "", user)
            out["cleared"].append(old_pid)
    if np:
        prev = (np.get("partner_id") or "").strip()
        if prev and prev != contact_id and prev in people:
            third = people[prev]
            if (third.get("partner_id") or "") == new_pid:
                _write(third, "", "", user)
                out["cleared"].append(prev)
        _write(np, contact_id, (me.get("full_name") or "").strip(), user)
        out["linked"] = new_pid
    return out


def migrate(user: str = "partner-link-migration") -> dict:
    """Link each contact that has a partner NAME but no partner_id. Idempotent; writes only
    blank partner_ids. A name that matches one live contact links; when it matches several, the
    only one on the same account wins, else the only one already linked back to this contact
    (hence two passes); anything else is left as a name for a person to pick (reported in the
    return value, never guessed)."""
    people = _live()
    linked, unresolved = 0, []
    for _ in range(2):
        unresolved = []
        linked += _migrate_pass(people, unresolved, user)
    return {"linked": linked, "unresolved": unresolved}


def _migrate_pass(people: dict, unresolved: list, user: str) -> int:
    linked = 0
    for c in list(people.values()):
        name = (c.get("partner") or "").strip()
        if not name or (c.get("partner_id") or "").strip():
            continue
        hits = _named(people, name, but=c["contact_id"])
        if len(hits) > 1:
            mine = {a.strip().lower() for a in str(c.get("account") or "").split(",") if a.strip()}
            same = [h for h in hits
                    if mine & {a.strip().lower() for a in str(h.get("account") or "").split(",") if a.strip()}]
            hits = same if len(same) == 1 else hits
        if len(hits) > 1:
            back = [h for h in hits if (h.get("partner_id") or "") == c["contact_id"]]
            hits = back if len(back) == 1 else hits
        if len(hits) != 1:
            unresolved.append(c["contact_id"])
            continue
        p = hits[0]
        webdb.update_fields(_TBL, "contact_id", c["contact_id"], {"partner_id": p["contact_id"]})
        webdb.log_change(_TBL, c["contact_id"], "partner-sync", user,
                         [{"field": "partner_id", "old": "", "new": p["contact_id"]}])
        c["partner_id"] = p["contact_id"]
        linked += 1
        if not (p.get("partner") or "").strip() and not (p.get("partner_id") or "").strip():
            _write(p, c["contact_id"], (c.get("full_name") or "").strip(), user)
            p["partner_id"] = c["contact_id"]
    return linked
