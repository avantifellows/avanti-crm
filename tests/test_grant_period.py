"""The derived grant period label — "FY 2025-26 to FY 2027-28 - <name>".

Wanted so that organising donor files by grant shows which grant came first. The tree already sorts
its grant branches alphabetically, so leading with the period makes A-Z a time order for free — which
only holds if the label is formatted consistently.

Derived rather than written into `grant_name`, because on prod only 107 of 251 live grants have a
period at all (renaming would prefix 43% and still not order the rest) and 86 names already embed one,
some contradicting the structured dates.
"""
from __future__ import annotations

import grant_period as GP


def _g(**kw):
    base = {"grant_id": "G-1", "grant_name": "Test Prep", "entity": "AF India"}
    base.update(kw)
    return base


# ---- AF India: April-March, labelled by the year the FY ENDS -----------------------------------

def test_an_india_term_starting_in_april_belongs_to_the_next_fy():
    """April 2025 is FY 2025-26, not FY 2024-25. Reading this backwards would label every grant that
    starts in the Apr-Dec window a whole year early — which is most of them."""
    assert GP.label(_g(start_date="2025-04-01", end_date="2026-03-31")) == "FY 2025-26"


def test_an_india_term_starting_in_january_belongs_to_the_fy_that_ends_that_year():
    """Jan-Mar is the tail of the PREVIOUS financial year: Feb 2026 is still FY 2025-26."""
    assert GP.label(_g(start_date="2026-02-01", end_date="2026-03-31")) == "FY 2025-26"


def test_a_multi_year_india_term_reads_as_a_span():
    assert GP.label(_g(start_date="2025-04-01", end_date="2027-03-31")) == "FY 2025-26 to FY 2026-27"


def test_a_term_given_backwards_is_still_ordered():
    """A start after the end is bad data, not a reason to emit a reversed label."""
    assert GP.label(_g(start_date="2027-03-31", end_date="2025-04-01")) == "FY 2025-26 to FY 2026-27"


# ---- AF USA: calendar year --------------------------------------------------------------------

def test_a_usa_grant_is_labelled_by_calendar_year():
    """AF USA books Jan-Dec, so an FY label would simply be wrong."""
    assert GP.label(_g(entity="AF USA", start_date="2024-04-01", end_date="2024-11-30")) == "CY 2024"
    assert GP.label(_g(entity="AF USA", start_date="2024-01-01", end_date="2026-12-31")) == "CY 2024-2026"


def test_the_month_does_not_shift_a_usa_period():
    """The Apr-Mar rule must not leak into the calendar-year entity."""
    assert GP.label(_g(entity="AF USA", start_date="2024-02-01", end_date="2024-04-01")) == "CY 2024"


# ---- the fyNN fallback ------------------------------------------------------------------------

def test_the_funded_years_are_used_when_there_are_no_dates():
    """Dates are preferred — they are the structured term the grant gate reads, and a grant can be
    signed for a period before money is booked to a year — but the FY span still answers."""
    assert GP.label(_g(fy24_amount="500000", fy25_amount="250000")) == "FY 2023-24 to FY 2024-25"
    assert GP.label(_g(entity="AF USA", fy24_amount="1000")) == "CY 2024"


def test_a_zero_or_blank_amount_is_not_a_funded_year():
    assert GP.label(_g(fy24_amount="0", fy25_amount="", fy26_amount="1,00,000")) == "FY 2025-26"


def test_dates_win_over_the_amounts():
    g = _g(start_date="2020-04-01", end_date="2021-03-31", fy26_amount="999")
    assert GP.label(g) == "FY 2020-21"


def test_a_grant_with_no_period_gets_no_label():
    """139 of 251 live grants are in this state. They must read normally, not carry a placeholder."""
    assert GP.label(_g()) == ""
    assert GP.prefixed(_g()) == "Test Prep"


# ---- the display name -------------------------------------------------------------------------

def test_the_period_leads_so_a_plain_sort_is_chronological():
    """The whole point: the tree sorts grant branches with Object.keys().sort()."""
    labels = sorted([
        GP.prefixed(_g(grant_name="Later", start_date="2026-04-01", end_date="2027-03-31")),
        GP.prefixed(_g(grant_name="Earlier", start_date="2020-04-01", end_date="2021-03-31")),
        GP.prefixed(_g(grant_name="Middle", start_date="2023-04-01", end_date="2024-03-31")),
    ])
    assert [x.split(" - ")[1] for x in labels] == ["Earlier", "Middle", "Later"]


def test_an_unnamed_grant_falls_back_to_its_id():
    assert GP.prefixed({"grant_id": "ACM-SCH", "grant_name": "", "entity": "AF India",
                        "start_date": "2021-04-01", "end_date": "2022-03-31"}) == "FY 2021-22 - ACM-SCH"


def test_missing_or_junk_input_does_not_raise():
    assert GP.label({}) == "" and GP.label(None) == ""
    assert GP.prefixed(None) == ""
    assert GP.label(_g(start_date="not-a-date", end_date="")) == ""


def test_a_name_with_no_derivable_period_is_left_exactly_as_it_is():
    """Found by running this over the real grants. "Sample Programme — JNV Test Prep (FY19-24)" has no dates and
    no booked amounts, so an earlier version that stripped the embedded period left it with nothing in
    front — destroying the only period information the grant had."""
    g = {"grant_id": "EXF-SAMPLE", "grant_name": "Sample Programme — JNV Test Prep (FY19-24)",
         "entity": "AF India"}
    assert GP.label(g) == ""
    assert GP.prefixed(g) == "Sample Programme — JNV Test Prep (FY19-24)"


def test_the_name_is_never_edited_even_when_it_repeats_the_period():
    """The team's shorthand is ambiguous — "FY20-23" is a SPAN written with start years, while
    "Acme FY 25-26" is a SINGLE year — so "does the name agree with the term" cannot be decided.
    Any rule that gets one right gets the other wrong, hiding a real conflict or inventing one. So the
    name is passed through verbatim: a repeated period is cosmetic, a silently overridden name is not.
    """
    repeat = _g(grant_name="Karnataka JNV Test Prep (FY20-23)",
                start_date="2020-04-01", end_date="2023-03-31")
    assert GP.prefixed(repeat) == "FY 2020-21 to FY 2022-23 - Karnataka JNV Test Prep (FY20-23)"

    # a genuine disagreement stays visible instead of being resolved by guesswork
    clash = _g(grant_name="Acme FY 25-26", start_date="2024-04-01", end_date="2027-03-31")
    assert GP.prefixed(clash) == "FY 2024-25 to FY 2026-27 - Acme FY 25-26"
