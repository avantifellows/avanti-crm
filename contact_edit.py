"""Edit a contact in place: one field at a time, straight on the contact page (Dec 2026).

The contact page used to show a person's details as text and keep the editing in a form behind an
"Edit" button. The page now edits everything itself, so it needs a save for ONE field that still
does what the form's save did around it. `saveRecord` cannot be that save: on an edit it writes the
full record, and blanks every field that is not sent.

`setContactField(contact_id, field, value, confirmed)` takes any field of the contact form
(server.SCHEMA["Contacts"]) and, for each, does the work that belongs with it:

  account, primary_email,   the contact's mail is filed again (email_rekey), so it reaches the right
  other_emails              account now rather than after the nightly run
  full_name                 tasks that name the contact move to the new name, and the partner's copy
                            of the name is refreshed (`rename`, shared with agentRenameContact)
  partner_id                both sides of the link, and anyone it displaces (partner_links.sync)
  ea_to_contact_id          ea_links.setContactEA
  institution               the typed name becomes institution_id
  geoname_id                resolved against the gazetteer
  linkedin                  must be a link to LinkedIn, stored with its https://
  enums and Yes / No        only an allowed value

Three saves stop and ask first. They answer {"needs_confirm": True, "message": …} with nothing
written, and go through when called again with confirmed=True:
  - an email address that is already on another live contact (couples do share one; more often it is
    the same person entered twice). The form never checked;
  - an institution, or a partner, that does not exist yet and would be created;
  - a partner who is already linked to someone else.

Editors only. Every change is logged on the contact as `edit`, with the value it had before (a
partner change as `partner-sync`, an institution as `set-institution`). Phone numbers are not here:
they are admin-only and stay with contact_phones.setContactPhone.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import contact_hygiene
import email_rekey
import gazetteer
import inline_log
import webdb
from apierrors import Forbidden, UserError

_TBL, _KEY = "contacts", "contact_id"
_ADDRESS = re.compile(r"[^@\s,;<>\"']+@[^@\s,;<>\"']+\.[^@\s,;<>\"']+")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _live(c: dict) -> bool:
    return not _s(c.get("archived"))


def _require_editor(user) -> None:
    import server
    if not server._is_editor(user):
        raise Forbidden("Only an editor can edit a contact")


def _ask(message: str) -> dict:
    return {"ok": False, "needs_confirm": True, "message": message}


def _write(me: dict, field: str, value: str, user: str) -> None:
    webdb.update_fields(_TBL, _KEY, me[_KEY], {field: value})
    webdb.log_change(_TBL, me[_KEY], "edit", user, [{"field": field, "old": _s(me.get(field)), "new": value}])


# --- what each field accepts ---------------------------------------------------------------

def _emails(value: str, several: bool) -> str:
    """The typed address(es), ", "-joined. Refuses what is not an address, or two in the main field."""
    parts = [p for p in re.split(r"[,;\s]+", value) if p]
    for p in parts:
        if not _ADDRESS.fullmatch(p):
            raise UserError(f"{p!r} is not an email address")
    if len(parts) > 1 and not several:
        raise UserError("Email holds one address; put the rest in Other emails")
    return ", ".join(dict.fromkeys(parts))


def _addresses(c: dict) -> set:
    return {a.lower() for f in ("primary_email", "other_emails") for a in _ADDRESS.findall(_s(c.get(f)))}


def _also_on(me: dict, value: str) -> list:
    """[(address, contact)]: other live contacts holding an address this save would add."""
    added = {a.lower() for a in _ADDRESS.findall(value)} - _addresses(me)
    return [(a, c) for c in webdb.rows(_TBL) if c[_KEY] != me[_KEY] and _live(c)
            for a in sorted(added & _addresses(c))] if added else []


def linkedin(value: str) -> str:
    """A LinkedIn link with its https://, or "" to clear. Anything else is refused: the page turns
    the value into a link, so it must be one."""
    if not value:
        return ""
    url = value if re.match(r"[a-z][a-z0-9+.-]*:", value, re.I) else "https://" + value.lstrip("/")
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        parts, host = None, ""
    if (not parts or parts.scheme.lower() not in ("http", "https") or re.search(r"\s", url)
            or not (host == "linkedin.com" or host.endswith(".linkedin.com")) or len(parts.path) < 2):
        raise UserError("That is not a LinkedIn link. Paste the profile's address, e.g. linkedin.com/in/name")
    return url


def _accounts(me: dict, value: str) -> str:
    """The comma-separated account list, each new name matched to a live account. A name already on
    the contact is kept as it is, so removing one account never trips over another."""
    import server
    have = server._acct_names(me)
    live = {_s(a.get("account_name")).lower(): _s(a.get("account_name")) for a in webdb.rows("accounts") if _live(a)}
    out = []
    for name in server._acct_names({"account": value}):
        got = name if name in have else live.get(name.lower())
        if not got:
            raise UserError(f"No live account is called {name!r}. Pick one from the list.")
        if got not in out:
            out.append(got)
    return ", ".join(out)


def _plain(me: dict, field: str, value: str) -> str:
    """The stored value of a field with nothing but its own rule."""
    import location_resolve
    import server
    spec = next(f for f in server.SCHEMA["Contacts"]["fields"] if f["name"] == field)
    if spec.get("enum") and value and value not in server._allowed_values(spec["enum"]):
        raise UserError(f"{spec['label']} cannot be {value!r} "
                        f"(allowed: {', '.join(server._allowed_values(spec['enum']))}, or blank)")
    if field == "linkedin":
        return linkedin(value)
    if field == "geoname_id":
        got = location_resolve.coerce(value)
        if got["note"]:
            raise UserError(f"No place called {value!r}. Pick one from the list, or write it in Location note.")
        return got["geoname_id"]
    return value


# --- fields that carry something with them ---------------------------------------------------

def tasks_naming(me: dict) -> list:
    """Ids of the tasks that name this contact (tasks.contact holds a full_name) on its accounts."""
    import server
    accounts = server._acct_names(me)
    q = "SELECT task_id FROM tasks WHERE contact = ?" + (
        f" AND account IN ({','.join('?' * len(accounts))})" if accounts else "")
    with webdb._conn() as c:
        return [r[0] for r in c.execute(q, [_s(me.get("full_name")), *accounts]).fetchall()]


def rename(user, me: dict, new: str) -> int:
    """Rename a contact, its tasks on its accounts and its partner's copy of the name. Returns how
    many tasks moved. The page and the connector's agentRenameContact both come through here."""
    import partner_links
    old, tasks = _s(me.get("full_name")), tasks_naming(me)
    _write(me, "full_name", new, user)
    for tid in tasks:
        webdb.update_fields("tasks", "task_id", tid, {"contact": new})
        webdb.log_change("tasks", tid, "rename-cascade", user, [{"field": "contact", "old": old, "new": new}])
    pid = _s(me.get("partner_id"))
    if pid:
        partner_links.sync(me[_KEY], pid, pid, user)
    return len(tasks)


def find_institution(name) -> str:
    """The institution_id whose legal name, domain or alias is `name` (any case), or ""."""
    import server
    low = _s(name).lower()
    for i in server._rows("institutions") if low else []:
        if low in {_s(x).lower() for x in (i.get("legal_name"), i.get("domain"), *_s(i.get("aliases")).split(","))}:
            return _s(i.get("institution_id"))
    return ""


def set_institution(user, contact_id, institution_id) -> dict:
    """Map (or clear) a contact's institution, logged with the one it had."""
    old = _s((webdb.one(_TBL, _KEY, contact_id) or {}).get("institution_id"))
    webdb.update_fields(_TBL, _KEY, contact_id, {"institution_id": institution_id or None})
    webdb.log_change(_TBL, contact_id, "set-institution", user,
                     [{"field": "institution_id", "old": old, "new": institution_id or "(cleared)"}])
    return {"ok": True}


def _set_institution_by_name(user, me: dict, name: str, confirmed: bool) -> dict:
    import server
    iid, created = find_institution(name), ""
    if name and not iid:
        if not confirmed:
            return _ask(f"There is no institution called “{name}” yet. Create it?")
        iid, created = server._resolve_institution(name, user)
    if iid != _s(me.get("institution_id")):
        set_institution(user, me[_KEY], iid)
    return {"value": iid, "created": created}


def _set_partner(user, me: dict, value: str, confirmed: bool) -> dict:
    import partner_links
    cid, name = me[_KEY], " ".join(value.split())
    people = {c[_KEY]: c for c in webdb.rows(_TBL) if _live(c)}
    known = value in people or partner_links._named(people, name, but=cid)
    if name and not known and len(name.split()) > 1 and not confirmed:
        return _ask(f"There is no contact called “{name}” yet. Create one on the same account and link them?")
    new, old = partner_links.resolve(value, me.get("account") or "", user, cid), _s(me.get("partner_id"))
    if new == cid:
        raise UserError("A contact cannot be their own partner")
    held = people.get(_s((people.get(new) or {}).get("partner_id")))
    if held and held[_KEY] != cid and not confirmed:
        return _ask(f"{people[new].get('full_name')} is linked to {held.get('full_name')} as partner. "
                    "Unlink them and link here instead?")
    partner_links.sync(cid, new, old, user)
    return {"value": new, "created": "" if known or not name else name}


# --- the RPCs --------------------------------------------------------------------------------

def setContactField(user, contact_id, field, value="", confirmed=False):
    """Save one field of a contact from its page, with everything that goes with it (see the module
    docstring). `field` is a field of the contact form; "" clears it, except the name. Answers
    {"ok": True, "value": what was stored, …} or, with nothing written, {"needs_confirm": True,
    "message": …}: call again with confirmed=True to go ahead. Only this field changes."""
    import ea_links
    import server
    _require_editor(user)
    if field not in {f["name"] for f in server.SCHEMA["Contacts"]["fields"] if not f.get("auto")}:
        raise UserError(f"{field} is not a field of a contact")
    me = webdb.one(_TBL, _KEY, _s(contact_id))
    if not me:
        raise UserError("This contact no longer exists (it may have been merged). Reload the page.")
    value, out = _s(value).replace("\r\n", "\n"), {}

    if field == "full_name":
        value = contact_hygiene.unquote_name(" ".join(value.split()))
        if not value:
            raise UserError("A contact needs a name")
        if value != _s(me.get("full_name")):
            out["tasks_carried"] = rename(user, me, value)
    elif field == "institution":
        out = _set_institution_by_name(user, me, value, confirmed)
    elif field == "partner_id":
        out = _set_partner(user, me, value, confirmed)
    elif field == "ea_to_contact_id":
        out["ea"] = ea_links.setContactEA(user, me[_KEY], value)
        value = (out["ea"]["ea_to"] or {}).get("id", "")
    else:
        if field in ("primary_email", "other_emails"):
            value = _emails(value, several=field == "other_emails")
            twins = [] if confirmed else _also_on(me, value)
            if twins:
                who = "; ".join(f"{a} is already on {c.get('full_name') or c[_KEY]}"
                                + (f" ({c['account']})" if _s(c.get("account")) else "") for a, c in twins[:3])
                return _ask(f"{who}. If they are the same person, merge them instead. Save it here too?")
        elif field == "account":
            value = _accounts(me, value)
        else:
            value = _plain(me, field, value)
        if value != _s(me.get(field)):
            _write(me, field, value, user)
            out["emails"] = email_rekey.on_contact_saved(me[_KEY], {field: value}, me)
    if field == "geoname_id":
        out["shown"] = gazetteer.display(value) or ""   # the place's name, as the page writes it
    return out if out.get("needs_confirm") else {"ok": True, "field": field, "value": value, **out}


def getContactChoices(user):
    """The names the contact page's Account and Institution boxes suggest: live accounts, and every
    institution. Asked once, when an editor first opens either box."""
    import server
    _require_editor(user)
    names = {_s(a.get("account_name")) for a in webdb.rows("accounts") if _live(a)} - {""}
    return {"accounts": sorted(names, key=str.lower), "institutions": server._combo_options("institution")}


def inline_write(table: str, key: str, row_id, field: str, value, user: str) -> None:
    """setInlineField's write for a contact: inline_log.write, then the contact's mail is filed again
    when an address changed. A list edit of an email used to leave the old mail where it was."""
    before = webdb.one(table, key, row_id) or {}
    inline_log.write(table, key, row_id, field, value, user)
    email_rekey.on_contact_saved(row_id, {field: value}, before)
