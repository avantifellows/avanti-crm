"""People at a company who are donors or prospects in their own right (Dec 2026).

A company we raise from has two kinds of people. Some run its grants, and belong on the company's
account. Others might give their own money. Those were contacts on the company's account too, so
their next steps sat on the company and none of them could be seen as a prospect.

The rule: a person worth their own ask has their own Individual account, linked to the same
INSTITUTION as the company. The institution ties them together; the company's account keeps only
the people and tasks that are about the company. Three parts:

  makeIndividualAccount   the contact page's "Make individual account". Called without confirm it
                          writes nothing and says what would happen. It makes the account (or uses
                          the Individual account that already has the person's name), links it to the
                          institution, moves the contact and the tasks about them, and carries over
                          the company's FR and board POC. Every write is logged as the page's own
                          edits are. No ask is created: that stays the account page's step.
  for_account             the account page's institution, and on a company the people there who have
                          an account, each with their stage, next step and owner.
  task_account            where a NEW task goes: one made on a company about a person who has their
                          own account goes to that account. A person who is still a contact on the
                          company works with us on its grants, so a task about them stays there, and
                          so does any task tied to a grant.

link_orphan_contacts (nightly) asks taken_off() before it links a contact by email domain, so it
never puts a person back on an account that someone took them off.
"""
from __future__ import annotations

import re

import account_names
import email_rekey
import task_states
import webdb
from apierrors import Forbidden, UserError


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _live(r: dict) -> bool:
    return not _s(r.get("archived"))


def _names(c: dict) -> list:
    import server
    return server._acct_names(c)


def _is_person(a: dict) -> bool:
    return _s(a.get("type")) == "Individual"


# --- the account page ------------------------------------------------------------------------

def for_account(acc: dict) -> dict | None:
    """The account's institution, or None. `people` (a company's page only) = the live Individual
    accounts linked to it, furthest stage first; `no_account` = how many contacts at the institution
    are on no account at all. A person's own page never lists their colleagues."""
    import contact_segments
    import donor_renewal
    import giving_history
    import server
    iid = _s(acc.get("institution_id"))
    inst = webdb.one("institutions", "institution_id", iid) if iid else None
    if not inst:
        return None
    out = {"institution_id": iid, "legal_name": _s(inst.get("legal_name")), "domain": _s(inst.get("domain")),
           "member_count": 0, "people": [], "no_account": 0}
    if _is_person(acc):
        return out
    accts = server._rows("accounts")
    here = [a for a in accts if _s(a.get("institution_id")) == iid and _live(a)
            and a.get("account_id") != acc.get("account_id")]
    people = [a for a in here if _is_person(a)]
    out["member_count"] = len(here)
    out["no_account"] = sum(1 for c in webdb.rows("contacts") if _s(c.get("institution_id")) == iid
                            and _live(c) and not _names(c))
    if not people:
        return out
    by_name = contact_segments.live_grants(server._rows("grants"))
    aids = {a["account_id"] for a in people}
    gave = donor_renewal.index(server._donations(), aids)
    steps = giving_history.next_steps(accts, aids)
    for a in people:
        aid = a["account_id"]
        out["people"].append({
            "account_id": aid, "account_name": _s(a.get("account_name")), "fr_poc": _s(a.get("fr_poc")),
            "stage": contact_segments.stage_for(a, by_name.get(a.get("account_name") or "", []), gave.get(aid)),
            "next_step": steps.get(aid)})
    rank = {s: i for i, s in enumerate(("Committed", "Pipeline", "Cultivation", "Renewals", "Lapsed"))}
    out["people"].sort(key=lambda p: (rank.get(p["stage"], 9), not p["next_step"], p["account_name"].lower()))
    return out


# --- a new task ------------------------------------------------------------------------------

def task_account(fields: dict) -> str:
    """The account a new task belongs on (see the module docstring): fields["account"], unless that is
    a company and the task's contact has their own account at the same institution."""
    name, who = _s(fields.get("account")), _s(fields.get("contact"))
    if not name or not who or _s(fields.get("grant")):
        return name
    accts = [a for a in webdb.rows("accounts") if _live(a)]
    company = next((a for a in accts if a.get("account_name") == name), None)
    iid = _s((company or {}).get("institution_id"))
    if not iid or _is_person(company):
        return name
    own = {a["account_name"] for a in accts if _is_person(a) and _s(a.get("institution_id")) == iid}
    found = set()
    for c in webdb.rows("contacts", "full_name = ?", (who,)):   # a task names its contact, it holds no id
        if _live(c):
            on = _names(c)
            if name in on:
                return name
            found |= own & set(on)
    return found.pop() if len(found) == 1 else name


# --- the nightly link by email domain ----------------------------------------------------------

def taken_off() -> set:
    """{(contact_id, account name)}: the accounts a person was taken off, and not put back on since."""
    out = set()
    with webdb._conn() as c:
        for cid, old, new in c.execute("SELECT row_id, old, new FROM changelog WHERE table_name='contacts' "
                                       "AND field='account' ORDER BY rowid"):
            was, now = set(_names({"account": old})), set(_names({"account": new}))
            out |= {(cid, n) for n in was - now}
            out -= {(cid, n) for n in now}
    return out


# --- a contact becomes a prospect of their own -------------------------------------------------

def _tasks_about(who: str, companies: list) -> list:
    """The open tasks on these accounts that are about this person: they are the task's contact, or
    its title has their full name. A task tied to a grant is the company's, so it is left out."""
    named = re.compile(r"(?<!\w)" + re.escape(who) + r"(?!\w)", re.I)
    return [{"task_id": t["task_id"], "title": _s(t.get("title")), "account": _s(t.get("account")),
             "deadline": _s(t.get("deadline"))[:10]}
            for t in webdb.rows("tasks") if _s(t.get("account")) in companies
            and task_states.is_open(t.get("status")) and not _s(t.get("grant"))
            and (_s(t.get("contact")).lower() == who.lower() or named.search(_s(t.get("title"))))]


def _works_here(cid: str, companies: list) -> bool:
    """Do they hold a role on one of these accounts, beyond "Cultivate as Individual Donor"?"""
    ids = {a["account_id"] for a in companies}
    return any(p.get("contact_id") == cid and p.get("account_id") in ids and p.get("role") != "to_cultivate"
               for p in webdb.rows("account_people"))


def makeIndividualAccount(user, contact_id, name="", task_ids=None, keep=None, confirm=False):
    """Give a contact at a company their own Individual account, linked to the company's institution, and
    move them and the open tasks about them to it. Editors only. confirm=False writes nothing and
    returns the plan: the name, whether that account exists already, the institution, the tasks, and
    `keep` (stay a contact on the company too; the default for someone with a role there). With
    confirm=True: task_ids = the tasks to move (None = all of the plan's), keep = true or false."""
    import server
    if not server._is_editor(user):
        raise Forbidden("Only an editor can make an account")
    cid = _s(contact_id)
    me = webdb.one("contacts", "contact_id", cid)
    if not me:
        raise UserError("This contact no longer exists (it may have been merged). Reload the page.")
    accts = [a for a in webdb.rows("accounts") if _live(a)]
    on = [a for a in accts if a.get("account_name") in _names(me)]
    mine = next((a for a in on if _is_person(a)), None)
    if mine:
        raise UserError(f"{me.get('full_name')} already has an individual account: {mine['account_name']}")
    who = _s(me.get("full_name"))
    name = account_names.check(_s(name) or who)
    if not name:
        raise UserError("The account needs a name")
    have = next((a for a in accts if _s(a.get("account_name")).lower() == name.lower()), None)
    if have and not _is_person(have):
        raise UserError(f"{have['account_name']} is already the name of an account that is not a person's")

    # The institution: the contact's own, else the company's, else the one with the company's name.
    companies = [a["account_name"] for a in on]
    first = on[0] if on else {}
    iid = _s(me.get("institution_id")) or next((_s(a.get("institution_id")) for a in on
                                                if _s(a.get("institution_id"))), "")
    inst = webdb.one("institutions", "institution_id", iid) if iid else None
    inst_name = server._inst_label(inst) or _s(first.get("account_name"))
    # Who looks after them: the contact's own owner, else the company's.
    boss = first or next((a for a in accts if iid and _s(a.get("institution_id")) == iid and not _is_person(a)), {})
    tasks = _tasks_about(who, companies)
    plan = {"name": have["account_name"] if have else name, "existing": have["account_id"] if have else "",
            "institution": inst_name, "companies": companies, "tasks": tasks, "keep": _works_here(cid, on)}
    if confirm is not True:
        return {"ok": False, "needs_confirm": True, **plan}

    keep = plan["keep"] if keep is None else bool(keep)
    if have:
        aid, name = have["account_id"], have["account_name"]
    else:
        aid = server.saveRecord(user, {"table": "Accounts", "values": {
            "account_name": name, "type": "Individual", "fr_poc": _s(me.get("owner")) or _s(boss.get("fr_poc")),
            "board_poc": _s(me.get("board_poc")) or _s(boss.get("board_poc"))}})["id"]
    if not inst and inst_name:   # a company with no institution yet: there must be one to link them by
        iid = server._resolve_institution(inst_name, user)[0]
    if iid and first and not _s(first.get("institution_id")):
        server.setAccountInstitution(user, first["account_id"], iid)
    if iid and not _s((have or {}).get("institution_id")):
        server.setAccountInstitution(user, aid, iid)
    if iid and iid != _s(me.get("institution_id")):
        server.setContactInstitution(user, cid, iid)
    # Their own account first: mail from their address is filed on the first account a contact has.
    new = ", ".join([name] + (_names(me) if keep else []))
    webdb.update_fields("contacts", "contact_id", cid, {"account": new})
    webdb.log_change("contacts", cid, "own-account", user,
                     [{"field": "account", "old": _s(me.get("account")), "new": new}])
    want = None if task_ids is None else set(task_ids)
    moved = [t for t in tasks if want is None or t["task_id"] in want]
    for t in moved:
        webdb.update_fields("tasks", "task_id", t["task_id"], {"account": name})
        webdb.log_change("tasks", t["task_id"], "edit", user, [{"field": "account", "old": t["account"], "new": name}])
    return {"ok": True, "account_id": aid, "account_name": name, "tasks_moved": len(moved),
            "emails": email_rekey.on_contact_saved(cid, {"account": new}, me)}
