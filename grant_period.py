#!/usr/bin/env python3
"""The period a grant covers, as a label that sorts chronologically.

Wanted so that organising donor files by grant shows which grant came first. The label leads with
the period precisely so an ordinary A-Z sort is also a time order:

    FY 2020-21 to FY 2022-23 - Karnataka JNV Test Prep
    FY 2023-24 - HO Costs
    CY 2024-2026 - Haryana Online Learning

Derived, not written into `grant_name`. Two reasons, both measured on prod (251 live grants):

  * only 107 grants have a period at all, so renaming would prefix 43% and leave a sorted list that
    still does not show chronology for the majority. Deriving costs nothing for the 144 without one
    and starts working the moment someone fills their dates.
  * 86 grant names ALREADY embed a period — "Acme Grant (FY21-22)", "Unrestricted (CY21-22)" — and
    some contradict the structured dates (that first one runs CY 2022; the second CY 2022-2023).
    Prefixing the stored name would have produced two periods per grant, disagreeing with each other.

`start_date`/`end_date` are preferred over the `fyNN_amount` span: they are the structured term the
grant gate reads, and a grant can be signed for a period before any money is booked against a year.
The FY span is the fallback, and today the two have identical coverage because the dates were
backfilled from it.

Entity decides the calendar: AF India books April-March and is labelled by the FY end year, AF USA
books January-December and is labelled by the plain calendar year.
"""
from __future__ import annotations

import re

def _fy_label(end_yy: int) -> str:
    """26 -> "FY 2025-26" — AF India labels a financial year by the year it ENDS in."""
    return "FY %d-%02d" % (2000 + end_yy - 1, end_yy % 100)


def _funded_years(grant: dict) -> list[int]:
    out = []
    for key, val in (grant or {}).items():
        m = re.fullmatch(r"fy(\d\d)_amount", key or "")
        if not m:
            continue
        try:
            if float(re.sub(r"[^\d.\-]", "", str(val or "0")) or 0) > 0:
                out.append(int(m.group(1)))
        except ValueError:
            pass
    return sorted(out)


def _years_from_dates(grant: dict, usa: bool) -> tuple[int, int] | None:
    """(first, last) two-digit period markers from start_date/end_date, or None.

    An AF India term runs April-March, so a start in Jan-Mar belongs to the FY that ENDS that year
    while Apr-Dec belongs to the FY ending the next one. Getting this backwards would label a grant
    a whole year early.
    """
    s, e = str(grant.get("start_date") or "")[:10], str(grant.get("end_date") or "")[:10]
    m1, m2 = re.match(r"(\d{4})-(\d{2})", s), re.match(r"(\d{4})-(\d{2})", e)
    if not m1 and not m2:
        return None
    m1 = m1 or m2
    m2 = m2 or m1

    def marker(m):
        year, month = int(m.group(1)), int(m.group(2))
        if usa:
            return year % 100
        return (year % 100) if month <= 3 else (year + 1) % 100

    a, b = marker(m1), marker(m2)
    return (a, b) if a <= b else (b, a)


def label(grant: dict) -> str:
    """"FY 2025-26 to FY 2027-28" / "CY 2024-2026" / "" when the grant has no period."""
    grant = grant or {}
    usa = "USA" in str(grant.get("entity") or "").upper()
    span = _years_from_dates(grant, usa)
    if span is None:
        ys = _funded_years(grant)
        if not ys:
            return ""
        span = (ys[0], ys[-1])
    first, last = span
    if usa:
        return "CY %d" % (2000 + first) if first == last else "CY %d-%d" % (2000 + first, 2000 + last)
    return _fy_label(first) if first == last else "%s to %s" % (_fy_label(first), _fy_label(last))


def prefixed(grant: dict) -> str:
    """The display name: derived period first so A-Z is also chronological, then the name VERBATIM.

    An earlier version stripped a period already embedded in the name, to avoid reading
    "FY 2020-21 to FY 2022-23 - Karnataka JNV Test Prep (FY20-23)". Running it over the real grants
    killed that idea twice over:

      * "Example — JNV Test Prep (FY19-24)" has no dates and no booked amounts, so there was no
        derived period to replace the stripped one with — the label lost the only period the grant had.
      * the team's shorthand is ambiguous, so "agrees" cannot be decided. "FY20-23" is a SPAN written
        with start years (FY 2020-21 through FY 2022-23) while "Acme FY 25-26" is a SINGLE year.
        Any comparison that gets one right gets the other wrong, and a wrong answer here either hides
        a real conflict or invents one.

    So the name is never edited. Some labels carry the period twice, which is cosmetic; the
    alternative was silently overriding the name the team uses. Where the two genuinely disagree —
    "Acme FY 25-26" has a term of 2024-04-01 to 2027-03-31 — both are visible and a human can see
    that one of them needs fixing.
    """
    grant = grant or {}
    name = str(grant.get("grant_name") or "").strip() or str(grant.get("grant_id") or "")
    per = label(grant)
    return f"{per} - {name}" if per else name
