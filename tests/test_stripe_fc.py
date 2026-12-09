"""Stripe Financial Connections link (Phase 1): the storage + RPC-gating half that
needs no network. Session creation itself hits the Stripe API and isn't exercised here.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import stripe_fc  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def test_config_get_set_roundtrip(db):
    assert webdb.config_get("k", "def") == "def"
    webdb.config_set("k", "v1", "u@x")
    assert webdb.config_get("k") == "v1"
    webdb.config_set("k", "v2", "u@x")  # upsert, not duplicate
    assert webdb.config_get("k") == "v2"
    assert len([r for r in webdb.rows("app_config") if r["key"] == "k"]) == 1


def test_save_and_read_linked_accounts(db):
    assert stripe_fc.linked_accounts() == []
    out = stripe_fc.save_accounts("u@x", [
        {"id": "fca_1", "institution_name": "Chase", "last4": "6789", "category": "cash"},
        {"id": "fca_2", "institution_name": "Chase", "last4": "0000", "category": "cash"},
    ])
    assert out["linked"] == 2
    got = stripe_fc.linked_accounts()
    assert [a["id"] for a in got] == ["fca_1", "fca_2"]
    assert got[0]["last4"] == "6789"


def test_save_accepts_bare_ids(db):
    stripe_fc.save_accounts("u@x", ["fca_bare"])
    assert stripe_fc.linked_accounts()[0]["id"] == "fca_bare"


def test_save_rejects_empty(db):
    with pytest.raises(ValueError):
        stripe_fc.save_accounts("u@x", [])


def test_publishable_key_env_override(monkeypatch):
    monkeypatch.setenv("STRIPE_PUBLISHABLE_KEY", "pk_test_override")
    assert stripe_fc.publishable_key() == "pk_test_override"
    monkeypatch.delenv("STRIPE_PUBLISHABLE_KEY")
    assert stripe_fc.publishable_key().startswith("pk_live_")


def test_rpcs_are_admin_gated(db, monkeypatch):
    import server
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    with pytest.raises(PermissionError):
        server.stripeFcStart("viewer@x")
    with pytest.raises(PermissionError):
        server.stripeFcSave("viewer@x", [{"id": "fca_1"}])


def test_rpcs_registered():
    import server
    for m in ("stripeFcStart", "stripeFcSave", "stripeFcStatus", "importStripeFC"):
        assert m in server.RPC
        assert m not in server._READ_OK   # all admin-only, none viewer-readable


def test_account_status_flags_reconsent(db, monkeypatch):
    stripe_fc.save_accounts("u@x", [{"id": "fca_1", "institution_name": "Chase", "last4": "6789"}])
    webdb.config_set(stripe_fc.LAST_PULL_KEY, "2026-07-11T00:00:00Z", "system")
    monkeypatch.setattr(stripe_fc, "_get",
                        lambda p: {"status": "inactive", "institution_name": "Chase", "last4": "6789"})
    s = stripe_fc.account_status()
    assert s["needs_reconsent"] is True
    assert s["accounts"][0]["status"] == "inactive"
    assert s["last_pull"] == "2026-07-11T00:00:00Z"


def test_account_status_active_ok(db, monkeypatch):
    stripe_fc.save_accounts("u@x", [{"id": "fca_1"}])
    monkeypatch.setattr(stripe_fc, "_get", lambda p: {"status": "active", "last4": "1"})
    s = stripe_fc.account_status()
    assert s["needs_reconsent"] is False and s["accounts"][0]["status"] == "active"


def test_account_status_api_error_flags_attention(db, monkeypatch):
    stripe_fc.save_accounts("u@x", [{"id": "fca_1"}])
    def boom(p): raise RuntimeError("Stripe API 500")
    monkeypatch.setattr(stripe_fc, "_get", boom)
    s = stripe_fc.account_status()
    assert s["needs_reconsent"] is True and s["accounts"][0]["status"] == "error"


def test_account_status_persists_reconsent_flag(db, monkeypatch):
    stripe_fc.save_accounts("u@x", [{"id": "fca_1"}])
    # lapsed → flag on
    monkeypatch.setattr(stripe_fc, "_get", lambda p: {"status": "disconnected"})
    stripe_fc.account_status()
    assert stripe_fc.needs_reconsent() is True
    # recovered → flag cleared
    monkeypatch.setattr(stripe_fc, "_get", lambda p: {"status": "active"})
    stripe_fc.account_status()
    assert stripe_fc.needs_reconsent() is False


def test_webbootstrap_surfaces_reconsent_for_admin(db, monkeypatch):
    import server
    webdb.config_set(stripe_fc.RECONSENT_KEY, "1", "system")
    monkeypatch.setattr(server, "_is_admin", lambda u: True)
    assert server.webBootstrap("admin@x")["fc_needs_reconsent"] is True
    # non-admin never sees it
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    assert server.webBootstrap("viewer@x")["fc_needs_reconsent"] is False
