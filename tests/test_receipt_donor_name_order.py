"""A receipt must not address a donor by a reversed name.

Benevity's Disbursement Report puts the surname in `Donor First Name` — it sends "Test Ravi" for
the donor the CRM knows as "Ravi Test". The import deliberately stores what the source said, so a
receipt generated from one of those rows opened "Dear Test Ravi,": `_receipt_donor_name` prefers
the transaction's own name over the contact, which is right for cheques and wires.

The rule here is exact rather than fuzzy — the same words in a different order — so it can only ever
reorder a name, never substitute a different one. On prod 18 rows qualify (all one donor's) and the 16
whose names differ by more than word order are untouched.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402
import receipts  # noqa: E402

_c = lambda n: {"full_name": n}  # noqa: E731


def test_a_reversed_name_takes_the_contacts_order():
    """The reported case."""
    assert receipts.canonical_word_order("Test Ravi", _c("Ravi Test")) == "Ravi Test"


def test_a_three_word_name_reorders_too():
    assert receipts.canonical_word_order(
        "Example Asha Sample", _c("Asha Sample Example")) == "Asha Sample Example"


def test_a_genuinely_different_name_is_never_substituted():
    """The whole safety property. A nickname, a maiden name, or two people behind one email address
    must not be rewritten into each other."""
    for donation, contact in [
        ("Bob Smith", "Robert Smith"),
        ("Noor Nair", "Noor Test"),
        ("Ravi Test", "Rina Sample"),
        ("Meera", "Ravi Example"),
        ("Asha Sample Example", "Asha Example"),
    ]:
        assert receipts.canonical_word_order(donation, _c(contact)) == donation


def test_case_and_spacing_are_not_corrected_from_the_contact():
    """The contact is not reliably the tidier of the two: prod has "Dev  Sample" with a double space
    against the donation's clean "Dev Sample". Only word ORDER is in scope."""
    assert receipts.canonical_word_order("Dev Sample", _c("Dev  Sample")) == "Dev Sample"
    assert receipts.canonical_word_order("Eshan D'Example", _c("Eshan Sample")) == "Eshan D'Example"
    assert receipts.canonical_word_order("Zed kumar Example", _c("Asha R Sample")) == "Zed kumar Example"


def test_a_missing_or_matching_contact_changes_nothing():
    assert receipts.canonical_word_order("Ravi Test", None) == "Ravi Test"
    assert receipts.canonical_word_order("Ravi Test", {}) == "Ravi Test"
    assert receipts.canonical_word_order("Ravi Test", _c("")) == "Ravi Test"
    assert receipts.canonical_word_order("Ravi Test", _c("Ravi Test")) == "Ravi Test"


def test_an_empty_donation_name_is_left_for_the_later_fallbacks():
    """_receipt_donor_name falls through to the contact then the account when the row has no name; this
    helper must not pre-empt that chain."""
    assert receipts.canonical_word_order("", _c("Ravi Test")) == ""


def test_the_receipt_uses_the_corrected_order(monkeypatch):
    """End to end through the real receipt path, including that an explicit receipt_donor override
    (the name on a cheque) still wins."""
    monkeypatch.setattr(server, "_receipt_contact",
                        lambda row: {"full_name": "Ravi Test",
                                     "primary_email": "ravik@google.example.com"})
    row = {"donor_name": "Test Ravi", "donor_email": "ravik@google.example.com",
           "platform": "Benevity-USA", "account_name": "Ravi Test"}
    assert server._receipt_donor_name(row) == "Ravi Test"

    override = dict(row, receipt_donor="Test Family Trust")
    assert server._receipt_donor_name(override) == "Test Family Trust"
