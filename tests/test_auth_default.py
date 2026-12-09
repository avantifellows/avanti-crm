"""Item 2: a session-less request resolves to NOBODY in production, not owner-admin — and a blank
actor can't write."""
import types
import server


def _req(session=None):
    r = types.SimpleNamespace()
    r.session = session if session is not None else {}
    return r


def test_blank_user_in_production(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "production")
    monkeypatch.delenv("AVANTI_DEV_USER", raising=False)
    assert server._user(_req()) == ""                      # was the hardcoded owner
    # a real session still resolves to that user
    assert server._user(_req({"user": "someone@example.org"})) == "someone@example.org"


def test_dev_user_only_outside_production(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "local")
    monkeypatch.setenv("AVANTI_DEV_USER", "dev@example.org")
    assert server._user(_req()) == "dev@example.org"


def test_open_mode_has_no_built_in_user(monkeypatch):
    """No AVANTI_DEV_USER and no configured owner (a fork) → nobody, not a hardcoded address."""
    import org_config
    monkeypatch.setenv("AVANTI_ENV", "local")
    monkeypatch.delenv("AVANTI_DEV_USER", raising=False)
    with org_config.override(owner_admins=[]):
        assert server._user(_req()) == ""
    with org_config.override(owner_admins=["owner@example.org"]):
        assert server._user(_req()) == "owner@example.org"     # the configured owner, staging/local


def test_unset_env_is_not_open_mode(monkeypatch):
    """AVANTI_ENV unset outside a test run (a fork started bare) is NOT a dev box."""
    import web_security
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    monkeypatch.setenv("AVANTI_DEV_USER", "dev@example.org")
    monkeypatch.setattr(web_security, "_under_test", lambda: False)
    assert server._open_mode() is False
    assert server._user(_req()) == ""


def test_blank_actor_is_not_an_editor(monkeypatch):
    # even if a blank actor slipped past, it must not be treated as owner-admin / editor
    assert server._is_editor("") is False
    assert server._is_bootstrap_admin("") is False
    assert server._rpc_allowed("saveRecord", "") is False   # a write RPC is refused for blank
