"""Renewals: which grant a renewal continues, and which ending grants nobody has renewed yet.

THE PROBLEM (Dec 2026). A renewal is a new grant row (each year's agreement has its own MoU,
documents and reports), created with a new name and code and nothing tying it to the grant it
continues. So the FY28 Pipeline could not show what that project gave in FY26 and FY27, and an
ending grant with no renewal started was invisible until someone remembered it.

THE MODEL. Two grant columns:
  * `renews_grant_id`  the grant this one continues (same account). Set by `startRenewal`
    (which creates the renewal already linked) or by hand with `setRenews`.
  * `no_renewal`       "1" when an ending grant will not be renewed (TEXT flag, "" = unset).

A grant NEEDS a renewal when it is committed (grant_funnel.bucket), it ends within
RENEW_WINDOW_DAYS (or has already ended), no live grant renews it, and nobody marked it
`no_renewal`. compliance.flags turns that into a "Renewal not started" issue on the grant, and
the Giving page's Pipeline shows it as a faint row in the year after it ends (`missing`).
"""
from __future__ import annotations

import datetime as _dt

import grant_funnel
import webdb

RENEW_WINDOW_DAYS = 183          # six months' notice before a grant ends
# What Start renewal accepts and suggestRenewalLinks offers: a grant we won, i.e. committed
# (grant_funnel.bucket, like every other "is it committed?" question) or already ended.
ENDED = "Grant Complete / Ended"


def won(status, f: dict | None = None) -> bool:
    """A grant we won: committed, or ended. Pass `f` (a grant_funnel.funnel()) in a loop."""
    return grant_funnel.is_committed(status, f) or str(status or "").strip() == ENDED


def _live(g) -> bool:
    return not str(g.get("archived") or "").strip()


def _date(s):
    try:
        return _dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def year_of(d: _dt.date, entity: str) -> int:
    """The two-digit fyNN column a date falls in: AF India books Apr–Mar (FY28 = Apr 2027 to
    Mar 2028), AF USA the calendar year (fy27 = 2027). Same convention as getDashboard."""
    if entity == "AF USA":
        return d.year % 100
    return (d.year + (1 if d.month >= 4 else 0)) % 100


def renewals_by_id(grants: list) -> dict:
    """{grant id: the live grant that renews it}. When two renew one grant, the later-created wins."""
    out = {}
    for g in sorted(grants, key=lambda g: str(g.get("created_at") or "")):
        if _live(g) and g.get("renews_grant_id"):
            out[g["renews_grant_id"]] = g
    return out


def renewed_ids(grants: list) -> set:
    """Grant ids that a live grant renews."""
    return set(renewals_by_id(grants))


# A committed grant's renewal, whenever it ends. needs_renewal adds the six-month window on top;
# the Giving page's Committed sheet shows it for grants ending in the viewed year; the grant
# page's renewal flags read it too. One definition, here.
NOT_STARTED, STARTED, NOT_RENEWING = "not_started", "started", "not_renewing"


def renewal_state(g: dict, renewed, f: dict | None = None) -> str:
    """For a live committed grant with an end date (grant_funnel.bucket; pass `f`, a funnel(), in a
    loop): NOT_RENEWING when marked Not renewing, STARTED when a live grant renews it (`renewed`:
    renewed_ids or renewals_by_id), else NOT_STARTED. "" for any other grant."""
    if not (_live(g) and _date(g.get("end_date")) and grant_funnel.bucket(g.get("status"), f) == "committed"):
        return ""
    if (g.get("no_renewal") or "") == "1":
        return NOT_RENEWING
    return STARTED if (g.get("grant_id") or "") in renewed else NOT_STARTED


def needs_renewal(g: dict, renewed: set, today: _dt.date | None = None, f: dict | None = None) -> bool:
    """renewal_state is NOT_STARTED and the grant ends within RENEW_WINDOW_DAYS or has ended."""
    today = today or _dt.date.today()
    end = _date(g.get("end_date"))
    return bool(renewal_state(g, renewed, f) == NOT_STARTED and (end - today).days <= RENEW_WINDOW_DAYS)


def renewal_brief(g: dict, renewals: dict, f: dict | None = None) -> dict | None:
    """What the Committed sheet shows for one grant: its renewal state, the two-digit year it ends
    in (year_of), and the renewing grant's id and stage when started. None when renewal_state is ""."""
    st = renewal_state(g, renewals, f)
    if not st:
        return None
    r = renewals.get(g.get("grant_id") or "") or {}
    return {"state": st, "end_year": year_of(_date(g.get("end_date")), g.get("entity") or "AF India"),
            "renewal_id": r.get("grant_id") or "", "renewal_status": r.get("status") or ""}


def _amount(g: dict, yy: int) -> float:
    try:
        return float(g.get(f"fy{yy}_amount") or 0)
    except ValueError:
        return 0.0


def missing(grants: list, acct_id: dict, today: _dt.date | None = None) -> list:
    """The ending grants nobody has renewed, as the Pipeline's faint rows: the year after the
    grant ends (`year`, two digits) and its last year's amount, for reference."""
    renewed, out, f = renewed_ids(grants), [], grant_funnel.funnel()
    for g in grants:
        if not needs_renewal(g, renewed, today, f):
            continue
        end, ent = _date(g.get("end_date")), g.get("entity") or "AF India"
        last = year_of(end, ent)
        out.append({"grant_id": g.get("grant_id"), "grant_name": g.get("grant_name") or "",
                    "grant_code": g.get("grant_code") or "", "account": g.get("account") or "",
                    "account_id": acct_id.get(g.get("account") or "", ""), "entity": ent,
                    "end_date": str(g.get("end_date"))[:10], "year": year_of(end + _dt.timedelta(days=1), ent),
                    "last_amount": _amount(g, last), "fc_nfc": g.get("fc_nfc") or "",
                    "grant_type": g.get("grant_type") or ""})
    return out


# ── Writes ──
def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change a grant")


def _grant(gid):
    g = webdb.one("grants", "grant_id", gid)
    if not g or not _live(g):
        raise ValueError(f"grant {gid!r} not found")
    return g


def _set(user, gid, field, old, new):
    if (old or "") != new:
        webdb.update_fields("grants", "grant_id", gid, {field: new})
        webdb.log_change("grants", gid, "edit", user, [{"field": field, "old": old or "", "new": new}])


def setRenews(user, grant_id, prev_grant_id=""):
    """Say which grant `grant_id` renews ('' clears it). Same account only, never itself, no loop."""
    _editor(user)
    g, prev = _grant(grant_id), (prev_grant_id or "").strip()
    if prev:
        p = _grant(prev)
        if prev == grant_id:
            raise ValueError("a grant cannot renew itself")
        if (p.get("account") or "") != (g.get("account") or ""):
            raise ValueError("a renewal continues a grant of the same account")
        seen, cur = {grant_id}, p
        while cur and cur.get("renews_grant_id"):           # walk back: refuse a loop
            if cur["renews_grant_id"] in seen:
                raise ValueError("that would make a loop of renewals")
            seen.add(cur["renews_grant_id"])
            cur = webdb.one("grants", "grant_id", cur["renews_grant_id"])
    _set(user, grant_id, "renews_grant_id", g.get("renews_grant_id"), prev)
    return {"ok": True, "renews_grant_id": prev}


def setNoRenewal(user, grant_id, on=True):
    """Mark an ending grant as not being renewed (or undo it)."""
    _editor(user)
    g = _grant(grant_id)
    _set(user, grant_id, "no_renewal", g.get("no_renewal"), "1" if on else "")
    return {"ok": True, "no_renewal": "1" if on else ""}


# Copied onto the renewal: who the grant is with and how its money behaves. Not copied: the
# documents, reporting, utilisation and dates, which belong to the old agreement.
_CARRY = ("account", "grant_name", "grant_type", "entity", "currency", "fc_nfc", "ops_poc",
          "cost_centre", "grant_flexibility", "flexibility_description", "line_item_adherence",
          "utilisation", "surplus_use")


def startRenewal(user, grant_id):
    """Create next year's ask for a grant we won (Approved, Signed, or already Ended), linked to
    it: stage Renewal due, the term starting the day after the old one ends (or, if that day has
    passed, at the start of the next year that has not begun), a year long, and the grant's last
    year's amount as the ask (change it on the new grant's page). Created through saveRecord,
    the path the web form uses."""
    import grant_guards
    import server
    _editor(user)
    g = _grant(grant_id)
    if not won(g.get("status")):
        raise ValueError(f"only a grant we won can be renewed (this one is {g.get('status') or 'blank'})")
    taken = [x for x in webdb.rows("grants") if _live(x) and x.get("renews_grant_id") == grant_id]
    if taken:
        raise ValueError(f"{grant_id} already has a renewal: {taken[0].get('grant_id')}")
    end = _date(g.get("end_date"))
    if not end:
        raise ValueError("set the grant's end date first: the renewal starts the day after it")
    ent = g.get("entity") or "AF India"
    start = end + _dt.timedelta(days=1)
    today = _dt.date.today()
    if start <= today:
        # Already ended: the ask is for the next year that has not begun (India 1 Apr, USA 1 Jan).
        start = _dt.date(today.year + 1, 1, 1) if ent == "AF USA" else \
            _dt.date(today.year + (1 if today.month >= 4 else 0), 4, 1)
    try:
        new_end = start.replace(year=start.year + 1) - _dt.timedelta(days=1)
    except ValueError:                                       # 29 Feb
        new_end = start + _dt.timedelta(days=364)
    yy, last = year_of(start, ent), _amount(g, year_of(end, ent))
    vals = {k: g.get(k) or "" for k in _CARRY}
    vals.update({"status": "Renewal due", "start_date": start.isoformat(), "end_date": new_end.isoformat(),
                 "grant_code": grant_guards.suggest_code(webdb.rows("grants"), g.get("account") or "",
                                                         g.get("grant_name") or "", ent,
                                                         webdb.rows("budget_lines"))})
    if 21 <= yy <= 32 and last:
        vals[f"fy{yy}_amount"] = str(int(last) if last == int(last) else last)
    res = server.saveRecord(user, {"table": "Grants", "values": vals})
    if not res.get("ok"):
        raise ValueError(res.get("error") or "could not create the renewal")
    nid = res["id"]
    _set(user, nid, "renews_grant_id", "", grant_id)
    return {"ok": True, "id": nid, "grant_code": vals["grant_code"]}


# ── Linking renewals made before the link existed ──
def _words(s: str) -> set:
    import re
    stop = {"coe", "the", "and", "project", "grant", "school", "programme", "program", "centre", "center"}
    return {w for w in re.findall(r"[a-z]{3,}", (s or "").lower()) if w not in stop}


def _shared(a: set, b: set) -> int:
    """Words in common, allowing a spelling slip (Scholarships / Scholarship, a place spelt two ways)."""
    import difflib
    return sum(1 for w in a if any(w == x or difflib.SequenceMatcher(None, w, x).ratio() >= 0.85 for x in b))


def suggestRenewalLinks(user):
    """Read-only: for each live grant in Renewal due with no `renews_grant_id`, the account's
    earlier grants ranked by shared words in their name and cost centre. A person confirms each
    pair (setRenews); nothing is written here."""
    grants = [g for g in webdb.rows("grants") if _live(g)]
    fz = grant_funnel.funnel()
    out = []
    for r in grants:
        if (r.get("status") or "") != "Renewal due" or r.get("renews_grant_id"):
            continue
        rw = _words((r.get("grant_name") or "") + " " + (r.get("cost_centre") or ""))
        cands = []
        for g in grants:
            if g is r or (g.get("account") or "") != (r.get("account") or "") \
                    or not won(g.get("status"), fz):
                continue
            score = _shared(rw, _words((g.get("grant_name") or "") + " " + (g.get("cost_centre") or "")))
            cands.append({"grant_id": g.get("grant_id"), "grant_name": g.get("grant_name") or "",
                          "grant_code": g.get("grant_code") or "", "status": g.get("status") or "",
                          "end_date": str(g.get("end_date") or "")[:10], "score": score})
        cands.sort(key=lambda c: c["end_date"], reverse=True)   # the latest first among equals
        cands.sort(key=lambda c: -c["score"])
        out.append({"grant_id": r.get("grant_id"), "grant_name": r.get("grant_name") or "",
                    "grant_code": r.get("grant_code") or "", "account": r.get("account") or "",
                    "best": cands[0] if cands and cands[0]["score"] else None, "candidates": cands[:5]})
    return {"renewals": out}
