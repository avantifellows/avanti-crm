"""A session-less request must resolve to NOBODY in production, for every spelling of
AVANTI_ENV that _is_prod() accepts.

The original defect (fixed in 1a0c7bd) was that _user() defaulted to a hardcoded
owner-admin address that passes _is_editor unconditionally — so any path reaching
_user() without a session ran as owner-admin.

This pins the narrower gap that survived it: _user() compared AVANTI_ENV to the literal
"production" while _is_prod() accepts "prod" too and applies strip().lower(). With
AVANTI_ENV=prod the two disagreed, and disagreeing in that direction hands a
session-less request the owner account.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import server  # noqa: E402


class _Req:
    """Minimal stand-in for a Starlette Request with no session."""
    def __init__(self, session=None):
        self.session = session if session is not None else {}


@pytest.mark.parametrize("env", ["production", "prod", "Production", "PROD", " production "])
def test_sessionless_request_is_nobody_in_prod(env, monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", env)
    monkeypatch.setenv("AVANTI_DEV_USER", "someone@example.com")   # must be ignored
    assert server._user(_Req()) == "", f"AVANTI_ENV={env!r} leaked a user"


@pytest.mark.parametrize("env", ["production", "prod", "Production"])
def test_prod_nobody_is_not_an_editor(env, monkeypatch):
    """The consequence that made this severe: the old fallback was an owner-admin
    address, so a session-less request passed the write gate."""
    monkeypatch.setenv("AVANTI_ENV", env)
    who = server._user(_Req())
    assert who == ""
    assert server._is_editor(who) is False


def test_a_real_session_still_wins(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "production")
    assert server._user(_Req({"user": "member@example.org"})) == "member@example.org"


@pytest.mark.parametrize("env", ["", "staging", "local", "test"])
def test_non_prod_keeps_the_dev_convenience(env, monkeypatch):
    """Staging deliberately bypasses login, and local dev needs a user — don't break
    either while closing prod. ("" counts only under pytest: test_auth_default.)"""
    monkeypatch.setenv("AVANTI_ENV", env)
    monkeypatch.setenv("AVANTI_DEV_USER", "dev@example.com")
    assert server._user(_Req()) == "dev@example.com"


def test_is_prod_and_user_never_disagree(monkeypatch):
    """The invariant, stated directly: if _is_prod() is True, _user() must fail closed."""
    for env in ("production", "prod", "Production", " prod ", "", "staging", "local"):
        monkeypatch.setenv("AVANTI_ENV", env)
        if server._is_prod():
            assert server._user(_Req()) == "", env
        else:
            assert server._user(_Req()) != "", env
