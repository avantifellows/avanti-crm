"""Phase 1 of the proper-auth move: access is the team allowlist, not the domain.

Pins the exact-match identity resolver (kills the old substring bug where a login
could match a different member by being a substring of their address), the
members-only sign-in gate, inactive lockout, and the break-glass admin.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import org_config
import server


def test_identity_match_is_exact_not_substring(crm_full):
    # RV = ravi@avantifellows.org in the fixture
    assert server.member_for_email("ravi@avantifellows.org").get("initials") == "RV"
    # a substring of a member's email must NOT resolve to them (the old bug)
    assert server.member_for_email("iya@avantifellows.org") == {}
    # a superstring must not either
    assert server.member_for_email("xriya@avantifellows.org") == {}
    assert server.member_for_email("ravi@avantifellows.org.evil.com") == {}
    assert server.member_for_email("") == {}


def test_allowlist_is_members_only(crm_full):
    assert server._email_allowed("owner@avantifellows.org")   # active admin
    assert server._email_allowed("ravi@avantifellows.org")     # active editor
    # domain alone is no longer enough — a non-member @avantifellows.org is out
    assert not server._email_allowed("stranger@avantifellows.org")
    assert not server._email_allowed("rando@gmail.com")
    # inactive member (ZZ) is not allowed in
    assert not server._email_allowed("zed@avantifellows.org")


def test_inactive_member_cannot_edit(crm_full):
    # ZZ is role editor but inactive → no access
    assert not server._is_editor("zed@avantifellows.org")
    assert not server._is_admin("zed@avantifellows.org")


def test_break_glass_admin(crm_full):
    with org_config.override(owner_admins=["rescue@example.org"]):
        assert server._email_allowed("rescue@example.org")   # always allowed in
        assert server._is_admin("rescue@example.org")        # always admin
        assert server._is_editor("rescue@example.org")
        # still nothing for a random non-member
        assert not server._email_allowed("nope@example.org")


def test_owner_admins_come_from_org_config_and_empty_means_none(crm_full, monkeypatch):
    """The break-glass list is private org config (owner_admins), not addresses in the code.
    Empty config (a fork, a fresh install) is NO break-glass admin — never everyone."""
    monkeypatch.delenv("AVANTI_BOOTSTRAP_ADMIN", raising=False)
    with org_config.override(owner_admins=[]):
        assert server._bootstrap_admins() == set()
        assert not server._is_bootstrap_admin("owner@example.org")
        assert not server._email_allowed("owner@example.org")
        assert not server._is_admin("owner@example.org")
        assert not server._is_bootstrap_admin("")
    with org_config.override(owner_admins=["Owner@Example.org ", "ops@example.org"]):
        assert server._bootstrap_admins() == {"owner@example.org", "ops@example.org"}
        for email in ("owner@example.org", "ops@example.org"):
            assert server._email_allowed(email) and server._is_admin(email), email
    monkeypatch.setenv("AVANTI_BOOTSTRAP_ADMIN", "extra@example.org")
    with org_config.override(owner_admins=[]):
        assert server._bootstrap_admins() == {"extra@example.org"}


def test_legacy_allowed_emails_still_honored(crm_full, monkeypatch):
    monkeypatch.setattr(server, "ALLOWED_EMAILS", {"guest@partner.org"})
    assert server._email_allowed("guest@partner.org")
