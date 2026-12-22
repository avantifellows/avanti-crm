"""FIX-PLAN PR-3A: prod fails CLOSED on missing security secrets.

The auth model collapses to fully-open (login bypassed, every visitor is owner-admin,
admin routes anonymous) when WEB_OAUTH_CLIENT_JSON / AVANTI_ADMIN_TOKEN /
AVANTI_SESSION_SECRET are unset. These pin that prod refuses to boot in that state,
while local/test still runs open (staging: test_staging.py), and that admin routes fail closed
in prod when no token is configured.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server


class _Req:
    """Minimal stand-in for a Starlette Request — only .headers is read by _admin_ok."""
    def __init__(self, headers=None):
        self.headers = headers or {}


def _prod(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "production")
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)  # _is_prod ignores this, but be explicit


def test_is_prod_only_for_production_env(monkeypatch):
    for env in ("staging", "local", "test", ""):
        monkeypatch.setenv("AVANTI_ENV", env)
        assert server._is_prod() is False
    for env in ("production", "prod", "PRODUCTION"):
        monkeypatch.setenv("AVANTI_ENV", env)
        assert server._is_prod() is True


def test_require_prod_secrets_raises_when_missing(monkeypatch):
    _prod(monkeypatch)
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", '{"web":{}}')
    monkeypatch.delenv("AVANTI_ADMIN_TOKEN", raising=False)
    monkeypatch.setenv("AVANTI_SESSION_SECRET", "x")
    with pytest.raises(RuntimeError, match="AVANTI_ADMIN_TOKEN"):
        server._require_prod_secrets()


def test_require_prod_secrets_passes_when_all_present(monkeypatch):
    _prod(monkeypatch)
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", '{"web":{}}')
    monkeypatch.setenv("AVANTI_ADMIN_TOKEN", "tok")
    monkeypatch.setenv("AVANTI_SESSION_SECRET", "sek")
    server._require_prod_secrets()  # no raise


def test_require_prod_secrets_noop_in_nonprod(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "local")
    for k in ("WEB_OAUTH_CLIENT_JSON", "AVANTI_ADMIN_TOKEN", "AVANTI_SESSION_SECRET"):
        monkeypatch.delenv(k, raising=False)
    server._require_prod_secrets()  # open by design off-prod → no raise


def test_admin_ok_prod_denies_without_token(monkeypatch):
    _prod(monkeypatch)
    monkeypatch.delenv("AVANTI_ADMIN_TOKEN", raising=False)
    assert server._admin_ok(_Req()) is False  # fail closed


def test_admin_ok_matches_token(monkeypatch):
    _prod(monkeypatch)
    monkeypatch.setenv("AVANTI_ADMIN_TOKEN", "sekret")
    assert server._admin_ok(_Req({"X-Admin-Token": "sekret"})) is True
    assert server._admin_ok(_Req({"X-Admin-Token": "wrong"})) is False
    assert server._admin_ok(_Req()) is False


def test_admin_ok_nonprod_open_without_token(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "local")
    monkeypatch.delenv("AVANTI_ADMIN_TOKEN", raising=False)
    assert server._admin_ok(_Req()) is True  # dev convenience preserved
