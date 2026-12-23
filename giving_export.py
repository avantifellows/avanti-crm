"""Derived columns for the Giving page's CSV export (server.exportGivingView).

Owns two things only that export needs:

  - the entity's fiscal calendar — which `fyNN_amount` column IS "this year", and what
    a human calls it. AF India books grants on the fiscal year (Apr-Mar: FY27 = fy27 =
    2026-04-01..2027-03-31); AF USA books on the calendar year (2026 = fy26), so between
    January and March USA and India read the same column and from April USA is one
    column behind. "This year" is worked out from `today()`, never typed in: the old
    literals (26/27 here, 2026 date windows in server._giving_maps) silently showed zero
    current-year giving each January and April until someone edited the code.

  - the FUNDS AVAILABLE columns, one per year from the viewed one forward:

        funds available (year) = fyNN_amount (Budgeted) + fyNN_carry (Carry forward)

    Both halves live on the grant and are stored apart so the split survives; they are
    summed at read time so there is one number to plan against. That is the same sum the
    Giving screen shows (server.getPipeline) and the budget feed carries
    (budget_feed._CARRY_COL). A carry belongs to the grant still SPENDING the money;
    stored on the old grant as well, it double-counts.

A year's cell is left BLANK when the grant has neither half for it, so the out-years
don't fill the sheet with zeros that look like real planning figures.
"""
import datetime as _dt
import re

# The last year the grants table has columns for (webdb.HUMAN_DDL amounts run fy21-fy32,
# carries fy26-fy32). Bump both together or the export silently stops at the old horizon.
LAST_YEAR = 32

# The first year that has a carry column at all. Earlier years have an amount only, so
# their funds available IS the amount — still true, just never a sum.
FIRST_CARRY_YEAR = 26


def _num(v) -> float:
    try:
        return float(re.sub(r"[^0-9.\-]", "", str(v))) if v not in (None, "") else 0.0
    except (TypeError, ValueError):
        return 0.0


# The Giving view looks back any number of years, and ONE year ahead: back = NEXT (-1) is
# the year after the current one (in Dec 2026: FY28 for AF India, calendar 2027 = fy27 for
# AF USA). That is
# where a gift committed for next year lives — a pledge toward a centre opening in 2028 — and
# without it the money was on the grant but on no screen. One year, not more: further out the
# grants carry long-tail instalments that belong on the grant page, not a year's funnel.
NEXT = -1


def view_back(back) -> int:
    """The `back` a Giving view may use: an int, never further ahead than NEXT. Junk → 0."""
    try:
        return max(int(back or 0), NEXT)
    except (TypeError, ValueError):
        return 0


def today() -> _dt.date:
    """The date every Giving view treats as now. One function, so the grant column, the
    donation windows and the labels can never disagree about the year, and so a test can
    pin the date (tests/conftest.py does, for the whole suite)."""
    return _dt.date.today()


def current_year(entity, on: _dt.date | None = None) -> int:
    """The two-digit fyNN year that is current for the entity on `on` (default today()).
    AF USA: the calendar year. AF India: the fiscal year, named by the March it ends in."""
    d = on or today()
    if (entity or "AF India") == "AF USA":
        return d.year % 100
    return (d.year + 1 if d.month >= 4 else d.year) % 100


def year_of(entity, back=0) -> int:
    """The two-digit fyNN year a Giving view is looking at. `back` shifts N years earlier
    (negative = later: NEXT is the year after the current one)."""
    return current_year(entity) - int(back or 0)


def year_bounds(entity, nn: int) -> tuple[str, str]:
    """(first day, last day) of year fyNN as ISO dates, for comparing to a gift's date.
    AF USA fy26 = 2026-01-01..2026-12-31; AF India fy27 = 2026-04-01..2027-03-31."""
    y = 2000 + int(nn)
    if (entity or "AF India") == "AF USA":
        return f"{y}-01-01", f"{y}-12-31"
    return f"{y - 1}-04-01", f"{y}-03-31"


def year_label(entity, nn: int) -> str:
    """How the entity names that year: AF USA counts calendar years ("2026"), AF India
    fiscal ones ("FY27")."""
    return str(2000 + nn) if (entity or "AF India") == "AF USA" else "FY%02d" % nn


def this_year(entity) -> dict:
    """{nn, label}: the entity's current year as the grant and account pages use it: which
    fyNN columns to read and save, and what to call them. Sent with each grant, because the
    two entities' years differ and the pages must not work the year out again."""
    nn = year_of(entity)
    return {"nn": nn, "label": year_label(entity, nn)}


def period(entity, back=0):
    """(amount-column, period-label) for a Giving view."""
    nn = year_of(entity, back)
    return "fy%d_amount" % nn, year_label(entity, nn)


def funds_years(entity, back=0) -> list[int]:
    """The years the export carries a Funds available column for: the viewed year and
    every later one the schema has columns for. Forward-looking on purpose — this is the
    money a grant still has to spend, so a past year's is history, not a plan."""
    return list(range(year_of(entity, back), LAST_YEAR + 1))


def funds_column(nn: int) -> str:
    return "_funds_fy%d" % nn


def funds_total(grant: dict, nn: int) -> float:
    """Budgeted + Carry forward for one year, always numeric (0.0 for nothing).

    This is the figure to SCOPE and SORT a Giving view by, because it is what getPipeline
    puts on screen. Using the budgeted half alone is a bug with teeth: six live AF India
    grants hold FY27 money that is *entirely* carry forward (one alone Rs 1.79 cr; the six
    Rs 3.82 cr between them). Filtering or
    ranking on `fyNN_amount` reads all six as zero, which dropped them from every past-year
    export and sank them to the bottom of the current one while the screen showed the money.
    """
    return _num(grant.get("fy%d_amount" % nn)) + _num(grant.get("fy%d_carry" % nn))


def funds_available(grant: dict, nn: int):
    """The CELL value: funds_total, or "" when the grant has neither half for that year —
    so an empty cell reads as "nothing booked" rather than "budgeted nothing"."""
    amt, carry = grant.get("fy%d_amount" % nn), grant.get("fy%d_carry" % nn)
    if str(amt or "").strip() == "" and str(carry or "").strip() == "":
        return ""
    return _num(amt) + _num(carry)


def add_funds_columns(row: dict, entity, back=0) -> dict:
    """Write the Funds available cells onto an export row (in place); returns the row."""
    for nn in funds_years(entity, back):
        row[funds_column(nn)] = funds_available(row, nn)
    return row


def window(grant: dict, nn: int) -> dict:
    """The Giving sheet's three year columns around the viewed year fyNN: the year before,
    the year itself and the year after, each split into its BUDGETED and CARRY halves.

    The sheet shows their sum (funds available, as everywhere on Giving) and edits the
    budgeted half, which is the field a person sets; a carry is the money a grant brought
    forward, so typing over the sum would have folded it into the budget. Years outside the
    grants table's columns come back as 0, never as a column that does not exist."""
    yrs = (nn - 1, nn, nn + 1)
    ok = lambda y: FIRST_AMOUNT_YEAR <= y <= LAST_YEAR
    return {"yr_budgeted": [_num(grant.get("fy%d_amount" % y)) if ok(y) else 0.0 for y in yrs],
            "yr_carry": [_num(grant.get("fy%d_carry" % y)) if ok(y) and y >= FIRST_CARRY_YEAR else 0.0
                         for y in yrs]}


# Every year the grants table holds an amount column for. Carries start at FIRST_CARRY_YEAR.
FIRST_AMOUNT_YEAR = 21


def export_labels(entity, back=0, currency="") -> dict:
    """Column key -> CSV header for EVERY money column in the export. The backend owns these
    because only it knows whether the entity counts fiscal or calendar years.

    The raw columns are named `fy27_amount` / `fy27_carry`, which header-ise to "Fy27 Amount"
    and "Fy27 Carry" — and with twelve amount years and seven carry years beside a
    "Funds available FY27" and a "_period_amount", the file had four different FY27 money
    columns and no way to tell which was which. Naming all three halves of a year in the same
    words the page uses is the whole fix:

        Budgeted FY27 (INR) · Carry forward FY27 (INR) · Funds available FY27 (INR)
    """
    suffix = " (%s)" % currency if currency else ""
    out: dict[str, str] = {}
    for nn in range(FIRST_AMOUNT_YEAR, LAST_YEAR + 1):
        yr = year_label(entity, nn)
        out["fy%d_amount" % nn] = "Budgeted %s%s" % (yr, suffix)
        if nn >= FIRST_CARRY_YEAR:
            out["fy%d_carry" % nn] = "Carry forward %s%s" % (yr, suffix)
    for nn in funds_years(entity, back):
        out[funds_column(nn)] = "Funds available %s%s" % (year_label(entity, nn), suffix)
    return out


def has_any_funds(grant: dict) -> bool:
    """True if the grant holds Budgeted or Carry forward money in ANY year the schema has."""
    return any(funds_total(grant, nn) for nn in range(FIRST_AMOUNT_YEAR, LAST_YEAR + 1))


def in_view(grant: dict, nn: int, back=0, funnel: dict | None = None) -> bool:
    """Does a grant belong on the Giving view for year fyNN? The one scope rule that
    getPipeline and exportGivingView share.

      - Money in the viewed year (Budgeted + Carry > 0) → yes, in every view. Funds
        available, not the budgeted half: some grants hold a year's money entirely as carry
        forward, and reading `fyNN_amount` alone dropped them while the screen showed it.
      - Money only in OTHER years → no. A grant whose first money is in FY28 belongs on the
        FY28 view only; listing it on FY27 put next year's renewals and proposals in this
        year's Pipeline at ₹0.
      - No money in any year (an "undated" grant) → it cannot be placed in a year, so it
        shows on the current view, and, when it is still an open ask (a chase, a Qualified
        lead, a proposal not yet priced), on the next year's view too, so a chase is carried
        forward instead of vanishing when the picker moves on. Past years never show it.

    `funnel` is a grant_funnel.funnel() to reuse inside a loop (optional).
    """
    if funds_total(grant, nn):
        return True
    if has_any_funds(grant):
        return False
    back = view_back(back)
    if back == 0:
        return True
    if back != NEXT:
        return False
    import grant_funnel                  # lazy: grant_funnel reads the admin lists
    return grant_funnel.bucket(grant.get("status"), funnel) in ("cultivation", "pipeline")
