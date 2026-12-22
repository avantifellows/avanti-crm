"""Two rare changes to a grant, each behind a confirmation: moving it to another account, and
changing its code once won (Dec 2026, "edit in place", PR 3).

WHY. Every other field of a grant edits in place on its page. These two sat behind the Edit form
because one save there had effects nobody was shown: the form changed `grants.account` and nothing
else, so the grant's tasks, reports, meetings and gifts stayed on the old account.

WHAT A MOVE CARRIES. A grant names its account (`grants.account` is the account's NAME); most of
what hangs off a grant holds the account as well. One transaction moves all of it:
    grants.account              the grant
    tasks.account               its tasks (flag_tasks.tasks_of decides which are its own)
    donations                   the gifts linked to it (donations.grant_id): account_id, account_name,
                                donor_name when it was the old account's name, and contact_id unless
                                that person is on the new account too. A gift may only pay a grant of
                                its own account (donation_grants.py), so it goes along or the move is
                                refused; it is never left behind. tag_source becomes manual_ui, so a
                                re-import does not put it back.
    reporting_timelines, grant_meetings, comms_engagements, donor_files, flag_suppressions
WHAT STAYS. The old account's contacts, notes and other gifts; the grant's code (so the Budget app
still matches it), amounts, payout schedule, dates, documents and Drive folder.
WHAT WORKS ITSELF OUT AGAIN. Both accounts' stages, and FR POC / Board POC, which are the account's.

WHAT REFUSES A MOVE. blocks() below; every reason is listed at once, in words that say what to do.
A receipt already made out to the old donor, a renewal link to a grant that stays behind, and a
name that would leave two grants' tasks indistinguishable are the ones to expect.

WHO CALLS IT. The website: getGrantMove (what would happen) then moveGrant, which needs the
preview's `if_unchanged`, so what was confirmed is what is written. The connector changes a grant's
account through agentPatch, which uses plan() / apply() / log() here behind its money confirmation.
server.saveRecord refuses to change it on an edit (account_on_save). The code: getGrantCodeChange,
then changeGrantCode, through grant_guards.apply_code like every other code write.
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter

import corpus
import donation_grants
import flag_tasks
import grant_guards
import grant_renewals
import webdb
from apierrors import UserError
from formatting import fmt_money

CASCADE = "move-cascade"      # the change-log action on every record carried along
MOVE = "move"                 # ... and on the grant itself
_RECEIPT = ("receipt_no", "receipt_link", "receipt_sent_at", "ack_receipt_no", "ack_receipt_link",
            "ack_receipt_sent_at")
# Tables that hold the grant's id and the account's: (table, key, id column, name column).
_BY_GRANT = (("reporting_timelines", "reporting_id", "account_id", ""),
             ("grant_meetings", "meeting_id", "account_id", ""),
             ("comms_engagements", "engagement_id", "account_id", "account"),
             ("donor_files", "file_id", "acc_id", "donor"),
             ("flag_suppressions", "suppression_id", "account_id", ""))
_WORD = {"tasks": ("task", "tasks"), "donations": ("gift", "gifts"),
         "reporting_timelines": ("report", "reports"), "grant_meetings": ("meeting", "meetings"),
         "comms_engagements": ("comms item", "comms items"), "donor_files": ("donor file", "donor files"),
         "flag_suppressions": ("switched-off flag", "switched-off flags")}


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can move a grant or change its code")


def _grant(grant_id) -> dict:
    g = webdb.one("grants", "grant_id", _s(grant_id))
    if not g:
        raise UserError("This grant no longer exists. Reload the page.")
    return g


def _name(g: dict) -> str:
    return _s(g.get("grant_name")) or _s(g.get("grant_code")) or _s(g.get("grant_id"))


def _n(table: str, n: int) -> str:
    return f"{n} {_WORD[table][n != 1]}"


def _names(rows: list[dict]) -> str:
    return ", ".join(f"“{_name(g)}”" for g in rows)


def _account_named(name: str) -> dict:
    """The account a grant names. A live one first: an archived account may share the name."""
    rows = webdb.rows("accounts", "account_name=?", (name,)) if name else []
    return next((a for a in rows if not _s(a.get("archived"))), rows[0] if rows else {})


# --- the plan: every write, and every reason not to ---------------------------------------------

def plan(g: dict, to: dict, name: str = "") -> dict:
    """What moving grant row `g` to account row `to` would do. `name` is the grant's new name when
    the same save renames it. Writes nothing.

    {from, to, writes: [(table, key, id, {field: (old, new)})], counts: {table: n}, gifts, blocks}"""
    old = _account_named(_s(g.get("account")))
    p = {"grant": g, "from": {"id": _s(old.get("account_id")), "name": _s(g.get("account"))},
         "to": {"id": _s(to.get("account_id")), "name": _s(to.get("account_name"))},
         "from_row": old, "to_row": to}
    gid, src, dst = _s(g.get("grant_id")), p["from"], p["to"]
    tasks = flag_tasks.tasks_of(g)
    gifts = webdb.rows("donations", "grant_id=?", (gid,))
    p["blocks"] = blocks(p, tasks, gifts, name or _s(g.get("grant_name")))
    writes = [("grants", "grant_id", gid, {"account": (src["name"], dst["name"])})]
    writes += [("tasks", "task_id", t["task_id"], {"account": (_s(t.get("account")), dst["name"])}) for t in tasks]
    writes += [("donations", "donation_id", d["donation_id"], _gift(d, p)) for d in gifts]
    for table, key, idcol, namecol in _BY_GRANT:
        for r in webdb.rows(table, "grant_id=?", (gid,)):
            f = {idcol: (_s(r.get(idcol)), dst["id"])}
            if namecol:
                f[namecol] = (_s(r.get(namecol)), dst["name"])
            writes.append((table, key, r[key], f))
    p["writes"] = [(t, k, i, ch) for t, k, i, f in writes
                   if (ch := {c: v for c, v in f.items() if v[0] != v[1]})]
    p["gifts"] = gifts
    p["counts"] = dict(Counter(t for t, *_ in p["writes"] if t != "grants"))
    return p


def _gift(d: dict, p: dict) -> dict:
    """A linked gift's fields on the new account."""
    src, dst = p["from"], p["to"]
    f = {"account_id": (_s(d.get("account_id")), dst["id"]),
         "account_name": (_s(d.get("account_name")), dst["name"])}
    if _s(d.get("donor_name")) == src["name"]:       # it was the account's name, not a payer's own
        f["donor_name"] = (src["name"], dst["name"])
    cid = _s(d.get("contact_id"))
    if cid:
        c = webdb.one("contacts", "contact_id", cid) or {}
        on = {a.strip().lower() for a in _s(c.get("account")).split(",")}
        if dst["name"].lower() not in on:            # same pairing rule as Bank Recon's mapDonation
            f["contact_id"] = (cid, webdb.resolve_contact_for_account(dst["id"]) or "")
    if any(a != b for a, b in f.values()):
        f["tag_source"] = (_s(d.get("tag_source")), "manual_ui")
    return f


def blocks(p: dict, tasks: list, gifts: list, name: str) -> list[str]:
    """Every reason this grant cannot move to that account, in words. [] when it can."""
    g, src, dst = p["grant"], p["from"], p["to"]
    gid, out = _s(g.get("grant_id")), []
    if _s(g.get("archived")):
        out.append("This grant is archived. Unarchive it first.")
    if not dst["id"] or not dst["name"]:
        return out + ["Pick the account to move it to."]
    if _s(p["to_row"].get("archived")):
        out.append(f"{dst['name']} is archived. Unarchive the account first, or pick another.")
    if src["name"] == dst["name"]:
        return out + [f"This grant is already on {dst['name']}."]
    if len(webdb.rows("accounts", "account_name=? AND IFNULL(archived,'')=''", (dst["name"],))) > 1:
        out.append(f"Two accounts are called {dst['name']}, and a grant finds its account by name. "
                   "Merge or rename one first.")

    # Tasks find their grant by its name and account, so two grants of one name on one account
    # cannot be told apart.
    grants = [x for x in webdb.rows("grants") if x.get("grant_id") != gid]
    if any(_s(x.get("account")) == dst["name"] and _s(x.get("grant_name")) == name for x in grants):
        out.append(f"{dst['name']} already has a grant called “{name}”, so their tasks would mix. "
                   "Rename one of the two first.")
    if any(_s(t.get("grant")) != gid for t in tasks) and any(
            _s(x.get("account")) == src["name"] and _s(x.get("grant_name")) == _s(g.get("grant_name")) for x in grants):
        out.append(f"{src['name']} has another grant called “{_name(g)}”, so its tasks cannot be told "
                   "from this one's. Rename one of the two first.")

    # A renewal continues a grant of the same account (grant_renewals.setRenews).
    stay = [x for x in grants if _s(x.get("account")) != dst["name"]]
    before = [x for x in stay if x.get("grant_id") == _s(g.get("renews_grant_id"))]
    after = [x for x in stay if _s(x.get("renews_grant_id")) == gid]
    if before:
        out.append(f"It renews {_names(before)}, which is on another account. Clear “Renews” under Renewal first.")
    if after:
        out.append(f"{_names(after)} renews it, and is on another account. Clear “Renews” on that grant first.")

    receipted = [d for d in gifts if any(_s(d.get(c)) for c in _RECEIPT)]
    if receipted:
        n = len(receipted)
        out.append(f"{n} gift{'s' if n > 1 else ''} linked to it already {'have receipts' if n > 1 else 'has a receipt'} "
                   f"made out to {src['name']} ({_total(receipted)}). A receipt cannot change donor: take "
                   f"{'them' if n > 1 else 'it'} off the grant under Committed and received first.")
    elsewhere = [d for d in gifts if _s(d.get("account_id")) not in ("", src["id"], dst["id"])]
    if elsewhere:
        n = len(elsewhere)
        out.append(f"{n} gift{'s' if n > 1 else ''} linked to it {'are' if n > 1 else 'is'} on a third account "
                   f"({_total(elsewhere)}). Fix that on Bank Recon first.")
    if gid == donation_grants.transfer_grant():
        out.append("The nightly import links AF USA's transfers to this grant, so it has to stay on AF USA's account.")
    if corpus.is_interest(g) and not webdb.rows(
            "donations", "account_id=? AND tag_type=?", (dst["id"], corpus.CORPUS_TAG)):
        out.append(f"It records the interest on a corpus gift, and {dst['name']} has no corpus gift. "
                   "Move the corpus gift on Bank Recon first.")
    return out


def _total(gifts: list) -> str:
    """The gifts' amounts, one total per currency."""
    by: dict = {}
    for d in gifts:
        try:
            v = float(_s(d.get("amount")).replace(",", "") or 0)
        except ValueError:
            raise UserError(f"Gift {d.get('donation_id')} has an amount that is not a number. Fix it on Bank Recon first.") from None
        cur = _s(d.get("currency")) or "INR"
        by[cur] = by.get(cur, 0.0) + v
    return " + ".join(fmt_money(v, c) for c, v in sorted(by.items()) if v) or "no amount"


def carried(p: dict) -> str:
    """'3 tasks, 1 gift', for the log and the toast. '' when nothing hangs off the grant."""
    return ", ".join(_n(t, p["counts"][t]) for t in _WORD if p["counts"].get(t))


def describe(p: dict) -> dict:
    """The confirmation's words: what moves, what stays, what changes by itself, what stops it."""
    import grant_fcra
    import server
    g, src, dst = p["grant"], p["from"], p["to"]
    old, new = p["from_row"], p["to_row"]
    n, moves = p["counts"], []
    if n.get("tasks"):
        moves.append(f"{_n('tasks', n['tasks'])}, open and closed")
    if n.get("donations"):
        moves.append(f"{_n('donations', n['donations'])} linked to it ({_total(p['gifts'])}): from now on "
                     f"{dst['name']}'s giving, not {src['name']}'s")
    moves += [_n(t, n[t]) for t in ("reporting_timelines", "grant_meetings", "comms_engagements") if n.get(t)]
    if n.get("donor_files"):
        moves.append(f"{_n('donor_files', n['donor_files'])} on the Donor Files list (in Drive they stay where they are)")
    if n.get("flag_suppressions"):
        moves.append(_n("flag_suppressions", n["flag_suppressions"]))
    code = _s(g.get("grant_code"))
    stays = [f"{src['name'] or 'The old account'}'s contacts, notes and other gifts",
             (f"The grant code {code}, so the Budget app still matches it" if code else "")]
    who = server._team_name_map()
    after = []
    for lab, col in (("FR POC", "fr_poc"), ("Board POC", "board_poc")):
        a, b = _s(old.get(col)), _s(new.get(col))
        if a != b:
            after.append(f"{lab}: {who.get(a, a) or 'nobody'} → {who.get(b, b) or 'nobody'} (it is the account's)")
    a, b = grant_fcra.for_grant(g, old), grant_fcra.for_grant(g, new)
    if a != b:
        after.append(f"FC / NFC: {a or 'blank'} → {b or 'blank'} (blank on the grant, so it reads the account's)")
    m0, m1 = grant_renewals.is_mirror(g, src["id"]), grant_renewals.is_mirror(g, dst["id"])
    if m0 != m1:
        after.append("It will count as US-raised money passed to AF India, not as a new commitment" if m1 else
                     "It will count as a commitment from this donor, no longer as US-raised money passed to AF India")
    after.append("Both accounts' stages, worked out from the grants and gifts each one holds")
    return {"moves": moves, "stays": [x for x in stays if x], "after": after, "blocks": p["blocks"],
            "if_unchanged": fingerprint(p)}


def fingerprint(p: dict) -> str:
    """Binds a confirmation to the exact writes and refusals it was shown."""
    return hashlib.sha256(json.dumps([p["to"], p["writes"], p["blocks"]], sort_keys=True).encode()).hexdigest()[:16]


# --- writing it ----------------------------------------------------------------------------------

def refuse(p: dict) -> None:
    if p["blocks"]:
        raise UserError("This grant cannot move yet. " + " ".join(p["blocks"]))


def apply(c, p: dict, user: str) -> None:
    """Every write of the plan, in the caller's transaction."""
    refuse(p)
    now = webdb.now_iso()
    for table, key, rid, f in p["writes"]:
        vals = {col: new for col, (_, new) in f.items()}
        if table == "donations":
            vals.update(tagged_by=user, tagged_at=now)
        sets = ", ".join(f'"{col}" = ?' for col in vals)
        if c.execute(f'UPDATE "{table}" SET {sets} WHERE "{key}" = ?', [*vals.values(), rid]).rowcount != 1:
            raise UserError("Something on this grant changed while it was being moved. Nothing was written: try again.")


def log(p: dict, user: str) -> None:
    """After the commit: the grant's own row says what went with it; each record carried is logged
    with its old values."""
    for table, _, rid, f in p["writes"]:
        rows = [{"field": col, "old": old, "new": new} for col, (old, new) in f.items()]
        if table == "grants":
            rows.append({"field": "carried", "old": "", "new": carried(p)})
        webdb.log_change(table, str(rid), MOVE if table == "grants" else CASCADE, user, rows)
    if p["counts"].get("donor_files"):
        webdb.export_donor_files_to_parquet()      # or the moved rows die on the next reseed


def past_accounts(grant_id: str) -> list[str]:
    """The accounts a grant was on before its moves (grant_log looks for its deleted tasks there)."""
    return [_s(r.get("old")) for r in webdb.rows(
        "changelog", "table_name='grants' AND row_id=? AND action=? AND field='account'", (grant_id, MOVE))
        if _s(r.get("old"))]


def account_on_save(old: dict, sent: dict) -> str:
    """The account server.saveRecord stores when it edits a grant: the one it has. A payload without the
    field keeps it (it used to be blanked); one that changes it is refused, because the save writes that
    one column and leaves the tasks and gifts behind."""
    if "account" in sent and _s(sent["account"]) != _s(old.get("account")):
        raise UserError("A grant's account is changed on its page: Details, Move to another account.")
    return old.get("account") or ""


# --- the RPCs -------------------------------------------------------------------------------------

def _to(account_id) -> dict:
    a = webdb.one("accounts", "account_id", _s(account_id))
    if not a:
        raise UserError("That account no longer exists. Search for it again.")
    return a


def getGrantMove(user, grant_id, account_id):
    """What moving this grant to that account would do. Writes nothing."""
    _editor(user)
    p = plan(_grant(grant_id), _to(account_id))
    g = p["grant"]
    return {"grant": {"id": g["grant_id"], "name": _name(g), "code": _s(g.get("grant_code"))},
            "from": p["from"], "to": p["to"], **describe(p)}


def moveGrant(user, grant_id, account_id, if_unchanged):
    """Move a grant, and what hangs off it, to another account. `if_unchanged` is getGrantMove's:
    if anything it listed has changed since, nothing is written."""
    _editor(user)
    with webdb._conn() as c:
        c.execute("BEGIN IMMEDIATE")          # plan and write under one lock
        p = plan(_grant(grant_id), _to(account_id))
        refuse(p)
        if _s(if_unchanged) != fingerprint(p):
            raise UserError("Something on this grant changed since you opened this. Nothing was moved: look again.")
        apply(c, p, user)
    log(p, user)
    return {"ok": True, "account_id": p["to"]["id"], "account": p["to"]["name"], "carried": carried(p)}


def _in_budget_app(code: str) -> bool:
    """The Budget app has this code: in the daily pull, or among the line items."""
    import budget_utilisation
    return bool(code) and (budget_utilisation.for_grant(code)["found"]
                           or grant_guards.key(code) in (grant_guards.budget_codes() or ()))


def getGrantCodeChange(user, grant_id, code):
    """What giving this grant another code would do. Checks the code, writes nothing."""
    _editor(user)
    import org_config
    g, new = _code_ok(grant_id, code)
    old = _s(g.get("grant_code"))
    same = grant_guards.key(old) == grant_guards.key(new)      # only its case differs: codes match in any case
    had, has = not same and _in_budget_app(old), not same and _in_budget_app(new)
    notes = []
    if had and not has:
        notes.append(f"The Budget app holds this grant as {old}. Until its code is changed there too, this grant "
                     "shows no actuals, projections or line items, and its budget flags fire.")
    elif has:
        notes.append(f"The Budget app already has {new}: this grant will show that code's budget.")
    elif not same:
        notes.append(f"The Budget app has neither {old or 'the old code'} nor {new} today, so no budget figures change.")
    if not same and grant_guards.key(old) == grant_guards.key(
            org_config.get("afusa_transfer_grant_code", donation_grants._DEFAULT_TRANSFER_GRANT)):
        notes.append("The nightly import finds this grant by its code to link AF USA's transfers. Until an admin "
                     "sets the new code there, new transfers arrive unlinked.")
    parked = [x for x in webdb.rows("grants") if x["grant_id"] in
              {i for i, _ in grant_guards.park_plan(webdb.rows("grants"), new, g["grant_id"])}]
    if parked:
        notes.append(f"The archived grant {_names(parked)} holds {new} now and will be given another code.")
    return {"grant": {"id": g["grant_id"], "name": _name(g)}, "old": old, "new": new, "notes": notes,
            "in_budget_app": had}


def _code_ok(grant_id, code) -> tuple[dict, str]:
    g = _grant(grant_id)
    if _s(g.get("archived")):
        raise UserError("This grant is archived. Unarchive it before changing its code.")
    new = grant_guards.require_code(code)
    if new == _s(g.get("grant_code")):
        raise UserError(f"{new} is already this grant's code.")
    grant_guards.assert_unique(webdb.rows("grants"), new, g["grant_id"])
    return g, new


def changeGrantCode(user, grant_id, code, old_code):
    """Give a grant another code. `old_code` is the one the person was shown: if it has changed
    since, nothing is written."""
    _editor(user)
    g, new = _code_ok(grant_id, code)
    old = _s(g.get("grant_code"))
    if old != _s(old_code):
        raise UserError(f"This grant's code is now {old or 'blank'}: someone changed it. Nothing was written.")
    new = grant_guards.apply_code(webdb.rows("grants"), g["grant_id"], new, user)
    webdb.update_fields("grants", "grant_id", g["grant_id"], {"grant_code": new})
    webdb.log_change("grants", g["grant_id"], "edit", user, [{"field": "grant_code", "old": old, "new": new}])
    return {"ok": True, "grant_code": new}
