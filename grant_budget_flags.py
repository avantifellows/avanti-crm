"""The two budget-app warnings a grant can carry, computed for a LIST of grants.

    No budget        the grant is committed and the Budget app holds no line items
                     against its code -- money nobody has planned how to spend.
    Budget mismatch  the Budget app COMMITS MORE than the grant's funds available in the
                     CRM -- almost always a duplicated line (red).
    Under-allocated  the Budget app has allocated LESS than the grant holds -- real money
                     with no plan against it yet, an allocation gap rather than an error
                     (amber). Until 2026-09-24 both read "Amount Mismatch", which left the
                     reader to open the grant to learn which problem it was.

Both already existed as prose call-outs on the grant detail page, one grant at a time
(`grant_guards.budget_gap`, and the old grant-page allocations card's `committed_excess`). Nothing
carried them into a LIST, so the Giving rows, the account page and the Budgets view could
only ever show a per-account roll-up of the *document* flags -- a different thing. This
module is the list-shaped version, and it delegates rather than re-deciding:

  * whether a grant owes a budget at all, and whether it has one, stays
    `grant_guards.budget_gap` (committed-only, AF USA exempt, flexible NOT exempt);
  * what a grant has for the year stays `server._funds_available` (Budgeted + Carry),
    passed in;
  * the committed vocabulary stays `server._grant_phase`, passed in.

The one thing defined here is the mismatch itself, and its direction. Since Dec 2026 its body
lives in flag_rules_money (rules BUD-NONE / BUD-OVER / BUD-UNDER in the flag engine) and `flags`
below is an adapter returning the shape it always had; the constants, `inr`, `committed_by_code`
and `context` stay here.

WHY BOTH DIRECTIONS. Only the over-commitment half was ever surfaced (`committed_excess`),
on the reasoning that the CRM owns what a donor promised so an excess is the Budget app's to
fix. That is still true and still the more serious case -- it is almost always a DUPLICATED
line (a lump sum entered beside its own breakdown). But a grant budgeted for LESS than it
holds is money with no plan against it, which is the same failure "No budget" exists to
catch, just partial. 19 Sep 2026: any disagreement is a mismatch. `direction` keeps
the two tellable apart for anyone who wants to treat them differently.

Tolerance is Rs 1,000. It was Rs 1 (float residue only), which flagged one grant for a Rs 106
under-allocation beside a Rs 3 lakh one and turned the row amber over rounding (Nov 2026
Giving review, P8). A gap under Rs 1,000 is not one anyone would re-plan a budget for.
"""
from __future__ import annotations

import grant_guards

# Below this, a difference is too small to act on (rounding, a few line items), not a disagreement.
TOLERANCE = 1000.0

# The measure on `grant_allocations` that carries what the donor is committed to. The other
# two (Allocated - Budget / - Projection) are the budget app's own internal planning and are
# not a promise, so comparing them to CRM funds would flag every part-planned grant.
COMMITTED_MEASURE = "Committed"

NO_BUDGET = "No budget"
MISMATCH = "Budget mismatch"       # over: the Budget app commits more than the grant holds
UNDER = "Under-allocated"          # under: part of the grant has no Budget-app plan yet


def inr(v: float) -> str:
    """₹ amount by the CRM's one number rule (formatting.fmt_money: ₹1.13Cr / ₹6.4L / ₹66,000),
    on the absolute value: a flag says "₹6.6L over", never "−₹6.6L"."""
    import formatting
    v = abs(v or 0.0)
    return formatting.fmt_money(v, "INR") if v else "₹0"


def committed_by_code(alloc_rows) -> dict[str, float]:
    """{key(grant_code): Committed total} over `grant_allocations` rows for one FY.

    Built ONCE for a whole list, so a 211-row Giving view reads the table once. Committed rows
    come from the daily Budget connector pull (budget_utilisation.committed_rows)."""
    out: dict[str, float] = {}
    for r in alloc_rows or ():
        if (r.get("measure") or "").strip() != COMMITTED_MEASURE:
            continue
        code = grant_guards.key(r.get("grant_code"))
        if code:
            out[code] = out.get(code, 0.0) + float(r.get("annual_inr") or 0)
    return out


def flags(grant, phase, funds, budget_codes, committed) -> list[dict]:
    """The warnings for ONE grant, as [{code, label, detail, direction, delta}].

    `phase`         server._grant_phase(status) -- the committed vocabulary, not re-derived.
    `funds`         server._funds_available(grant, year) -- Budgeted + Carry.
    `budget_codes`  grant_guards.budget_codes(); None disables BOTH rules (can't tell).
    `committed`     the map from committed_by_code().

    An adapter (Dec 2026): the rules are BUD-NONE / BUD-OVER / BUD-UNDER in flag_rules_money,
    run through flag_engine. This returns only what fired, in the shape it always had. No stage
    gate here: the caller's `phase` decides scope, as it always did. A flag switched off on the
    grant, or by a default for its kind (flag_suppressions), is left out.
    """
    import flag_engine
    import flag_rules_money
    import flag_suppressions
    ctx = {"budget_codes": budget_codes, "committed": committed,
           "funds_of": lambda g: funds, "phase_of": lambda s: phase,
           "suppress": flag_suppressions.snapshot()}
    return [r["data"] for r in flag_engine.run(grant, ctx, flag_rules_money.BUDGET_RULES, gate=False)
            if flag_engine.is_open(r)]


def context(fy):
    """(budget_codes, committed) for one FY — build ONCE per list request and pass both to
    `flags` for every row. Separate from `flags` so a 211-row view reads the allocations
    table once instead of once per grant."""
    import webdb
    return grant_guards.budget_codes(), committed_by_code(webdb.rows("grant_allocations", "fy=?", (fy,)))
