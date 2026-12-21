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
"""
from __future__ import annotations

import budget_utilisation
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
                         "document, in the grant page's Budget section.")
        if state == "changed":
            return fired("Line budget changed since FR check",
                         f"Checked by {lc['by']} on {lc['at'][:10]} at {inr(lc['checked_total'])}; the "
                         f"Budget app now holds {amt}. Check it against the document again.")
        return fired("Line budget differs from MoU", f"{lc['note']} (FR, {lc['by']}, {lc['at'][:10]}).")
    return check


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
]
