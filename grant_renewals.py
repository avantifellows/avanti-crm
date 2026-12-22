"""Renewals: which grant a renewal continues, and which ending grants nobody has renewed yet.

THE PROBLEM (Dec 2026). A renewal is a new grant row (each year's agreement has its own MoU,
documents and reports), created with a new name and code and nothing tying it to the grant it
continues. So the FY28 Pipeline could not show what that project gave in FY26 and FY27, and an
ending grant with no renewal started was invisible until someone remembered it.

THE MODEL. Two grant columns:
  * `renews_grant_id`  the grant this one continues (same account). Set by `startRenewal`
    (which creates the renewal already linked) or by hand with `setRenews`.
  * `no_renewal`       "1" when an ending grant will not be renewed (TEXT flag, "" = unset).

A grant's RENEWAL is a field of its own, never its status (Akshay, 22 Dec 2026), with three values:
  * Renewal required        neither of the two below. The only one Giving's Renewals sheet lists.
  * Renewal grant created   a live grant renews it (`renews_grant_id` on that grant), shown as a link.
  * No renewal needed       `no_renewal`.
The status stays what the grant itself is: Signed, Ended. `setRenewalStatus` is the one write behind
the field, on Giving's Renewals sheet and on the grant page.

A grant NEEDS a renewal when it is committed (grant_funnel.bucket), it ends within
RENEW_WINDOW_DAYS (or has already ended), no live grant renews it, and nobody marked it
`no_renewal`. compliance.flags turns that into a "Renewal not started" issue on the grant. The
Giving page's Renewals and Lapsed stages list them (giving_stages.py).
"""
from __future__ import annotations

import datetime as _dt

import corpus
import grant_funnel
import webdb

RENEW_WINDOW_DAYS = 180          # a renewal falls due this long before the grant ends (Akshay, 22 Dec 2026)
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


# A committed grant's renewal, whenever it ends. needs_renewal adds the 180-day window on top;
# the Giving page's Committed sheet shows it for grants ending in the viewed year; the grant
# page's renewal flags read it too. One definition, here.
NOT_STARTED, STARTED, NOT_RENEWING = "not_started", "started", "not_renewing"
# The AF USA mirror (Akshay, 21 Dec 2026: "rely on the code"). AF India's grants on AF USA's own
# account mirror US-raised money; the donors behind them renew on the AF USA side. Their state is
# MIRROR, so no Renewal not started flag fires, Giving keeps them off Renewals and Lapsed, and the
# grant page and Committed sheet say why.
MIRROR = "mirror"
MIRROR_ACCOUNT = "ACC-AFUSA"
_MIRROR_NAME: dict = {}     # {db stamp: the mirror account's name}: one read per database change


def _mirror_name() -> str:
    stamp = webdb._db_stamp()
    if stamp is None or stamp not in _MIRROR_NAME:
        r = webdb.rows("accounts", "account_id=?", (MIRROR_ACCOUNT,))
        name = ((r[0].get("account_name") if r else "") or "").strip()
        if stamp is None:
            return name
        _MIRROR_NAME.clear()
        _MIRROR_NAME[stamp] = name
    return _MIRROR_NAME[stamp]


def is_mirror(g: dict, aid: str | None = None) -> bool:
    """An AF India grant on the AF USA account. `aid` is the grant's account id when the caller has
    it; else it is read from the grant (account_id, or `account`, which holds an id or a name)."""
    if (g.get("entity") or "AF India") != "AF India":
        return False
    if aid is None:
        aid = g.get("account_id") or ""
        ref = (g.get("account") or "").strip()
        if not aid and ref:
            aid = MIRROR_ACCOUNT if ref == MIRROR_ACCOUNT or ref == _mirror_name() else ""
    return aid == MIRROR_ACCOUNT


def renewal_state(g: dict, renewed, f: dict | None = None) -> str:
    """For a live committed grant with an end date (grant_funnel.bucket; pass `f`, a funnel(), in a
    loop): MIRROR for an AF USA mirror grant (is_mirror), NOT_RENEWING when marked Not renewing,
    STARTED when a live grant renews it (`renewed`: renewed_ids or renewals_by_id), else
    NOT_STARTED. "" for any other grant, a corpus's yearly interest included (nothing to renew)."""
    if corpus.is_interest(g) or not (_live(g) and _date(g.get("end_date")) and grant_funnel.bucket(g.get("status"), f) == "committed"):
        return ""
    if is_mirror(g):
        return MIRROR
    if (g.get("no_renewal") or "") == "1":
        return NOT_RENEWING
    return STARTED if (g.get("grant_id") or "") in renewed else NOT_STARTED


def in_window(end: _dt.date, today: _dt.date) -> bool:
    """Is a grant ending on `end` due for renewal: within RENEW_WINDOW_DAYS, or already ended?"""
    return (end - today).days <= RENEW_WINDOW_DAYS


def needs_renewal(g: dict, renewed: set, today: _dt.date | None = None, f: dict | None = None) -> bool:
    """renewal_state is NOT_STARTED and the grant ends within RENEW_WINDOW_DAYS or has ended."""
    today = today or _dt.date.today()
    end = _date(g.get("end_date"))
    return bool(renewal_state(g, renewed, f) == NOT_STARTED and in_window(end, today))


def renewal_brief(g: dict, renewals: dict, f: dict | None = None) -> dict | None:
    """What the Committed sheet shows for one grant: its renewal state, the two-digit year it ends
    in (year_of), its end date, and the renewing grant's id and stage when started. None when renewal_state is ""."""
    st = renewal_state(g, renewals, f)
    if not st:
        return None
    r = renewals.get(g.get("grant_id") or "") or {}
    end = _date(g.get("end_date"))
    return {"state": st, "end_date": end.isoformat(), "end_year": year_of(end, g.get("entity") or "AF India"),
            "renewal_id": r.get("grant_id") or "", "renewal_status": r.get("status") or "",
            "renewal_name": r.get("grant_name") or r.get("grant_code") or ""}


def _amount(g: dict, yy: int) -> float:
    try:
        return float(g.get(f"fy{yy}_amount") or 0)
    except ValueError:
        return 0.0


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


def setRenewalStatus(user, grant_id, status, renewal_id=""):
    """Set a won grant's Renewal field. status:
      'created'     Renewal grant created. With `renewal_id`, links that grant as the renewal;
                    without, creates it (startRenewal). Clears a No renewal needed mark.
      'not_needed'  No renewal needed. Refused while a grant renews it: the two would contradict.
      'required'    Renewal required: clears the mark and unlinks the renewal (that grant itself stays).
    Returns the field as the page shows it: state, renewal_id, renewal_name and renewal_status."""
    from apierrors import UserError                      # a refusal whose message the person reads
    _editor(user)
    g = _grant(grant_id)
    if not won(g.get("status")):
        raise UserError(f"Only a grant we won can be renewed (this one is {g.get('status') or 'blank'}).")
    if status == "created" and not renewal_id and not _date(g.get("end_date")):
        raise UserError("Set the grant's end date first: the renewal starts the day after it.")
    linked = [x for x in webdb.rows("grants") if _live(x) and x.get("renews_grant_id") == grant_id]
    if status == "not_needed":
        if linked:
            n = linked[0].get("grant_name") or linked[0].get("grant_id")
            raise UserError(f"{n} is already linked as its renewal. Set Renewal to Renewal required first, which removes the link.")
        setNoRenewal(user, grant_id, True)
    elif status == "created":
        if renewal_id:
            r = _grant(renewal_id)
            if r.get("renews_grant_id") not in ("", None, grant_id):
                raise UserError(f"{r.get('grant_name') or renewal_id} already renews another grant.")
            setRenews(user, renewal_id, grant_id)
            for x in linked:                                 # one renewal per grant: the chosen one
                if x.get("grant_id") != renewal_id:
                    setRenews(user, x["grant_id"], "")
        elif not linked:
            startRenewal(user, grant_id)
        setNoRenewal(user, grant_id, False)
    elif status == "required":
        for x in linked:
            setRenews(user, x["grant_id"], "")
        setNoRenewal(user, grant_id, False)
    else:
        raise ValueError(f"unknown renewal status {status!r}")
    import renewal_tasks
    renewal_tasks.settle(grant_id)                           # close, or reopen, the FR POC's renewal task
    r = renewals_by_id(webdb.rows("grants")).get(grant_id) or {}
    return {"ok": True, "state": NOT_RENEWING if status == "not_needed" else STARTED if r else NOT_STARTED,
            "renewal_id": r.get("grant_id") or "", "renewal_name": r.get("grant_name") or r.get("grant_code") or "",
            "renewal_status": r.get("status") or ""}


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
