"""Edit an account in place: the fields only the full account form could change until Dec 2026.

WHY. The account page showed most fields and edited them where they stood, but the name, website
domain, Drive folder, location note, Discord channel and imported notes were in the "Edit account"
form only (22 Dec 2026: fields of the core view should be editable there). The page now
writes them one at a time through here, and the form is left for ADDING an account.

NOT BUILT ON saveRecord. On an edit saveRecord is full-record: a field that is not sent is blanked.
Each call here changes one field on one row and logs it with the value it had before, as the same
"edit" row the form wrote.

  renameAccount    the name. Grants, tasks, comms rows and contacts link to an account BY NAME, so
                   it does what the form does: account_names.check_unique, then
                   webdb.rename_account carries every one of them over.
  setAccountField  one of TEXT below, tidied and checked first. A refusal is a UserError whose words
                   the page shows beside the field, with the old value put back.
  own_fields       what the page puts in those boxes: the account's OWN stored values. The page's
                   `account.location_note` is not that (getDonorProfile borrows the first contact's
                   when the account has none), and a borrowed note must not be saved back as ours.

Archive and restore stay server.setArchived, the RPC the form used. FC/NFC is not here: an
account's comes from its grants (grant_fcra.py).
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

import account_names
import webdb
from apierrors import Forbidden, UserError

_HOST = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]")


def _account(user, account_id) -> dict:
    import server
    if not server._is_editor(user):
        raise Forbidden("Only an editor can change an account")
    row = webdb.one("accounts", "account_id", account_id)
    if not row:
        raise UserError("This account no longer exists (it may have been merged). Reload and try again.")
    return row


def _line(value, _account_id="") -> str:
    """One line of text: outer spaces off, inner line breaks and runs of spaces to one space."""
    return " ".join(str(value or "").split())


def _domain(value, _account_id="") -> str:
    """"https://www.example.org/about" or "asha@example.org" -> "example.org". Meetings, emails and
    contacts are filed on an account by this exact domain, so anything else would never match, and
    a free-mail one would file strangers."""
    import account_domains
    import calendar_match
    import link_profiles
    s = str(value or "").strip().lower()
    if not s:
        return ""
    d = re.sub(r"^[a-z][a-z0-9+.-]*://", "", s)
    d = re.split(r"[/?#]", d, maxsplit=1)[0].rsplit("@", 1)[-1].split(":", 1)[0]
    d = re.sub(r"^www\.", "", d).rstrip(".")
    if not _HOST.fullmatch(d):
        raise UserError(f"{str(value).strip()!r} is not a website domain. Enter one domain, such as example.org.")
    # Avanti's own domains are allowed: AF USA is itself an account.
    shared = (set(link_profiles.GENERIC_DOMAINS) | account_domains.PERSONAL) - calendar_match.OWN_DOMAINS
    if d in shared:
        raise UserError(f"{d} is shared by many people, so it can't stand for one account: "
                        "everyone who writes from it would be filed here.")
    return d


def _folder(value, account_id="") -> str:
    """A web link, "https://" added when it was left out. Other schemes are refused: the page opens it."""
    s = str(value or "").strip()
    if s and not re.match(r"[a-z][a-z0-9+.-]*:", s, re.I):
        s = "https://" + s
    if s:
        try:
            u = urlsplit(s)
            host = (u.hostname or "").lower()
        except ValueError:
            u, host = None, ""
        if not u or u.scheme.lower() not in ("http", "https") or not _HOST.fullmatch(host) or re.search(r"[\s\"'<>\\]", s):
            raise UserError("That is not a link. Paste the folder's full address, starting with https://")
    # webdb._migrate_repoint_donor_folder_links puts these back every time the server or a job starts.
    import drive_config
    root = drive_config.donor_roots().get(account_id)
    if root and root not in s:
        raise UserError("This donor's Drive folder is fixed in the CRM's configuration, so a change here "
                        "would be undone within the hour. Ask an admin to change it there.")
    return s


def _notes(value, _account_id="") -> str:
    return str(value or "").replace("\r\n", "\n").strip()


# column -> how a typed value is tidied, or refused
TEXT = {"domain": _domain, "folder_link": _folder, "location_note": _line, "discord_channel": _line,
        "notes": _notes}


def own_fields(account_id) -> dict:
    """The stored value of each field above, "" when blank."""
    row = webdb.one("accounts", "account_id", account_id) or {}
    return {f: str(row.get(f) or "") for f in TEXT}


def setAccountField(user, account_id, field, value):
    """Change one text field on an account from its page: domain, folder_link, location_note,
    discord_channel or notes (the imported ones). Returns the stored value. From Claude use
    agentPatch, which previews first."""
    row = _account(user, account_id)
    if field not in TEXT:
        raise UserError(f"{field} can't be changed here")
    new, old = TEXT[field](value, account_id), str(row.get(field) or "")
    if new != old:
        webdb.update_fields("accounts", "account_id", account_id, {field: new})
        webdb.log_change("accounts", account_id, "edit", user, [{"field": field, "old": old, "new": new}])
    return {"ok": True, "field": field, "value": new, "changed": new != old}


def renameAccount(user, account_id, name):
    """Rename an account and carry every grant, task, comms row and contact that names it. A blank
    name, a comma, or a name another account has (archived ones included) is refused. From Claude
    use agentPatch, which previews first."""
    row = _account(user, account_id)
    if not _line(name):
        raise UserError("An account needs a name")
    new, old = account_names.check_unique(_line(name), account_id), str(row.get("account_name") or "")
    if new == old:
        return {"ok": True, "value": new, "changed": False, "links": 0}
    webdb.update_fields("accounts", "account_id", account_id, {"account_name": new})
    webdb.log_change("accounts", account_id, "edit", user, [{"field": "account_name", "old": old, "new": new}])
    n = webdb.rename_account(old, new) if old else 0
    if old:
        webdb.log_change("accounts", account_id, "rename-cascade", user,
                         [{"field": "refs", "old": old, "new": f"{new} ({n} rows)"}])
    return {"ok": True, "value": new, "changed": True, "links": n}
