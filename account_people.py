"""Who to talk to at an account — a contact's role on that account (Nov 2026).

THE PROBLEM. Drafting a thank-you round for organisations kept stopping on the same question:
who is the right person? One foundation has ~96 contacts in the CRM and nothing
said which four are the deal team; one corporate funder's thank-you goes to one named person; at one
individual donor's office you go through his EA. That knowledge lived in one person's head and in
whichever Claude session they last told, so it was asked again every time.

THE MODEL. Two places, both on the account:

  * `account_people` (this table) — one row per (account, contact, tag), with an optional
    one-line note ("book his time through her"). Tags are the fixed list in ROLES; adding one is
    a code change, on purpose, so the vocabulary stays small. They separate WHAT someone does in
    the decision (the six roles) from two markers on top (revised with 10 Nov 2026):
      roles:   decision_maker (approves / renews the money; also signs), executive_sponsor
               (senior backing, even if they don't run the grant), champion (inside advocate,
               e.g. a deal team), programme_csr (day-to-day, reporting, visits), ea
               (an executive assistant: the way in to someone; ea_links.py says whose), finance_compliance (receipts, UCs, FCRA paperwork).
      markers: lead (at most ONE per account: the person you go to first; setting it moves it),
               to_cultivate (someone the team wants to reach but doesn't know yet).
    A person can carry several tags (decision_maker + lead).
  * `accounts.reach_notes` — free text for everything that is not a tag ("Acme's gift came
    through the EA; the CFO is the relationship"). Edited inline on the account page
    (`_INLINE_EDIT["account"]`) and through the connector's agentPatch.

The thank-you / festival list for an organisation is derived, never stored: everyone tagged
with a THANK_YOU_ROLES role. finance_compliance is never on it; an ea is messaged
only when they are the only route to the person behind them.

Contacts link to accounts by NAME (`contacts.account` is a comma-separated name list), so a
tagged person need not be linked to the account; the account page shows them either way and
the connector preview warns when they are not.

Writes: `setAccountPerson` (website, editors) and `agent_rpc.agentSetAccountPeople` (the
connector: preview, then confirm). Both change-log onto the ACCOUNT row as field
`people:<role>`, so the account's history shows who was tagged and by whom.
"""
from __future__ import annotations

import sqlite3

import webdb

# Order = display order on the account page: the lead first, then the roles, then who to cultivate.
ROLES = {
    "lead": "Grant Lead",                          # marker: the one person you go to first
    "decision_maker": "Decision maker",            # approves or renews the money; signs
    "executive_sponsor": "Executive sponsor",      # senior backing, even if not running the grant
    "champion": "Champion",                        # inside advocate (a deal team)
    "programme_csr": "Programme / CSR",            # day-to-day, reporting, visits
    "ea": "EA",                                    # an executive assistant: the way in to someone
    "finance_compliance": "Finance / compliance",  # receipts, UCs, FCRA — never on thank-you lists
    "to_cultivate": "Cultivate as Individual Donor",  # marker: someone here to cultivate as an individual donor
}
MARKERS = {"lead", "to_cultivate"}
THANK_YOU_ROLES = {"decision_maker", "executive_sponsor", "champion", "programme_csr"}
_ORDER = {k: i for i, k in enumerate(ROLES)}
# Old keys still accepted on the way in (the role was `gatekeeper_ea` until 15 Dec 2026); `migrate`
# rewrites stored rows at startup.
_LEGACY = {"gatekeeper_ea": "ea"}

# The table is created from webdb.HUMAN_DDL["account_people"] (web-owned, so the nightly refresh leaves it).


def role_key(role) -> str:
    """'decision_maker' from 'decision_maker', 'Decision maker' or 'decision maker'; ValueError otherwise."""
    r = str(role or "").strip()
    r = _LEGACY.get(r, r)
    if r in ROLES:
        return r
    by_label = {v.lower(): k for k, v in ROLES.items()} | {k.replace("_", " "): k for k in ROLES}
    k = by_label.get(r.lower())
    if not k:
        raise ValueError(f"invalid role {role!r} (use one of: {', '.join(ROLES)})")
    return k


def _table(c) -> bool:
    return bool(c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='account_people'").fetchone())


def for_account(account_id) -> list[dict]:
    """The tagged people on one account, in ROLES order then name, with the contact's name,
    goes_by, email and title (blank when the contact has since gone)."""
    with webdb._conn() as c:
        if not _table(c):
            return []
        rows = c.execute(
            "SELECT p.contact_id, p.role, IFNULL(p.note,'') note, p.updated_by, p.updated_at, "
            "IFNULL(ct.full_name,'') full_name, IFNULL(ct.goes_by,'') goes_by, "
            "IFNULL(ct.primary_email,'') primary_email, IFNULL(ct.job_title,'') job_title, "
            "IFNULL(ct.account,'') contact_accounts, "
            # whom an EA assists (ea_links.py), so an ea says "EA to <name>"
            "IFNULL(ct.ea_to_contact_id,'') ea_to_contact_id, IFNULL(boss.full_name,'') ea_to_name "
            "FROM account_people p LEFT JOIN contacts ct ON ct.contact_id = p.contact_id "
            "LEFT JOIN contacts boss ON boss.contact_id = ct.ea_to_contact_id AND IFNULL(ct.ea_to_contact_id,'') <> '' "
            "WHERE p.account_id = ?", (account_id,)).fetchall()
    out = [dict(r) | {"role_label": ROLES.get(r["role"], r["role"])} for r in rows]
    thank = {x["contact_id"] for x in out if x["role"] in THANK_YOU_ROLES}
    for x in out:
        x["thank_you"] = x["contact_id"] in thank   # on the derived thank-you / festival list
    out.sort(key=lambda x: (_ORDER.get(x["role"], 99), x["full_name"].lower()))
    return out


def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can edit an account")


def apply(c, user, account_id, contact_id, role, on=True, note="") -> list[dict]:
    """Add/update (on) or remove one tag inside an open connection. Returns the change-log
    entries ([] when nothing changed). Setting `lead` takes it off whoever held it, since an
    account has at most one. Callers validate the account and contact first."""
    role = role_key(role)
    note = str(note or "").strip()
    old = c.execute("SELECT IFNULL(note,'') FROM account_people WHERE account_id=? AND contact_id=? AND role=?",
                    (account_id, contact_id, role)).fetchone()
    if on:
        if old is not None and old[0] == note:
            return []
        moved = []
        if role == "lead":
            for (prev,) in c.execute("SELECT contact_id FROM account_people WHERE account_id=? AND role='lead' "
                                     "AND contact_id<>?", (account_id, contact_id)).fetchall():
                c.execute("DELETE FROM account_people WHERE account_id=? AND contact_id=? AND role='lead'",
                          (account_id, prev))
                moved.append({"field": "people:lead", "old": prev, "new": ""})
        c.execute("INSERT INTO account_people (account_id, contact_id, role, note, updated_by, updated_at) "
                  "VALUES (?,?,?,?,?,?) ON CONFLICT(account_id, contact_id, role) DO UPDATE SET "
                  "note=excluded.note, updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                  (account_id, contact_id, role, note, user, webdb.now_iso()))
        new = contact_id + (f" ({note})" if note else "")
        return moved + [{"field": f"people:{role}",
                         "old": "" if old is None else contact_id + (f" ({old[0]})" if old[0] else ""), "new": new}]
    if old is None:
        return []
    c.execute("DELETE FROM account_people WHERE account_id=? AND contact_id=? AND role=?",
              (account_id, contact_id, role))
    return [{"field": f"people:{role}", "old": contact_id, "new": ""}]


def setAccountPerson(user, account_id, contact_id, role, on=True, note=""):
    """Tag (on=True, optional one-line note) or untag a contact's role on an account.
    Returns the account's full list, so the page redraws the card in place."""
    _editor(user)
    if not webdb.one("accounts", "account_id", account_id):
        raise ValueError("account not found")
    if not webdb.one("contacts", "contact_id", contact_id):
        raise ValueError("contact not found")
    webdb.ensure_schema()
    with webdb._conn() as c:
        ch = apply(c, user, account_id, contact_id, role, on, note)
    if ch:
        webdb.log_change("accounts", account_id, "edit", user, ch)
    return {"ok": True, "people": for_account(account_id)}


def setAccountPersonRole(user, account_id, contact_id, role=""):
    """The Role column on the account's Contacts tab: a contact's one role on the account (one of
    the six — the lead / to-cultivate markers are tagged separately), picked from a dropdown.
    Picking a role replaces whatever role they held there; "" clears it. The markers are left
    alone. The note moves with the person: a role they already held keeps its own note, a new
    one takes the note off the role it replaces. Returns the account's full list."""
    _editor(user)
    new = role_key(role) if str(role or "").strip() else ""
    if new in MARKERS:
        raise ValueError(f"{new!r} is a marker, not a role: tag it in Who to talk to")
    if not webdb.one("accounts", "account_id", account_id):
        raise ValueError("account not found")
    if not webdb.one("contacts", "contact_id", contact_id):
        raise ValueError("contact not found")
    webdb.ensure_schema()
    marks = tuple(MARKERS)
    with webdb._conn() as c:
        held = c.execute("SELECT role, IFNULL(note,'') FROM account_people WHERE account_id=? AND contact_id=? "
                         f"AND role NOT IN ({','.join('?' * len(marks))})",
                         (account_id, contact_id, *marks)).fetchall()
        notes = dict((r, n) for r, n in held)
        note = notes[new] if new in notes else next((n for n in notes.values() if n), "")
        ch = []
        for r in notes:
            if r != new:
                ch += apply(c, user, account_id, contact_id, r, False)
        if new:
            ch += apply(c, user, account_id, contact_id, new, True, note)
    if ch:
        webdb.log_change("accounts", account_id, "edit", user, ch)
    return {"ok": True, "people": for_account(account_id)}


def migrate() -> int:
    """Rewrite stored legacy role keys (gatekeeper_ea -> ea). Idempotent, upgrade-only; a row
    whose new key the person already holds on that account is dropped (the existing one wins)."""
    n = 0
    with webdb._conn() as c:
        if not _table(c):
            return 0
        for old, new in _LEGACY.items():
            n += c.execute("UPDATE OR IGNORE account_people SET role=? WHERE role=?", (new, old)).rowcount
            c.execute("DELETE FROM account_people WHERE role=?", (old,))
    return n


def merge_into(c, kind: str, dup_id: str, keeper_id: str) -> int:
    """Repoint a merged-away account ('account') or contact ('contact') at its keeper. A tag the
    keeper already holds stays one row (the keeper's note wins); the dup's leftovers are dropped
    so nothing points at a row that no longer exists. Merging two accounts that each had a lead
    keeps the keeper's."""
    col = {"account": "account_id", "contact": "contact_id"}[kind]
    try:
        if kind == "account" and c.execute("SELECT 1 FROM account_people WHERE account_id=? AND role='lead'",
                                           (keeper_id,)).fetchone():
            c.execute("DELETE FROM account_people WHERE account_id=? AND role='lead'", (dup_id,))
        n = c.execute(f"UPDATE OR IGNORE account_people SET {col}=? WHERE {col}=?", (keeper_id, dup_id)).rowcount
        c.execute(f"DELETE FROM account_people WHERE {col}=?", (dup_id,))
        return n
    except sqlite3.OperationalError:   # table not created yet on this DB
        return 0
