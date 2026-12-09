"""Guards on the AF India audited-receipt backfill.

The collision test is the important one: it caught a real bug in a dry run. One donor
received TWO separate grants of Rs 50,00,000 in FY20, and the first donation_id scheme
keyed on (donor, fy, amount) alone -- so the second row silently vanished and the
backfill came out Rs 50,00,000 light. Nothing errored; the total was just wrong.
"""
import importlib.util
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _mod():
    spec = importlib.util.spec_from_file_location(
        "india_donor_backfill", ROOT / "india_donor_backfill.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_same_donor_year_amount_gets_distinct_ids():
    """Two identical receipts in one year must not collapse into one row."""
    m = _mod()
    a = m.donation_id("Example Foundation", "FY20", 5000000, 1)
    b = m.donation_id("Example Foundation", "FY20", 5000000, 2)
    assert a != b, "identical same-year receipts collapsed - money would be lost"
    assert b.endswith("-2")


def test_donation_id_is_stable():
    """Re-running must produce the same id, or the backfill stops being idempotent."""
    m = _mod()
    assert m.donation_id("Sample Corp", "FY19", 7439080, 1) == \
           m.donation_id("Sample Corp", "FY19", 7439080, 1)


def test_first_occurrence_has_no_suffix():
    """Keeps ids of one-off gifts readable, and stable against a later duplicate."""
    m = _mod()
    assert m.donation_id("Asha Example", "FY20", 500000, 1) == \
           "DON-AUDIND-FY20-ASHAEXAMPLE-500000"


@pytest.mark.parametrize("name,kind,want", [
    ("Ravi Test", "Individual", "ACC-IND-RAVITEST"),
    ("Sample Corp", "Corporate", "ACC-SAMPLECORP"),
])
def test_account_id_convention(name, kind, want):
    """Individuals get ACC-IND-, organisations ACC- -- matches benevity_promote.py."""
    m = _mod()
    assert m.mint_account_id(name, kind, set()) == want


def test_account_id_avoids_collision():
    m = _mod()
    assert m.mint_account_id("Sample Corp", "Corporate", {"ACC-SAMPLECORP"}) == "ACC-SAMPLECORP-2"

