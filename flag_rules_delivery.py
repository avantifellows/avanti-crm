"""Flag rules, delivery family: the grant's reporting obligations.

Moved unchanged from compliance.flags() (Dec 2026, PR 2 of the grant page redesign). The rows
come from `reporting_timelines`, indexed once per request by compliance._reporting_index (the
only indexer of that table): a row hangs off a grant, or only off its account. An account-level
row is shown against every committed grant of the account and is never red on its own, so one
untied row cannot redden a whole donor.

Every rule here is unknown when the context has no reporting index.

COMMS-NOPLAN (PR 7, switched off until docs/FLAGS.md decision 5): a Committed grant with no
quarterly deliverable (comms_q1..comms_q4), no comms ask, and no live comms_engagements row (the
comms team's sheet lands there, comms_plan.py). Unknown without `comms_planned` in the context.
"""
from __future__ import annotations

import datetime as _dt

import flag_decisions as D
from flag_engine import COMMITTED, Rule, clear, fired, unknown

REPORT_SOON_DAYS = 14        # the same lead time the Tasks page uses (server.REPORTING_LEAD_DAYS)


def cadence(g: dict) -> str:
    """What the grant says it owes — the explicit frequency, else whichever
    per-cadence report dates are filled in."""
    freq = (g.get("reporting_frequency") or "").strip()
    if freq:
        return freq
    named = [label for label, col in (("Monthly", "monthly_report_date"),
                                      ("Quarterly", "quarterly_report_date"),
                                      ("Half-yearly", "half_yearly_report_date"),
                                      ("Annual", "annual_report_date"))
             if (g.get(col) or "").strip()]
    return " + ".join(named)


def _days_between(a: str, b: str) -> int | None:
    try:
        return (_dt.date.fromisoformat(b[:10]) - _dt.date.fromisoformat(a[:10])).days
    except ValueError:
        return None


def _rows(g: dict, ctx: dict):
    """[(row, tied)] for the grant: its own rows, then its account's untied ones. None when the
    context carries no reporting index."""
    if ctx.get("by_grant") is None or ctx.get("by_acct") is None:
        return None
    gid = (g.get("grant_id") or "").strip()
    aid = (ctx.get("acct_id") or {}).get(g.get("account") or "", "")
    own = ctx["by_grant"].get(gid, [])
    shared = ctx["by_acct"].get(aid, [])
    return [(r, True) for r in own] + [(r, False) for r in shared]


def _item(r: dict, d: str, what: str) -> str:
    return (r.get("reporting_id") or "").strip() or f"{what}|{d}"


def _dated(g: dict, ctx: dict):
    """(index, row, tied, deadline, report type) for every row with a deadline."""
    for i, (r, tied) in enumerate(_rows(g, ctx)):
        d = (r.get("deadline") or "")[:10]
        if d:
            yield i, r, tied, d, (r.get("report_type") or "Report")


_NO_INDEX = "The reporting rows were not read for this request."


def _overdue(tied_wanted: bool):
    def check(g, ctx):
        if _rows(g, ctx) is None:
            return unknown(_NO_INDEX)
        today = ctx["today"]
        out = []
        for i, r, tied, d, what in _dated(g, ctx):
            if tied is tied_wanted and d < today:
                # A report tied to THIS grant and past due is the one thing that is red on its
                # own. An account-level row is fanned onto every grant of the account, so scoring
                # it red would let one untied row redden a whole donor — it is amber instead.
                where = "" if tied else " (account-level — not tied to a grant)"
                out.append(fired(f"{what} overdue", f"Due {d}, still open{where}.",
                                 item=_item(r, d, what), seq=i))
        return out or clear()
    return check


def _soon(g, ctx):
    if _rows(g, ctx) is None:
        return unknown(_NO_INDEX)
    today = ctx["today"]
    out = []
    for i, r, tied, d, what in _dated(g, ctx):
        gap = _days_between(today, d)
        if not d < today and gap is not None and gap <= REPORT_SOON_DAYS:
            where = "" if tied else " (account-level — not tied to a grant)"
            out.append(fired(f"{what} due in {gap}d", f"Due {d}{where}.",
                             item=_item(r, d, what), seq=i))
    return out or clear()


def _no_dates(g, ctx):
    rows = _rows(g, ctx)
    if rows is None:
        return unknown(_NO_INDEX)
    if not rows and cadence(g):
        return fired("No reporting dates",
                     f"Grant says it reports {cadence(g)}, but nothing is scheduled.")
    return clear()


def _comms(g, ctx):
    planned = ctx.get("comms_planned")
    if planned is None:
        return unknown("The comms plan was not read for this request.")
    import comms_plan          # owns the sheet's words for "nothing planned" (NULLISH)
    has = any(not comms_plan.nullish(g.get(c))
              for c in ("comms_q1", "comms_q2", "comms_q3", "comms_q4", "comms_ask"))
    if has or (g.get("grant_id") or "") in planned:
        return clear()
    return fired("No comms plan", "A committed grant needs at least one planned update, post or ask. "
                 "Plan one in Comms plan, or mark it Not needed with a note.")


RULES = [
    Rule("REP-OVERDUE", "reporting", "reporting", COMMITTED, "red", False, _overdue(True), 10,
         "A report tied to this grant is past its date and still open."),
    Rule("REP-OVERDUE-ACCT", "reporting", "reporting", COMMITTED, "amber", False, _overdue(False), 10,
         "A report on the account, not tied to a grant, is past its date and still open."),
    Rule("REP-SOON", "reporting", "reporting", COMMITTED, "amber", False, _soon, 10,
         f"An open report is due within {REPORT_SOON_DAYS} days."),
    Rule("REP-NODATES", "reporting", "reporting", COMMITTED, "info", True, _no_dates, 20,
         "The grant names a reporting cadence but nothing is scheduled."),
    Rule("COMMS-NOPLAN", D.FAMILY["COMMS-NOPLAN"], "comms", COMMITTED, D.SEVERITY["COMMS-NOPLAN"], True,
         _comms, 87, "A committed grant with no comms deliverable, ask or engagement planned."),
]
