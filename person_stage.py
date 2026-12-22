"""Where a person stands before they give, kept on their account with no grant (Dec 2026).

WHY. An individual's gift needs no agreement, budget or reporting, so a grant for each one is
bookkeeping nobody uses. But without a grant a person could not be in Prospecting, Cultivation or
Pipeline at all. Akshay, 22 Dec 2026: "for individual gifts probably worth not adding grants but
still managing the individuals through the funnel". So the stage of the ask sits on the account:

  accounts.ask_stage     one of STAGES, or NOT_NOW ("" = never marked)
  accounts.ask_entity    AF India or AF USA: which side is asking
  accounts.ask_amount    what we expect to ask for, in that entity's currency ("" = not known yet)
  accounts.ask_since     the day this ask began
  accounts.ask_stage_on  the day it reached its present stage
  accounts.ask_grants    the grants that hold the ask now, comma-separated ("" = the account holds it)
  accounts.ask_check     "1" = the ask came back from a grant and nobody has said where they stand

THE RULES
  * Individuals only. An organisation's ask is a grant.
  * Each stage counts as the grant status in AS_STATUS, so it lands in that status's Giving stage and
    weighs what Settings → Lists says that status weighs.
  * A gift ends an ask on the account by itself: once one arrives dated after `ask_since`, to either
    entity, open_ask returns None and the person moves by what they gave (donor_renewal.py). It is
    worked out, not cleared, so it holds whichever import brought the gift in.
  * ONE PLACE (Akshay, 22 Dec 2026: "grants may come and go"). The ask is on the account or in a grant,
    never both. Every move is made by settle(), from the state of the records, so it does not matter
    which screen, import or script changed the grant:
      - a grant of theirs is an open ask  -> the account's stage is emptied and ask_grants names the
        grant. A new one starts with the ask's stage and amount (into_grant, from saveRecord);
      - the last one is won               -> they said yes: everything is cleared;
      - the last one is rejected, paused, archived or moved away -> the ask is back on the account, In
        conversation with no amount, and ask_check asks where they stand. An old amount never returns
        to the forecast. Unless they gave after the ask began: then the gift ended it;
      - a grant already closed changes in any way -> nothing, since ask_grants no longer names it;
      - a grant is reopened or unarchived as an open ask -> the first case again.
    after_write() runs it after every write through the app or the connector (server.run_rpc) and the
    `person_asks` nightly step catches the rest. Between the two an open grant always wins: open_ask
    returns None while there is one, so nobody is counted twice.
  * An open ask is on Giving's current year only, and moves on with it until they give.
"""
from __future__ import annotations

import datetime as _dt
import sys
import traceback

import donor_renewal
import giving_export
import grant_funnel
import grant_renewals
import webdb

AS_STATUS = {"Qualified lead": "Qualified lead", "Outreach made": "Outreach made",
             "In conversation": "In conversation", "Asked": "Sent"}
STAGES = tuple(AS_STATUS)
NOT_NOW = "Not now"          # we are not asking them for now: off the funnel, still on record
BACK = "In conversation"     # where an ask that comes back from a grant waits for an answer
FIELDS = ("ask_stage", "ask_entity", "ask_amount", "ask_since", "ask_stage_on", "ask_grants", "ask_check")


def _s(v) -> str:
    return str(v or "").strip()


def _num(v) -> float:
    try:
        return float(v or 0)
    except ValueError:
        return 0.0


def _open_grants(grants, f: dict) -> list:
    """The account's grants that are themselves an open ask."""
    return [g for g in grants or () if not _s(g.get("archived"))
            and grant_funnel.bucket(g.get("status"), f) in ("pipeline", "cultivation")]


def _open_grant(grants, f: dict) -> dict | None:
    return next(iter(_open_grants(grants, f)), None)


def _gave_since(gave: dict | None, since: str) -> bool:
    return any(d.isoformat() > since for s in (gave or {}).values() for d in s.get("dates", ()))


def open_ask(acct: dict, gave: dict | None, grants, f: dict | None = None) -> dict | None:
    """The account's open ask, or None. gave: its entry in donor_renewal.index(); grants: its grants.
    `lane` is the Giving stage, `status` the grant status it counts as, `w` the weighted amount."""
    st = _s(acct.get("ask_stage"))
    if st not in AS_STATUS or acct.get("type") != "Individual" or _s(acct.get("archived")):
        return None
    f = f or grant_funnel.funnel()
    since = _s(acct.get("ask_since"))
    if _gave_since(gave, since) or _open_grant(grants, f):
        return None
    status, ent, amt = AS_STATUS[st], _s(acct.get("ask_entity")) or "AF India", _num(acct.get("ask_amount"))
    on = _s(acct.get("ask_stage_on")) or _s(acct.get("ask_since"))
    day = donor_renewal._date(on)
    return {"stage": st, "status": status, "entity": ent, "currency": donor_renewal.currency(ent), "amount": amt,
            "lane": "prospecting" if status.lower() in grant_funnel.PROSPECTING else grant_funnel.bucket(status, f),
            "w": amt * grant_funnel.ask_weight({"status": status}, f), "since": since, "check": acct.get("ask_check") == "1",
            "stage_since": on, "in_stage_days": (_dt.date.today() - day).days if day else None}


def position(acct: dict, gave: dict | None, grants) -> str:
    """What the ask makes of the account's funnel stage: Pipeline, Cultivation, Not now or ''."""
    if not _s(acct.get("ask_stage")):
        return ""
    if acct.get("ask_stage") == NOT_NOW:
        return NOT_NOW
    a = open_ask(acct, gave, grants)
    return ("Pipeline" if a["lane"] == "pipeline" else "Cultivation") if a else ""


def open_asks(accts: list, grants: list, donations: list) -> dict:
    """{account_id: open_ask} for every account that has one."""
    marked = {a["account_id"]: a for a in accts if a.get("ask_stage") in AS_STATUS}
    if not marked:
        return {}
    name2id = {a.get("account_name"): aid for aid, a in marked.items()}
    mine: dict = {}
    for g in grants:
        aid = g.get("account_id") or name2id.get(g.get("account") or "")
        if aid in marked:
            mine.setdefault(aid, []).append(g)
    gave, f = donor_renewal.index(donations, marked), grant_funnel.funnel()
    asks = {aid: open_ask(a, gave.get(aid), mine.get(aid), f) for aid, a in marked.items()}
    return {aid: a for aid, a in asks.items() if a}


def on_giving(accts: list, grants: list, donations: list, back: int) -> list:
    """(entity, account_id) of the people getPipeline must give a row, gifts or not."""
    return [(a["entity"], aid) for aid, a in open_asks(accts, grants, donations).items()] if not back else []


def giving_rows(out: dict, accts: list, grants: list, donations: list, back: int) -> None:
    """Adds `ask` to the person's row in the entity that is asking, and its money to that entity's
    phase totals, which the daily brief reads. Called by giving_stages.attach."""
    if back:
        return
    asks = open_asks(accts, grants, donations)
    for ent, E in out.items():
        for r in E.get("individuals", []):
            a = asks.get(r.get("account_id"))
            if not a or a["entity"] != ent:
                continue
            r["ask"] = a
            col = grant_funnel.phase_column(a["status"])
            if col:
                E[col] = E.get(col, 0) + a["amount"]
            E["weighted"] = E.get("weighted", 0.0) + a["w"]


def as_grant(acct: dict, ask: dict) -> dict:
    """The open ask in the shape next_move.account_moves reads, so a person raises the same moves."""
    return {"grant_id": "ask:" + _s(acct.get("account_id")), "status": ask["status"], "created_at": ask["since"],
            "entity": ask["entity"], "_person": True}


def for_page(acct: dict, gave: dict | None, grants) -> dict:
    """The account page's Ask box: the stored stage, and the ask while it is open."""
    return {"stage": _s(acct.get("ask_stage")), "on": _s(acct.get("ask_stage_on")), "open": open_ask(acct, gave, grants),
            "check": acct.get("ask_check") == "1", "grant": bool(_open_grant(grants, grant_funnel.funnel()))}


# ── Writes ──
def _gave(account_id) -> dict | None:
    return donor_renewal.index(webdb.rows("donations", "account_id=?", (account_id,))).get(account_id)


def into_grant(fields: dict) -> dict:
    """server.saveRecord is about to add this grant. If its person has an open ask on their account, the
    grant starts with it: the stage, unless one past Qualified lead was picked, and the amount, in this
    year's column, unless the grant has amounts or is the other entity's."""
    a = webdb.one("accounts", "account_name", fields.get("account"))
    if not a or a.get("ask_stage") not in AS_STATUS:
        return fields
    ask = open_ask(a, _gave(a["account_id"]), [])
    if not ask or grant_funnel.bucket(fields.get("status") or "Qualified lead") not in ("pipeline", "cultivation"):
        return fields
    out, ent = dict(fields), fields.get("entity") or "AF India"
    if _s(out.get("status")).lower() in ("", "qualified lead"):
        out["status"] = ask["status"]
    has = any(_s(v) for k, v in out.items() if k.startswith("fy") and k.endswith("_amount"))
    if ask["amount"] and ent == ask["entity"] and not has:
        out[f"fy{giving_export.year_of(ent)}_amount"] = _amount(ask["amount"])
    return out


def _settled(a: dict, mine: list, by_id: dict, f: dict, today: str) -> dict | None:
    """The ask fields this account should have, or None to leave them. mine: its grants."""
    held, now = {i for i in _s(a.get("ask_grants")).split(",") if i}, _open_grants(mine, f)
    if now:
        ids = ",".join(sorted(g["grant_id"] for g in now))
        if ids == _s(a.get("ask_grants")) and not _s(a.get("ask_stage")):
            return None
        on_acct = open_ask(a, _gave(a["account_id"]), [], f) if a.get("ask_stage") in AS_STATUS else None
        since = [d for d in [on_acct and on_acct["since"], held and _s(a.get("ask_since")),
                             *(_s(g.get("created_at"))[:10] for g in now)] if d]
        return {**dict.fromkeys(FIELDS, ""), "ask_entity": _s(now[0].get("entity")) or "AF India",
                "ask_since": min(since, default=today), "ask_grants": ids}
    if not held:
        return None
    was = [g for g in mine if g.get("grant_id") in held]
    if any(grant_renewals.won(g.get("status"), f) for g in was) or _gave_since(_gave(a["account_id"]), _s(a.get("ask_since"))):
        return dict.fromkeys(FIELDS, "")
    ent = next((_s(by_id[i].get("entity")) for i in sorted(held) if i in by_id), "") or _s(a.get("ask_entity"))
    return {**dict.fromkeys(FIELDS, ""), "ask_stage": BACK, "ask_entity": ent or "AF India", "ask_since": today,
            "ask_stage_on": today, "ask_check": "1"}


def settle(user: str) -> list:
    """Put every person's ask in its one place (THE RULES). Returns the asks that just came back to an
    account, each a question for a person: [{account_id, account_name, entity, question}]. Safe to repeat."""
    f, today, grants, back = grant_funnel.funnel(), _dt.date.today().isoformat(), webdb.rows("grants"), []
    by_id, mine = {g["grant_id"]: g for g in grants}, {}
    for g in grants:
        mine.setdefault(g.get("account") or "", []).append(g)
    for a in webdb.rows("accounts", "type='Individual' AND IFNULL(archived,'')='' AND (IFNULL(ask_grants,'')<>'' "
                                    "OR account_name IN (SELECT account FROM grants WHERE IFNULL(archived,'')=''))"):
        if donor_renewal.is_pool(a):
            continue
        new = _settled(a, mine.get(a.get("account_name") or "", []), by_id, f, today)
        if new is None:
            continue
        _store(user, a, new)
        if new["ask_check"]:
            back.append({"account_id": a["account_id"], "account_name": a.get("account_name") or "", "entity": new["ask_entity"],
                         "question": f"{a.get('account_name')}'s grant is no longer an open ask, so they are back on their own "
                                     f"account at {BACK}, with no amount. Where do they stand now? Ask the person you are "
                                     "helping, then call setPersonStage."})
    return back


_first = {"done": ""}         # the database settled once by this process, before its first write


def before_write() -> None:
    """Once per process: record which grants hold an ask, so the very first change to one is noticed."""
    if _first["done"] != webdb.DB_PATH:
        settle("system")
        _first["done"] = webdb.DB_PATH


def around_write(fn, user, *args):
    """Run one write RPC, then settle. The asks that came back go on its result as `asks`, for the page
    or Claude to put the question. The write has already landed, so an error in settling is logged, not
    raised: the caller must not be told their save failed. The nightly step settles again."""
    try:
        before_write()
    except Exception:  # noqa: BLE001
        print("[person-asks] could not settle before a write\n" + traceback.format_exc(), file=sys.stderr)
    out = fn(user, *args)
    try:
        asks = settle(user)
    except Exception:  # noqa: BLE001
        print("[person-asks] could not settle after a write\n" + traceback.format_exc(), file=sys.stderr)
        return out
    return {**out, "asks": asks} if asks and isinstance(out, dict) else out


def run() -> dict:
    """The nightly step (`housekeeping step person_asks`): grants changed by a script or an import."""
    return {"came_back": len(settle("system"))}


def _store(user, a: dict, new: dict) -> None:
    changed = [{"field": k, "old": _s(a.get(k)), "new": v} for k, v in new.items() if _s(a.get(k)) != v]
    if changed:
        webdb.update_fields("accounts", "account_id", a["account_id"], new)
        webdb.log_change("accounts", a["account_id"], "edit", user, changed)


def _amount(raw) -> str:
    v = _s(raw).replace(",", "")
    if not v:
        return ""
    try:
        n = float(v)
    except ValueError:
        raise ValueError(f"{raw!r} is not an amount") from None
    if not 0 < n < 1e12:
        raise ValueError("the amount must be more than zero")
    return str(int(n) if n == int(n) else n)


def setPersonStage(user, account_id, stage, entity="", amount=None):
    """Set where a person stands before they give. stage: one of STAGES, NOT_NOW, or "" to take the mark
    off. entity is needed the first time. amount: None leaves it, "" clears it. Moving to the other
    entity clears an amount not sent with it, since it was in the other currency."""
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change a donor")
    a = webdb.one("accounts", "account_id", account_id)
    if not a:
        raise ValueError(f"account {account_id!r} not found")
    if a.get("type") != "Individual":
        raise ValueError("Only a person's account has a stage of its own. Add a grant to ask an organisation.")
    if donor_renewal.is_pool(a):
        raise ValueError("This account holds anonymous gifts, so there is nobody to ask")
    stage, entity = _s(stage), _s(entity) or _s(a.get("ask_entity"))
    if stage and stage != NOT_NOW and stage not in AS_STATUS:
        raise ValueError(f"stage must be one of {', '.join(STAGES + (NOT_NOW,))}")
    if stage in AS_STATUS and entity not in donor_renewal.ENTITIES:
        raise ValueError("Say who is asking: AF India or AF USA")
    grants, gave = [g for g in webdb.rows("grants") if g.get("account") == a.get("account_name")], _gave(account_id)
    held = _open_grant(grants, grant_funnel.funnel())
    if stage and held:
        raise ValueError(f"They have an open ask as a grant ({held.get('grant_name') or held.get('grant_code')}): change its stage instead")
    today = _dt.date.today().isoformat()
    if not stage:
        new = dict.fromkeys(FIELDS, "")
    else:
        going = open_ask(a, gave, grants)
        paused = a.get("ask_stage") == NOT_NOW
        keep = (going or paused) and entity == _s(a.get("ask_entity"))    # else a new ask, or the other currency
        new = {**dict.fromkeys(FIELDS, ""), "ask_stage": stage, "ask_entity": entity,
               "ask_amount": _amount(amount) if amount is not None else (_s(a.get("ask_amount")) if keep else ""),
               "ask_since": _s(a.get("ask_since")) if going else today,
               "ask_stage_on": _s(a.get("ask_stage_on")) if (going or paused) and a.get("ask_stage") == stage else today}
    _store(user, a, new)
    return {"ok": True, "account_id": account_id, **for_page({**a, **new}, gave, grants)}
