"""Which 1:1 messages the Gmail pull keeps below the min-people floor.

Personal 1:1 mail is dropped. Two kinds of 1:1 are kept because they are the
organisation talking, not a person: a reply from an external organisation, and
anything from or to a shared team mailbox such as ceos@ (event thank-yous).
"""
import gmail_pull as gp


def test_ceos_thank_you_to_one_guest_is_kept():
    assert gp._keep_below_floor(
        "Avanti Fellows CEOs <ceos@avantifellows.org>", "sam.lee@stanford.example.com", "")


def test_reply_to_ceos_is_kept():
    assert gp._keep_below_floor("Asha <ashadonor23@gmail.example.com>", "ceos@avantifellows.org", "")


def test_shared_mailbox_match_ignores_case():
    assert gp._shared_mailbox_on_thread("CEOS@AvantiFellows.org")


def test_personal_one_to_one_is_still_dropped():
    assert not gp._keep_below_floor(
        "Staff <contact@avantifellows.org>", "friend@gmail.com", "")


def test_external_org_reply_is_still_kept():
    assert gp._keep_below_floor("anna.lee@acmecapital.example.com", "partnerships@avantifellows.org", "")
