"""Gmail sync health (the 16 Oct – 31 Oct 2026 outage).

Pins:
- every stored token refreshes with the web client's CURRENT secret, so a rotated client secret no
  longer breaks every mailbox minted before the rotation (the root cause), and a token from a
  different OAuth client is left alone;
- loading a token never narrows its stored `scopes` record (gmail_pull used to rewrite it to
  gmail.readonly, hiding Contacts/Calendar grants), and a refresh asks for the whole grant and
  rewrites the record from tokeninfo, so a record narrowed in the past heals;
- email_sync records each mailbox's status, DMs the owner once per breakage (again only after a
  recovery), flags a mailbox whose pulls stopped, and the banner / Team page / connector read it;
- a failed token save at /auth is an error page, not a silent "connected";
- the pipeline no longer pushes its stale local tokens over a fresh reconnect.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

import connector_health
import email_common
import email_sync
import server
import webdb

NEW = {"web": {"client_id": "cid-web.apps.googleusercontent.com", "client_secret": "NEW-SECRET"}}


def _token(path, *, client_id="cid-web.apps.googleusercontent.com", secret="OLD-SECRET",
           scopes=("https://www.googleapis.com/auth/gmail.readonly",
                   "https://www.googleapis.com/auth/contacts")):
    path.write_text(json.dumps({"token": "x", "refresh_token": "rt", "client_id": client_id,
                                "client_secret": secret, "token_uri": "https://oauth2.googleapis.com/token",
                                "scopes": list(scopes), "expiry": "2026-10-17T03:07:13Z"}))
    return str(path)


GRANT = ["https://www.googleapis.com/auth/gmail.readonly", "https://www.googleapis.com/auth/contacts"]


@pytest.fixture
def refreshes(monkeypatch):
    """Stub Google's token and tokeninfo endpoints: records the secret each refresh authenticated
    with, and the scopes it asked for (None = the whole grant)."""
    from google.oauth2.credentials import Credentials
    seen = []
    monkeypatch.setattr(email_common, "granted_scopes", lambda tok: list(GRANT))

    def fake_refresh(self, request):
        seen.append(self.client_secret)
        assert self.scopes is None, "a refresh must not narrow the access token"
        if self.client_secret != "NEW-SECRET" and self.client_id.startswith("cid-web"):
            from google.auth.exceptions import RefreshError
            raise RefreshError("invalid_client: The provided client secret is invalid.")
        self.token = "fresh"
        self.expiry = datetime(2099, 1, 1)
    monkeypatch.setattr(Credentials, "refresh", fake_refresh)
    return seen


def test_refresh_uses_current_client_secret_and_heals_file(tmp_path, monkeypatch, refreshes):
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", json.dumps(NEW))
    p = _token(tmp_path / "token_meera.json")
    creds = email_common.load_user_credentials(p)
    assert creds.token == "fresh" and refreshes == ["NEW-SECRET"]
    saved = json.loads(open(p).read())
    assert saved["client_secret"] == "NEW-SECRET"
    # the scope record survives the write-back (it used to collapse to gmail.readonly)
    assert saved["scopes"] == ["https://www.googleapis.com/auth/gmail.readonly",
                               "https://www.googleapis.com/auth/contacts"]


def test_narrowed_scope_record_heals_from_tokeninfo(tmp_path, monkeypatch, refreshes):
    # The owner's record on 2026-10-31: gmail.readonly only, though the grant still held contacts.
    import google_contacts
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", json.dumps(NEW))
    p = _token(tmp_path / "token_owner.json", scopes=("https://www.googleapis.com/auth/gmail.readonly",))
    assert not google_contacts.has_scope(p)
    email_common.load_user_credentials(p)
    assert json.loads(open(p).read())["scopes"] == GRANT
    assert google_contacts.has_scope(p)


def test_tokeninfo_failure_keeps_the_record(tmp_path, monkeypatch, refreshes, capsys):
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", json.dumps(NEW))

    def boom(tok):
        raise ConnectionError("tokeninfo down")
    monkeypatch.setattr(email_common, "granted_scopes", boom)
    p = _token(tmp_path / "token_meera.json", scopes=("https://www.googleapis.com/auth/gmail.readonly",))
    creds = email_common.load_user_credentials(p)
    assert creds.token == "fresh"
    assert json.loads(open(p).read())["scopes"] == ["https://www.googleapis.com/auth/gmail.readonly"]
    assert "could not read granted scopes" in capsys.readouterr().out


def test_token_from_another_oauth_client_keeps_its_own_secret(tmp_path, monkeypatch, refreshes):
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", json.dumps(NEW))
    p = _token(tmp_path / "token_rohan.json", client_id="other-client", secret="THEIRS")
    email_common.load_user_credentials(p)
    assert refreshes == ["THEIRS"]


def test_without_client_config_the_old_secret_still_fails(tmp_path, monkeypatch, refreshes):
    monkeypatch.delenv("WEB_OAUTH_CLIENT_JSON", raising=False)
    with pytest.raises(Exception, match="invalid_client"):
        email_common.load_user_credentials(_token(tmp_path / "token_x.json"))


def test_gmail_pull_goes_through_the_shared_loader(tmp_path, monkeypatch, refreshes):
    import gmail_pull
    monkeypatch.setenv("WEB_OAUTH_CLIENT_JSON", json.dumps(NEW))
    gmail_pull.service_from_user_token(_token(tmp_path / "token_dev.json"))
    assert refreshes == ["NEW-SECRET"]


@pytest.mark.parametrize("msg,status", [
    ("RefreshError: ('invalid_grant: Bad Request', {})", "needs_reauth"),
    ("RefreshError: invalid_scope", "needs_reauth"),
    ("token invalid and not refreshable", "needs_reauth"),
    ("HttpError 403 insufficientPermissions", "needs_reauth"),
    ("RefreshError: ('invalid_client: The provided client secret is invalid.', {})", "config_error"),
    ("ConnectionError: timed out", "error"),
])
def test_classify(msg, status):
    assert email_sync.classify(RuntimeError(msg)) == status


# ---------- check_all: record, notify once per breakage ----------

@pytest.fixture
def sync(crm_full, monkeypatch):
    """Two mailboxes: the owner's (on the team, with a Discord id) and a shared one nobody owns."""
    webdb.update_fields("team", "initials", "AS", {"discord_id": "111"})
    monkeypatch.setattr(email_common, "discover_user_tokens",
                        lambda prefix: [("tokens/token_owner.json", "owner"),
                                        ("tokens/token_crm_avantifellowsusa.json", "crm_avantifellowsusa")])
    monkeypatch.setattr(email_sync, "_last_pull", lambda slug: "2026-10-31T02:06:09+00:00")
    dms = []
    monkeypatch.setattr(email_sync, "send_dm", lambda did, text: dms.append((did, text)) or True)
    state = {"owner": None, "crm_avantifellowsusa": None}

    def probe(path):
        slug = path.split("token_")[1][:-5]
        if state[slug]:
            raise RuntimeError(state[slug])
        return "owner@avantifellows.org" if slug == "owner" else "crm@avantifellowsusa.org"
    return state, probe, dms


def _by(rows):
    return {r["slug"]: r for r in rows}


NOW = datetime(2026, 10, 31, 2, 30, tzinfo=timezone.utc)


def test_healthy_mailboxes_are_ok(sync):
    state, probe, dms = sync
    rows = _by(email_sync.check_all(probe, NOW))
    assert rows["owner"]["status"] == "ok" and rows["owner"]["last_pull_at"].startswith("2026-10-31")
    assert rows["owner"]["email"] == "owner@avantifellows.org"
    assert dms == []


def test_revoked_grant_dms_the_owner_once_and_again_only_after_recovery(sync):
    state, probe, dms = sync
    state["owner"] = "RefreshError: ('invalid_grant: Bad Request', {})"
    r = _by(email_sync.check_all(probe, NOW))["owner"]
    assert r["status"] == "needs_reauth" and r["broken_since"] == "2026-10-31 02:30"
    assert len(dms) == 1 and dms[0][0] == "111"
    assert "/auth" in dms[0][1] and "owner@avantifellows.org" in dms[0][1]

    email_sync.check_all(probe, NOW)          # still broken next day: no second DM
    assert len(dms) == 1

    state["owner"] = None                    # reconnected → recovers, clears the breakage
    r = _by(email_sync.check_all(probe, NOW))["owner"]
    assert r["status"] == "ok" and r["broken_since"] == "" and r["notified_at"] == ""

    state["owner"] = "RefreshError: invalid_grant"   # breaks again → told again
    email_sync.check_all(probe, NOW)
    assert len(dms) == 2


def test_client_config_error_is_not_put_on_the_owner(sync):
    """invalid_client is the CRM's own OAuth client: reconnecting cannot fix it, so no DM and no
    banner — it goes to admins (Team page, connector digest)."""
    state, probe, dms = sync
    state["owner"] = "RefreshError: invalid_client: The provided client secret is invalid."
    r = _by(email_sync.check_all(probe, NOW))["owner"]
    assert r["status"] == "config_error" and dms == []
    assert email_sync.banner_for(["owner@avantifellows.org"]) is None


def test_mailbox_whose_pulls_stopped_is_stale(sync, monkeypatch):
    state, probe, dms = sync
    monkeypatch.setattr(email_sync, "_last_pull", lambda slug: "2026-10-17T02:04:36+00:00")
    r = _by(email_sync.check_all(probe, NOW))["owner"]
    assert r["status"] == "stale" and "14 days" in r["error"] and dms == []


def test_failed_dm_is_logged_and_retried_next_run(sync, monkeypatch):
    state, probe, dms = sync
    state["owner"] = "RefreshError: invalid_grant"

    def boom(did, text):
        raise RuntimeError("403 Cannot send messages to this user")
    monkeypatch.setattr(email_sync, "send_dm", boom)
    r = _by(email_sync.check_all(probe, NOW))["owner"]
    assert r["dm"].startswith("failed") and not r.get("notified_at")
    monkeypatch.setattr(email_sync, "send_dm", lambda did, text: dms.append(did) or True)
    email_sync.check_all(probe, NOW)
    assert dms == ["111"]


def test_send_dm_never_posts_from_tests():
    assert email_sync.send_dm("111", "hi") is False


def test_banner_mark_ok_and_bootstrap(sync):
    state, probe, dms = sync
    state["owner"] = "RefreshError: invalid_grant"
    email_sync.check_all(probe, NOW)
    b = server.webBootstrap("owner@avantifellows.org")["email_sync"]
    assert b["slug"] == "owner" and b["auth_url"].endswith("/auth")
    email_sync.mark_ok("owner@avantifellows.org")          # what /auth/callback does
    assert server.webBootstrap("owner@avantifellows.org")["email_sync"] is None


def test_team_page_and_admin_view_carry_sync_status(sync):
    state, probe, dms = sync
    state["crm_avantifellowsusa"] = "RefreshError: invalid_grant"
    email_sync.check_all(probe, NOW)
    team = server.getTeam("owner@avantifellows.org")
    me = next(m for m in team if m["initials"] == "AS")
    assert me["identities"][0]["sync"]["status"] == "ok"
    rows = email_sync.emailSyncStatus("owner@avantifellows.org")["rows"]
    assert rows[0]["slug"] == "crm_avantifellowsusa" and rows[0]["status"] == "needs_reauth"   # broken first
    with pytest.raises(PermissionError):
        email_sync.emailSyncStatus("ravi@avantifellows.org")


def test_connector_health_reports_mailboxes_not_syncing(monkeypatch):
    monkeypatch.setattr(email_sync, "check_all", lambda: [
        {"slug": "owner", "status": "ok", "error": ""},
        {"slug": "meera", "status": "config_error", "error": "invalid_client"}])
    r = connector_health.probe_gmail_tokens()
    assert r["ok"] is False and "1 of 2" in r["detail"] and "meera [config_error]" in r["detail"]


# ---------- /auth: loud token save ----------

class _Creds:
    refresh_token = "rt"
    granted_scopes = ["openid", "https://www.googleapis.com/auth/gmail.readonly"]

    def to_json(self):
        return json.dumps({"refresh_token": "rt", "client_id": "c", "client_secret": "s",
                           "scopes": ["openid", "gmail.readonly", "contacts"]})


def test_save_token_stores_granted_scopes_and_marks_ok(crm_full, monkeypatch):
    uploaded = {}

    class Blob:
        def __init__(self, name): self.name = name
        def upload_from_string(self, data, content_type=None): uploaded[self.name] = json.loads(data)

    class Client:
        def bucket(self, b): return type("B", (), {"blob": lambda _s, n: Blob(n)})()
    import google.cloud.storage as storage
    monkeypatch.setattr(storage, "Client", Client)
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "b")
    assert email_sync.save_token("asha@avantifellows.org", _Creds()) == "asha"
    assert uploaded["tokens/token_asha.json"]["scopes"] == _Creds.granted_scopes
    with webdb._conn() as c:
        assert c.execute("SELECT status FROM email_sync_status WHERE slug='asha'").fetchone()[0] == "ok"


def test_save_token_refuses_a_grant_without_refresh_token():
    c = _Creds()
    c.refresh_token = None
    with pytest.raises(RuntimeError, match="no refresh token"):
        email_sync.save_token("x@avantifellows.org", c)


def test_auth_callback_shows_an_error_when_the_token_cannot_be_saved(crm_full, monkeypatch):
    from starlette.requests import Request

    class Flow:
        code_verifier = None
        credentials = _Creds()
        def fetch_token(self, **kw): pass
    monkeypatch.setattr(server, "_flow", lambda *a, **k: Flow())
    monkeypatch.setattr(server, "_verify_email", lambda creds: "owner@avantifellows.org")
    monkeypatch.setattr(server, "_attach_identity", lambda me, e: (True, ""))

    def fail(email, creds):
        raise RuntimeError("GCS 403")
    monkeypatch.setattr(email_sync, "save_token", fail)
    req = Request({"type": "http", "method": "GET", "path": "/auth/callback", "query_string": b"code=x&state=S1",   # the state /auth/start stored
                   "headers": [], "session": {"user": "owner@avantifellows.org", "st_auth": "S1"}})
    resp = server.auth_callback(req)
    assert resp.status_code == 500 and b"GCS 403" in resp.body


def test_pipeline_push_skips_tokens(tmp_path, monkeypatch):
    import gcs_sync
    monkeypatch.chdir(tmp_path)
    (tmp_path / "tokens").mkdir()
    (tmp_path / "tokens" / "token_a.json").write_text("{}")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "x.parquet").write_text("x")
    pushed = []

    class Bucket:
        def blob(self, name):
            return type("Bl", (), {"upload_from_filename": lambda _s, f: pushed.append(name)})()

        def list_blobs(self, prefix):   # empty bucket: everything is new
            return []

        def get_blob(self, name):
            return None
    monkeypatch.setattr(gcs_sync, "BUCKET", "b")
    monkeypatch.setattr(gcs_sync, "_client", lambda: type("C", (), {"bucket": lambda _s, b: Bucket()})())
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    gcs_sync.push()
    assert "data/x.parquet" in pushed and not any(p.startswith("tokens/") for p in pushed)
