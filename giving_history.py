"""Each account's giving history for the Giving page, in one read: `getGivingHistory`.

The Giving payload (getDashboard) carries only the grants live in the viewed year. The sheet is
one row per ACCOUNT on every tile, and expanding a row shows every grant the account has had,
old and ended ones included, so a renewal sits beside the grants it continues and the FY28
Pipeline shows what that project gave in FY26 and FY27. This read supplies what the payload
lacks, for the accounts the sheet shows (`account_ids`, sent by the page):

  accounts[aid]
    grants          every live (not archived) grant: name, code, status, term, the money of each
                    year (fy: {"26": n, ...}, budgeted plus carry forward), renews_grant_id
    given           giving till date per entity: account_gifts.counts decides what counts
                    (pending money and non-donation tags are out), fx converts each gift into
                    the entity's currency
    next_step       the soonest open task on the account (any of its grants included)
    last_heard      the newest email or WhatsApp FROM them, note typed on the account or its
                    contacts, or meeting held (last_heard.py), with last_heard_from naming which.
                    What we sent with no reply does not count.
    decision_maker  the contact tagged Decision maker (account_people), else the Grant Lead
    priority, priority_reason, introduced_by, funder_interests   (cultivation.py)
  grants[gid]       {stage_since, in_stage_days} for open asks: days since the status last
                    changed (changelog, which starts in June 2026; else the creation date)
  grants[id].renewal  a committed grant's renewal (grant_renewals.renewal_brief), for the Committed
                     sheet's Renewal column
"""
from __future__ import annotations

from datetime import date

import corpus
import last_heard
import next_move
import webdb

_YEARS = range(21, 33)      # the grants table's fy21_amount … fy32_amount


def _summaries(aids) -> dict:
    """{account_id: the stored account summary body} (summaries.py), for the Donor summary
    column and the AI's wording of the next move."""
    import json
    if not aids or not webdb.has_table("summaries"):
        return {}
    out = {}
    for r in webdb.rows("summaries", "kind=?", ("account",)):
        if r.get("entity_id") in aids:
            try:
                out[r["entity_id"]] = json.loads(r.get("body") or "{}")
            except ValueError:
                continue
    return out


def _worded(move: dict | None, body: dict) -> dict | None:
    """The move next_move chose, with the summary's wording of it when that wording was written
    for this very line (same facts and dates); else the line itself. The colour is always the code's."""
    if not move:
        return None
    nm = body.get("next_move") or {}
    ai = nm.get("text") if isinstance(nm, dict) and nm.get("line") == move["line"] else ""
    return {**move, "text": ai or move["line"], "ai": bool(ai)}


def entity_currency(entity: str) -> str:
    return "INR" if entity == "AF India" else "USD"   # as donor_renewal.currency


def _days(iso: str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(str(iso)[:10])).days
    except ValueError:
        return None


def _num(v) -> float:
    try:
        return float(v or 0)
    except ValueError:
        return 0.0


def past_giving(donations: list, account_ids: set) -> dict:
    """{account_id: {entity: {total, currency, fx, n, first, last, by_fy}}}: giving till date per
    entity, in the entity's currency, and by_fy {"26": amount} by the entity's own year
    (grant_renewals.year_of: AF India Apr–Mar, AF USA the calendar year). account_gifts owns what
    counts. A gift paid against a grant (donation_grants: an AF USA transfer against an AFU-*
    grant) is that grant's money, not the account's own giving: it is left out here, and the
    account's giving falls back to its grants as for any funder without gifts."""
    import account_gifts
    import donation_grants
    import fx
    import grant_renewals
    out: dict = {}
    for d in donations:
        aid = d.get("account_id") or ""
        if aid not in account_ids or not account_gifts.counts(d) or donation_grants.is_tranche(d):
            continue
        ent = d.get("entity") or ""
        cur = entity_currency(ent)
        s = out.setdefault(aid, {}).setdefault(ent, {"total": 0.0, "currency": cur, "fx": "", "n": 0,
                                                     "first": "", "last": "", "by_fy": {}})
        amt = fx.convert(d.get("amount"), d.get("currency"), cur)
        s["total"] += amt
        s["fx"] = s["fx"] or fx.note(d.get("currency"), cur)
        s["n"] += 1
        dt = str(d.get("date") or "")[:10]
        try:
            yy = "%02d" % grant_renewals.year_of(date.fromisoformat(dt), ent)
            s["by_fy"][yy] = s["by_fy"].get(yy, 0.0) + amt
        except ValueError:
            pass   # an undated gift counts to date but in no year
        if dt and (not s["first"] or dt < s["first"]):
            s["first"] = dt
        if dt > s["last"]:
            s["last"] = dt
    for ents in out.values():
        for s in ents.values():
            s["total"] = round(s["total"], 2)
            s["by_fy"] = {y: round(v, 2) for y, v in s["by_fy"].items()}
    return out


def _grant_brief(g: dict, aid: str = "") -> dict:
    fy = {}
    for y in _YEARS:
        v = _num(g.get(f"fy{y}_amount")) + _num(g.get(f"fy{y}_carry"))
        if v:
            fy[str(y)] = v
    return {"grant_id": g.get("grant_id") or "", "grant_name": g.get("grant_name") or "",
            "grant_code": g.get("grant_code") or "", "status": g.get("status") or "",
            "entity": g.get("entity") or "", "start_date": str(g.get("start_date") or "")[:10],
            "end_date": str(g.get("end_date") or "")[:10], "fc_nfc": g.get("fc_nfc") or "",
            "grant_type": g.get("grant_type") or "", "renews_grant_id": g.get("renews_grant_id") or "",
            "no_renewal": g.get("no_renewal") or "", "fy": fy,
            # an AF USA mirror grant (grant_renewals.is_mirror): the grant page and sheet mark it
            "mirror": "1" if aid and __import__("grant_renewals").is_mirror(g, aid) else ""}


def next_steps(accts: list, aids) -> dict:
    """{account_id: its next step}: the open task due first (an undated one last), for these accounts."""
    import task_states
    ids = {ref: a["account_id"] for a in accts for ref in (a.get("account_name"), a.get("account_id")) if ref}
    step: dict = {}
    for t in sorted((t for t in webdb.rows("tasks") if task_states.is_open(t.get("status"))),
                    key=lambda t: (str(t.get("deadline") or "9999")[:10], t.get("created_at") or "")):
        aid = ids.get(t.get("account") or "")
        if aid in aids and aid not in step:
            step[aid] = {"task_id": t.get("task_id") or "", "title": t.get("title") or "",
                         "deadline": str(t.get("deadline") or "")[:10], "assignee": t.get("assignee") or ""}
    return step


def getGivingHistory(user, account_ids=None):
    """See the module doc. account_ids: the accounts on the sheet (a list)."""
    import grant_funnel
    import grant_renewals
    from server import _rows
    today = date.today()
    accts = _rows("accounts")
    by_name = {a.get("account_name") or "": a for a in accts}
    by_id = {a.get("account_id") or "": a for a in accts}

    def _acct(ref):
        return by_id.get(ref or "") or by_name.get(ref or "")

    grants = [g for g in _rows("grants") if not str(g.get("archived") or "").strip()]
    aids = {a for a in (account_ids or []) if a in by_id}

    hist: dict = {}
    for g in grants:
        a = _acct(g.get("account"))
        if a and a["account_id"] in aids and not corpus.is_interest(g):   # interest is not giving
            hist.setdefault(a["account_id"], []).append(_grant_brief(g, a["account_id"]))
    for lst in hist.values():
        lst.sort(key=lambda b: (b["start_date"] or b["end_date"] or ""), reverse=True)

    # Days in the current stage, for open asks. (SQL, not webdb.rows: the change log is the
    # largest table and only this one aggregate is needed.)
    with webdb._conn() as c:
        since = {r[0]: str(r[1] or "")[:10] for r in c.execute(
            "SELECT row_id, MAX(ts) FROM changelog WHERE table_name='grants' AND field='status' GROUP BY row_id")}
    g_out, f, renewals = {}, grant_funnel.funnel(), grant_renewals.renewals_by_id(grants)
    for g in grants:
        b = grant_funnel.bucket(g.get("status"), f)
        if b in ("pipeline", "cultivation"):
            st = since.get(g.get("grant_id") or "") or str(g.get("created_at") or "")[:10]
            g_out[g.get("grant_id") or ""] = {"stage_since": st, "in_stage_days": _days(st, today) if st else None}
        elif b == "committed":   # its renewal, for the Committed sheet's Renewal column
            r = grant_renewals.renewal_brief(g, renewals, f)
            if r:
                g_out[g.get("grant_id") or ""] = {"renewal": r}

    step = next_steps(accts, aids)
    contacts = _rows("contacts")
    c_accts = last_heard.contact_accounts(accts, contacts)   # contact -> the accounts it sits on
    heard = last_heard.latest(aids, c_accts)    # email / WhatsApp from them, notes, meetings held
    moves = next_move.for_accounts(aids, heard, today)
    said = _summaries(aids)

    cname = {c.get("contact_id"): c.get("full_name") or "" for c in contacts}
    dm: dict = {}
    for p in webdb.rows("account_people"):
        rank = {"decision_maker": 0, "lead": 1}.get(p.get("role") or "")
        aid, nm = p.get("account_id"), cname.get(p.get("contact_id"), "")
        if rank is not None and nm and aid in aids and (aid not in dm or rank < dm[aid][0]):
            dm[aid] = (rank, nm, p.get("contact_id") or "")

    given = past_giving(_rows("donations"), aids)
    a_out = {}
    for aid in aids:
        a, h = by_id.get(aid) or {}, heard.get(aid)
        a_out[aid] = {
            "priority": a.get("priority") or "", "priority_reason": a.get("priority_reason") or "",
            "introduced_by": a.get("introduced_by") or "", "funder_interests": a.get("funder_interests") or "",
            "grants": hist.get(aid, []), "given": given.get(aid, {}),
            "next_step": step.get(aid),
            "last_heard": h[0] if h else "", "last_heard_from": h[1] if h else "",
            "last_heard_days": _days(h[0], today) if h else None,
            "decision_maker": dm[aid][1] if aid in dm else "",
            "decision_maker_id": dm[aid][2] if aid in dm and dm[aid][0] == 0 else "",
            "account_name": a.get("account_name") or "", "fr_poc": a.get("fr_poc") or "",
            "board_poc": a.get("board_poc") or "",
            "decision_maker_role": ("Decision maker" if dm[aid][0] == 0 else "Grant Lead") if aid in dm else "",
            "move": _worded(moves.get(aid), said.get(aid, {})),
            "summary": (said.get(aid, {}).get("standing") or {}).get("text", ""),
        }
    return {"accounts": a_out, "grants": g_out}
