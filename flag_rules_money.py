"""Flag rules, money family: the Budget app against the CRM, and FR's check of the line budgets.

Moved unchanged (Dec 2026, PR 2 of the grant page redesign) from grant_budget_flags.flags()
(BUD-*) and compliance.flags() (FR-*). grant_budget_flags keeps its constants, `inr`,
`committed_by_code` and `context`; its `flags` is now an adapter over the BUD rules here.

  BUD-NONE   the grant owes a budget (grant_guards.owes_budget: committed, not AF USA, not
             archived) and the Budget app holds no line items for its code. Red.
  BUD-OVER   the Budget app's Committed total is more than TOLERANCE above the CRM's funds
             available for the year. Red: almost always a duplicated line.
  BUD-UNDER  the same, more than TOLERANCE below. Amber: money with no plan against it yet.
             All three are unknown when the Budget app could not be read (codes = None); OVER
             and UNDER are also unknown on a grant with no budget, as there is nothing to compare.
  FR-UNCHECKED, FR-CHANGED, FR-DIFFERS
             FR's check of the Committed line budgets against the MoU (budget_utilisation owns
             the state). Unchecked is info: on 18 Dec 2026 every grant started unchecked, and
             turning ~50 rows amber overnight would bury the flags that mean something is wrong.
             Unknown when the context has no line checks; clear for a grant the pull does not
             carry (nothing to check).

The context these read: `budget_codes` (grant_guards.budget_codes(), None = unreadable),
`committed` (grant_budget_flags.committed_by_code), `funds_of(grant)` (server._funds_available
for the year), optional `phase_of(status)`, and `line_checks` (budget_utilisation.check_context).

PROPOSED (PR 7, Dec 2026). Built with docs/FLAGS.md's recommended setting and registered switched
off (flag_decisions.SWITCHED_ON); their thresholds are flag_decisions constants.
  PAY-OVERDUE    a payout whose schedule status is "due" (grant_disbursements.schedule owns it:
                 due on or after 1 Apr 2026, date passed, received_on blank, linked gifts do not
                 cover it). One result per payout. Unknown without `payouts` in the context.
  BUD-LINE-OVER  a donor line in the daily Budget pull whose year-end (actuals + projection) is
                 over its line budget, on the ROUNDED % as the grant page shows it (grant_budget.js
                 _gbOver); by default only on a grant whose donor holds us to line items
                 (line_item_adherence = Yes, decision 2). One result per line.
  BUD-UNSPENT    year-end below UNSPENT_BELOW_PCT of the CRM's funds available, on a grant whose
                 utilisation rule is Full utilisation: the money unspent is lost.
                 Both are unknown without `budget_pull` (no pull yet), clear for a grant the pull
                 does not carry (AF USA, no code).
FR-UNCHECKED stays info unless flag_decisions.FR_UNCHECKED_AMBER_FROM names a date (decision 3).
"""
from __future__ import annotations

import re

import budget_utilisation
import flag_decisions as D
import formatting
import grant_budget_flags as gbf
import grant_guards
from flag_engine import COMMITTED, Rule, clear, fired, phase_of, unknown


def budget_verdict(grant, phase, funds, budget_codes, committed) -> list[dict]:
    """The warnings for ONE grant, as [{code, label, detail, direction, delta}] — the body of
    grant_budget_flags.flags as it stood on 21 Dec 2026, unchanged.

    `phase`         server._grant_phase(status) -- the committed vocabulary, not re-derived.
    `funds`         server._funds_available(grant, year) -- Budgeted + Carry.
    `budget_codes`  grant_guards.budget_codes(); None disables BOTH rules (can't tell).
    `committed`     the map from committed_by_code().

    Scope is deliberately `budget_gap`'s: a grant that does not yet owe a budget cannot be
    mismatched against one either, so an open ask is never flagged for failing to agree with
    a budget nobody has written.
    """
    gap = grant_guards.budget_gap(grant, budget_codes, phase)
    if gap:
        return [{"code": "no_budget", "label": gbf.NO_BUDGET, "detail": gap,
                 "direction": "", "delta": 0.0}]
    # No gap means either "budgeted, and fine" or "out of scope" (archived / not committed /
    # AF USA / rule disabled). Only the first earns a mismatch check. ASK the guard — an
    # earlier version of this restated three of its four conditions and lost the AF USA
    # exemption, which made every committed AF USA grant mismatch-eligible.
    if not grant_guards.owes_budget(grant, budget_codes, phase):
        return []
    code = grant_guards.key(grant.get("grant_code"))
    delta = round((committed or {}).get(code, 0.0) - (funds or 0.0), 2)
    if abs(delta) <= gbf.TOLERANCE:
        return []
    over = delta > 0
    inr = gbf.inr
    detail = (
        ("Budget mismatch: the Budget app commits %s MORE than this grant has funds for. The "
         "CRM is the record of what the donor promised, so this is the Budget app's to fix -- "
         "check its line items for a duplicate: a lump sum entered beside its own breakdown, "
         "or the same line twice under slightly different names.") % inr(delta)
        if over else
        ("Under-allocated: the Budget app has allocated %s LESS than this grant holds. The "
         "money is real; that part of it has no plan against it yet -- allocate it in the "
         "Budget app.") % inr(delta))
    # The amount rides in the label so the chip alone answers "which problem, how big".
    label = f"{gbf.MISMATCH} · {inr(delta)} over" if over else f"{gbf.UNDER} · {inr(delta)}"
    return [{"code": "mismatch", "label": label, "detail": detail,
             "direction": "over" if over else "under", "delta": delta}]


_UNREADABLE = "The Budget app could not be read."


def _verdict(g, ctx):
    funds_of = ctx.get("funds_of")
    funds = funds_of(g) if funds_of else 0.0
    return budget_verdict(g, phase_of(g.get("status"), ctx), funds, ctx.get("budget_codes"),
                          ctx.get("committed"))


def legacy_code(f: dict) -> str:
    """Which BUD rule an old-shape grant_budget_flags dict is (the severity rule compliance
    used: red for no budget or over, amber otherwise)."""
    if f.get("code") == "no_budget":
        return "BUD-NONE"
    return "BUD-OVER" if f.get("direction") == "over" else "BUD-UNDER"


def _budget(code: str):
    def check(g, ctx):
        if ctx.get("budget_codes") is None:
            return unknown(_UNREADABLE)
        v = _verdict(g, ctx)
        if code != "BUD-NONE" and v and v[0]["code"] == "no_budget":
            return unknown("No budget in the Budget app to compare with.")
        hits = [fired(f["label"], f["detail"], item=g.get("grant_code") or "", seq=i, data=f)
                for i, f in enumerate(v) if legacy_code(f) == code]
        return hits or clear()
    return check


def given_from_budget_flags(budget_flags) -> dict:
    """{BUD code: [outcome]} from a list grant_budget_flags.flags already produced, for
    flag_engine.run(given=...): compliance.flags is handed that list rather than running the
    budget rules a second time. Order within the list is kept (seq)."""
    out = {"BUD-NONE": [], "BUD-OVER": [], "BUD-UNDER": []}
    for i, f in enumerate(budget_flags or []):
        out[legacy_code(f)].append(fired(f.get("label") or "Budget", f.get("detail") or "",
                                         seq=i, data=f))
    return {k: (v or [clear()]) for k, v in out.items()}


def _fr(state: str):
    def check(g, ctx):
        if ctx.get("line_checks") is None:
            return unknown("FR's line-budget checks were not read for this request.")
        lc = budget_utilisation.check_for(g, ctx["line_checks"])
        if not lc or lc["state"] != state:
            return clear()
        amt, inr = gbf.inr(lc["total"]), gbf.inr
        if state == "unchecked":
            return fired("Line budget not checked",
                         f"FR: check the Budget app's line budgets ({amt}) against the MoU or grant "
                         "document, in the grant page's Budget section.",
                         severity=_unchecked_severity(ctx))
        if state == "changed":
            return fired("Line budget changed since FR check",
                         f"Checked by {lc['by']} on {lc['at'][:10]} at {inr(lc['checked_total'])}; the "
                         f"Budget app now holds {amt}. Check it against the document again.")
        return fired("Line budget differs from MoU", f"{lc['note']} (FR, {lc['by']}, {lc['at'][:10]}).")
    return check


def _unchecked_severity(ctx) -> str | None:
    """Amber from flag_decisions.FR_UNCHECKED_AMBER_FROM on (decision 3); None = the rule's own
    (info) while no date is set."""
    start = D.FR_UNCHECKED_AMBER_FROM
    return "amber" if start and str(ctx.get("today") or "")[:10] >= start else None


# --- proposed (switched off: flag_decisions.SWITCHED_ON) --------------------------------------

def _pay_overdue(g, ctx):
    pay = ctx.get("payouts")
    if pay is None:
        return unknown("The disbursement schedules were not read for this request.")
    cur = (g.get("currency") or "INR").upper()
    hits = []
    for i, r in enumerate(pay.get(g.get("grant_id") or "", [])):
        if r.get("status") not in D.PAY_OVERDUE_STATUSES:
            continue
        amt = formatting.fmt_money(float(r.get("amount") or 0), (r.get("currency") or cur).upper())
        note = f" ({r['note']})" if r.get("note") else ""
        hits.append(fired("Payout overdue",
                          f"{amt} was due on {r.get('due_date')}{note} and nothing linked covers it. "
                          "Link the gift that paid it to this grant, or set Received on for the payout.",
                          item=r.get("disb_id") or "", seq=i, severity=D.SEVERITY["PAY-OVERDUE"]))
    return hits or clear()


_NO_PULL = "The daily Budget app pull has not run yet."


def _pulled(g, ctx):
    """(pull row, None) or (None, outcome) for the line rules."""
    pull = ctx.get("budget_pull")
    if pull is None:
        return None, unknown(_NO_PULL)
    row = pull.get((g.get("grant_code") or "").strip().upper())
    return (row, None) if row else (None, clear())


def _line_over(g, ctx):
    row, out = _pulled(g, ctx)
    if out:
        return out
    if D.LINE_OVER_ADHERENT_ONLY and (g.get("line_item_adherence") or "").strip().lower() != "yes":
        return clear()
    hits = []
    for i, ln in enumerate(row["lines"]):
        funds, eoy = ln.get("funds") or 0, (ln.get("actuals") or 0) + (ln.get("projection") or 0)
        pct = budget_utilisation._pct(eoy, funds)
        if pct != "" and pct > 100:
            name = ln.get("line") or "(grant level)"
            hits.append(fired(f"{name} over its line budget",
                              f"Year-end {gbf.inr(eoy)} against a line budget of {gbf.inr(funds)} ({pct}%). "
                              "The donor holds us to line items: move money between lines in the Budget "
                              "app, cut the projection, or record that the donor approved it.",
                              item=name, seq=i))
    return hits or clear()


def _unspent(g, ctx):
    row, out = _pulled(g, ctx)
    if out:
        return out
    if not re.search("full", g.get("utilisation") or "", re.I):
        return clear()
    funds_of = ctx.get("funds_of")
    if funds_of is None:
        return unknown("The grant's funds available were not worked out for this request.")
    funds = funds_of(g) or 0.0
    eoy = row["actuals"] + row["projection"]
    pct = budget_utilisation._pct(eoy, funds)
    if pct == "" or pct >= D.UNSPENT_BELOW_PCT:
        return clear()
    return fired(f"{gbf.inr(funds - eoy)} unspent at year end",
                 f"Year-end (actuals and projection) is {gbf.inr(eoy)}, {pct}% of the {gbf.inr(funds)} "
                 "available. The rule is Full utilisation, so unspent money is lost: plan the spend, or "
                 "record that the donor agreed a carry-over.", item=g.get("grant_code") or "")


BUDGET_RULES = [
    Rule("BUD-NONE", "budget", "budget", COMMITTED, "red", True, _budget("BUD-NONE"), 60,
         "Committed AF India grant with no line items in the Budget app."),
    Rule("BUD-OVER", "budget", "budget", COMMITTED, "red", True, _budget("BUD-OVER"), 60,
         "The Budget app commits more than the grant's funds available for the year."),
    Rule("BUD-UNDER", "budget", "budget", COMMITTED, "amber", True, _budget("BUD-UNDER"), 60,
         "The Budget app has allocated less than the grant's funds available for the year."),
]

RULES = BUDGET_RULES + [
    Rule("FR-UNCHECKED", "budget", "budget", COMMITTED, "info", False, _fr("unchecked"), 70,
         "FR has not checked the line budgets against the MoU."),
    Rule("FR-CHANGED", "budget", "budget", COMMITTED, "amber", False, _fr("changed"), 70,
         "The line budgets changed after FR checked them."),
    Rule("FR-DIFFERS", "budget", "budget", COMMITTED, "amber", True, _fr("differs"), 70,
         "FR found the line budgets differ from the MoU."),
    Rule("PAY-OVERDUE", D.FAMILY["PAY-OVERDUE"], "payouts", COMMITTED, D.SEVERITY["PAY-OVERDUE"], True,
         _pay_overdue, 80, "A scheduled payout is past due and nothing linked to the grant covers it."),
    Rule("BUD-LINE-OVER", D.FAMILY["BUD-LINE-OVER"], "budget", COMMITTED, D.SEVERITY["BUD-LINE-OVER"], True,
         _line_over, 81, "A donor line's year-end is over its line budget, on a grant held to line items."),
    Rule("BUD-UNSPENT", D.FAMILY["BUD-UNSPENT"], "budget", COMMITTED, D.SEVERITY["BUD-UNSPENT"], True,
         _unspent, 82, "Money projected unspent at year end on a Full utilisation grant."),
]
