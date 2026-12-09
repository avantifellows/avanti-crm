"""Archiving a member out of the Mailchimp audience.

The CRM had no way to remove anyone from an audience, so a contact deleted as "not a
fundraising contact" kept receiving donor mail. `archive_member` closed that. What is
tested here is the part that got it wrong in practice: Mailchimp answers a DELETE for an
ALREADY-archived member with 405, not 404, so a correct no-op was reported to the operator
as "FAILED — Method Not Allowed" and a caller could not tell it from a real failure.
"""
import pytest

import mailchimp_api as M

ALREADY = ('Mailchimp DELETE /lists/x/members/y -> 405: {"title":"Method Not Allowed",'
           '"detail":"This list member cannot be removed. Can not archive a contact that '
           'is bounced, pending or archived"}')


@pytest.fixture(autouse=True)
def no_real_api(monkeypatch):
    monkeypatch.setattr(M, "_load_key", lambda: "key-us1")


def _raise(msg):
    def _f(*a, **k):
        raise RuntimeError(msg)
    return _f


def test_a_live_member_is_archived(monkeypatch):
    monkeypatch.setattr(M, "_req", lambda *a, **k: {})
    assert M.archive_member("someone@x.example.org") is True


def test_an_absent_member_is_not_an_error(monkeypatch):
    monkeypatch.setattr(M, "_req", _raise("Mailchimp DELETE /a -> 404: not found"))
    assert M.archive_member("gone@x.example.org") is False


def test_an_already_archived_member_is_not_an_error(monkeypatch):
    """The 405 case — the one that read as FAILED on every re-run."""
    monkeypatch.setattr(M, "_req", _raise(ALREADY))
    assert M.archive_member("archived@x.example.org") is False


def test_a_real_failure_still_raises(monkeypatch):
    """A 405 that is NOT the already-suppressed message, and anything else, must surface."""
    monkeypatch.setattr(M, "_req", _raise("Mailchimp DELETE /a -> 405: something else"))
    with pytest.raises(RuntimeError):
        M.archive_member("x@x.example.org")
    monkeypatch.setattr(M, "_req", _raise("Mailchimp DELETE /a -> 401: bad key"))
    with pytest.raises(RuntimeError):
        M.archive_member("x@x.example.org")


def test_a_blank_address_never_calls_the_api(monkeypatch):
    monkeypatch.setattr(M, "_req", _raise("should not be called"))
    assert M.archive_member("") is False
