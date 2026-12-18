"""The Giving sheet's three year columns (giving_export.window): the year before, the viewed
year and the year after, each split into budgeted and carry so the sheet can show their sum
and edit the budgeted half."""
import giving_export


def test_three_years_around_the_viewed_one():
    g = {"fy26_amount": "100", "fy27_amount": "200", "fy27_carry": "50", "fy28_amount": "300"}
    w = giving_export.window(g, 27)
    assert w == {"yr_budgeted": [100.0, 200.0, 300.0], "yr_carry": [0.0, 50.0, 0.0]}


def test_years_past_the_table_come_back_as_zero_not_a_missing_column():
    w = giving_export.window({"fy21_amount": "5", "fy32_amount": "7"}, 21)
    assert w["yr_budgeted"] == [0.0, 5.0, 0.0]                  # fy20 has no column
    assert giving_export.window({"fy32_amount": "7"}, 32)["yr_budgeted"] == [0.0, 7.0, 0.0]


def test_no_carry_before_the_first_carry_year():
    assert giving_export.window({"fy25_carry": "9", "fy26_carry": "4"}, 25)["yr_carry"] == [0.0, 0.0, 4.0]
