"""Two grant fields the fundraising sheets needed and the CRM lacked (Dec 2026).

**MoU status** (`grants.mou_status`): Attached / Draft / WIP / No MoU, blank = not set.
Where the grant's agreement stands. `mou_link` is the file; `mou_summary` is what the MoU
says; this is the one-word state the Donor MoU FY 26-27 sheet tracked in a column, so the
team can filter Giving for "which committed grants still have no signed MoU".

**Utilised amount** (`grants.utilised_amount` + `grants.utilised_as_of`): how much of the
grant has been SPENT, as of a date — the number the Donor Utilisation Dashboard and Donor
Reporting sheets carried. One figure per grant, not one per year column (5 Dec 2026):
a new year's figure overwrites the old one, and the as-of date says which year it belongs to.

    utilised_pct = utilised_amount ÷ funds available for the year containing utilised_as_of

"Funds available" is `server._funds_available` (budgeted + carry forward — never re-derived
here), read for the year on the grant's own calendar: AF USA books calendar years (the
`fy26_*` columns are CY2026), AF India fiscal years April–March (`fy27_*` = Apr 2026–Mar 2027).
Worked example: an AF India grant with fy27_amount 50,00,000 and fy27_carry 10,00,000,
utilised 45,00,000 as of 2026-11-30 → November 2026 is in FY27 → 45 L ÷ 60 L = 75%.
The same figures dated 2027-04-15 would be read against FY28 instead.

Not to be confused with `grants.utilisation` (Full utilisation / Carry forward allowed): that
is the donor's spend RULE, sent to the Budget app; this is the spend AMOUNT.
"""
from __future__ import annotations

MOU_STATUSES = ["Attached", "Draft", "WIP", "No MoU"]


def as_of_year(entity: str, as_of: str) -> int | None:
    """The fyNN column number the as-of date falls in, on the entity's own calendar."""
    try:
        y, m = int(str(as_of)[:4]), int(str(as_of)[5:7])
    except ValueError:
        return None
    if entity == "AF USA":
        return y % 100                       # calendar year: CY2026 → fy26
    return (y + 1 if m >= 4 else y) % 100    # fiscal year ending March: Apr 2026 → FY27


def view(g: dict, funds_available) -> dict:
    """The hand-entered figure, for a grant the daily Budget pull does not carry (the grant page's
    fallback, and Giving's through budget_utilisation.utilised): the year it is measured against,
    that year's funds available, and the percentage. Blank strings when there is no figure,
    no date, or nothing available that year (a % of zero is not a number anyone can use)."""
    out = {"utilised_year": "", "utilised_base": "", "utilised_pct": ""}
    amt, as_of = str(g.get("utilised_amount") or "").strip(), str(g.get("utilised_as_of") or "").strip()
    if not amt or not as_of:
        return out
    year = as_of_year(g.get("entity") or "AF India", as_of)
    if year is None:
        return out
    base = funds_available(g, year)
    out.update(utilised_year=year, utilised_base=base)
    try:
        if base:
            out["utilised_pct"] = round(100 * float(amt) / base)
    except ValueError:
        pass
    return out


def getGrantUtilised(user, grant_id):
    """RPC: the grant page re-reads its Utilised % after an inline edit of the figure, its date,
    or the year's budget / carry — without refetching the whole page (getGrantFull)."""
    import server
    import webdb
    g = webdb.one("grants", "grant_id", grant_id)
    if not g:
        raise ValueError("Grant not found")
    return view(g, server._funds_available)

