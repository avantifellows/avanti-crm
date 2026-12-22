"""The staging copy (staging.py), which people open over the internet with real donor data on it.

Pins: an anonymous request gets the sign-in page or a 401 and nothing else; a missing setting means
no service, never no login; the no-login way in is loopback + no proxy header + localhost Host + its
switch, all four; someone switched off on the LIVE team is refused; the cookie is staging's own; the
process can read from outside but not change anything there; every page says it is staging.
"""
import os
import sqlite3
import subprocess
import sys
import textwrap
import types
from pathlib import Path

import httpx
import pytest
import requests
from fastapi.testclient import TestClient

import org_config
import server
import staging
import web_security

ROOT = Path(__file__).resolve().parent.parent
MEMBER, LEFT, NEVER = "member@example.org", "left@example.org", "stranger@example.com"
OWNER = "owner@example.org"
VIA_TUNNEL = {"cf-connecting-ip": "203.0.113.9", "cf-ray": "abc", "x-forwarded-for": "203.0.113.9"}


@pytest.fixture
def live_team(tmp_path, monkeypatch):
    """The live CRM's team table: MEMBER active, LEFT switched off since staging was refreshed."""
    p = tmp_path / "live.sqlite"
    with sqlite3.connect(p) as c:
        c.execute("CREATE TABLE team (email TEXT, other_emails TEXT, active TEXT)")
        c.executemany("INSERT INTO team VALUES (?,?,?)",
                      [(MEMBER, "second@example.org, Third@example.org", "1"), (LEFT, "", ""), (OWNER, "", "1")])
    monkeypatch.setenv("AVANTI_TEAM_DB_PATH", str(p))
    return p


@pytest.fixture
def stg(live_team, monkeypatch):
    """Staging as vm/run_staging.sh starts it: OAuth configured, the loopback switch on."""
    monkeypatch.setenv("AVANTI_ENV", "staging")
    monkeypatch.setenv("AVANTI_LOOPBACK_BYPASS", "1")
    monkeypatch.setenv("AVANTI_LIVE_URL", "https://live.example.org")
    monkeypatch.delenv("AVANTI_DEV_USER", raising=False)
    monkeypatch.setattr(server, "_CLIENT_CONFIG", {"web": {"client_id": "test-client"}})
    monkeypatch.setattr(web_security, "_SEEN", {})
    team = [{"email": MEMBER, "active": "1"}, {"email": LEFT, "active": "1"}]   # staging's older copy
    real = server._rows
    monkeypatch.setattr(server, "_rows", lambda t, *a, **k: team if t == "team" else real(t, *a, **k))
    with org_config.override(owner_admins=[OWNER]):
        yield TestClient(server.app, base_url="https://staging.example.org")


def _rpc(c, **kw):
    return c.post("/api/rpc", json={"method": "noSuchMethod", "args": []}, **kw)


# --- anonymous ---------------------------------------------------------------------------------
@pytest.mark.parametrize("headers", [VIA_TUNNEL, {}, {"cf-ray": "abc"}])
def test_anonymous_gets_the_sign_in_page_and_nothing_else(stg, headers):
    r = stg.get("/", headers=headers, follow_redirects=False)
    assert (r.status_code, r.headers["location"]) == (307, "/login")
    assert _rpc(stg, headers=headers).status_code == 401
    assert stg.get("/login", headers=headers).status_code == 200
    assert stg.get("/healthz", headers=headers).status_code in (200, 503)      # 503 = empty test DB


@pytest.mark.parametrize("path", ["/give", "/give/india", "/donor/a-token", "/legal", "/privacy", "/terms", "/auth",
                                  "/auth/callback", "/link", "/admin/refresh", "/admin/warm-comms",
                                  "/docs", "/openapi.json", "/comms-img/abcdefghijkl", "/give/webhook/extra", "/loginx"])
def test_pages_that_are_public_on_the_live_crm_need_sign_in(stg, path):
    r = stg.get(path, headers=VIA_TUNNEL, follow_redirects=False)
    assert (r.status_code, r.headers.get("location")) == (307, "/login"), path


@pytest.mark.parametrize("path", ["/api/budget/grants", "/api/agent/methods", "/api/agent/rpc"])
def test_machine_routes_are_closed(stg, path):
    assert stg.get(path, headers=VIA_TUNNEL).status_code == 401


def test_every_route_but_the_listed_ones_refuses(stg):
    """Walks the real route table, so a page added later cannot be left open."""
    seen = 0
    for r in server.app.routes:
        path = getattr(r, "path", "").replace("{", "").replace("}", "")
        methods = getattr(r, "methods", None) or set()
        if not path or path in staging.PUBLIC:
            continue
        m = "GET" if "GET" in methods else next(iter(sorted(methods)), "GET")
        got = stg.request(m, path, headers=VIA_TUNNEL, follow_redirects=False)
        assert got.status_code == 401 or got.headers.get("location") == "/login", (m, path, got.status_code)
        seen += 1
    assert seen > 20


# --- a missing setting closes it ---------------------------------------------------------------
@pytest.mark.parametrize("gone", ["WEB_OAUTH_CLIENT_JSON", "AVANTI_SESSION_SECRET", "AVANTI_TEAM_DB_PATH"])
def test_refuses_to_boot_without(monkeypatch, gone):
    monkeypatch.setenv("AVANTI_ENV", "staging")
    for k in ("WEB_OAUTH_CLIENT_JSON", "AVANTI_SESSION_SECRET", "AVANTI_TEAM_DB_PATH"):
        monkeypatch.setenv(k, "x")
    server._require_prod_secrets()
    monkeypatch.delenv(gone)
    with pytest.raises(RuntimeError, match=gone):
        server._require_prod_secrets()


def test_no_oauth_client_is_a_503_never_the_bypass(stg, monkeypatch):
    monkeypatch.setattr(server, "_CLIENT_CONFIG", None)
    local = TestClient(server.app, base_url="http://localhost:8081")
    for c, h in ((stg, VIA_TUNNEL), (stg, {}), (local, {})):
        assert _rpc(c, headers=h).status_code == 503
        assert c.get("/", headers=h, follow_redirects=False).status_code == 503
    assert server._open_mode() is False                      # under pytest too


# --- the maintainer's SSH tunnel ---------------------------------------------------------------
def test_loopback_works_without_sign_in_as_the_owner(stg):
    c = TestClient(server.app, base_url="http://localhost:8081")
    assert _rpc(c).status_code == 400                        # past the gate: "unknown method"
    assert c.get("/", follow_redirects=False).status_code == 200
    req = types.SimpleNamespace(headers={"host": "localhost:8081"}, session={},
                                client=types.SimpleNamespace(host="127.0.0.1"))
    assert server._user(req) == OWNER


@pytest.mark.parametrize("header", web_security.PROXY_HEADERS)
def test_no_bypass_with_any_proxy_header(stg, header):
    c = TestClient(server.app, base_url="http://localhost:8081")
    assert _rpc(c, headers={header: "203.0.113.9"}).status_code == 401


def _req(peer="127.0.0.1", host="localhost:18081", **headers):
    return types.SimpleNamespace(client=types.SimpleNamespace(host=peer) if peer else None,
                                 headers={"host": host, **headers}, session={})


def test_the_bypass_needs_all_four(stg, monkeypatch):
    for host in ("localhost:18081", "127.0.0.1:8081", "[::1]:8081", "localhost"):
        assert staging.loopback_bypass(_req(host=host)), host
    for host in ("staging-crm.avantifellows.org", "localhost.example.com", "", "evil@example.com", "[::1"):
        assert not staging.loopback_bypass(_req(host=host)), host
        assert server._user(_req(host=host)) == "", host
    assert not staging.loopback_bypass(_req(peer="10.0.0.7"))
    assert not staging.loopback_bypass(_req(peer=None))
    for off in ("", "0", "true"):
        monkeypatch.setenv("AVANTI_LOOPBACK_BYPASS", off)
        assert not staging.loopback_bypass(_req()), off
    monkeypatch.setenv("AVANTI_LOOPBACK_BYPASS", "1")
    for env in ("production", "", "local"):
        monkeypatch.setenv("AVANTI_ENV", env)
        assert not staging.loopback_bypass(_req()), env


def test_switched_off_loopback_needs_sign_in(stg, monkeypatch):
    monkeypatch.delenv("AVANTI_LOOPBACK_BYPASS")
    c = TestClient(server.app, base_url="http://localhost:8081")
    assert _rpc(c).status_code == 401
    assert server._admin_ok(_req()) is False                 # no admin token on staging = refused


# --- the allowlist -----------------------------------------------------------------------------
def test_only_people_active_on_the_live_team(stg):
    assert server._email_allowed(MEMBER) and server._email_allowed(MEMBER.upper())
    assert server._email_allowed(OWNER)
    assert not server._email_allowed(LEFT)                   # still active in staging's older copy
    assert not server._email_allowed(NEVER)
    assert staging.active_on_prod("third@example.org", server._emails_of)     # a second address


def test_unreadable_live_team_lets_nobody_new_in(stg, live_team, monkeypatch):
    live_team.write_bytes(b"not a database")
    assert not server._email_allowed(MEMBER)
    monkeypatch.setenv("AVANTI_TEAM_DB_PATH", str(live_team) + ".gone")
    assert not server._email_allowed(MEMBER)
    assert not Path(str(live_team) + ".gone").exists()       # read-only: never created
    monkeypatch.delenv("AVANTI_TEAM_DB_PATH")
    assert not server._email_allowed(MEMBER)


def test_off_staging_the_live_table_is_not_consulted(stg, monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "production")
    monkeypatch.delenv("AVANTI_TEAM_DB_PATH")
    assert server._email_allowed(MEMBER)


class _Flow:
    code_verifier, credentials = "v", object()

    def authorization_url(self, **kw):
        return "https://accounts.example.org/o/auth", "STATE-1"

    def fetch_token(self, **kw):
        pass


@pytest.mark.parametrize("who, ok", [(MEMBER, True), (LEFT, False), (NEVER, False)])
def test_google_sign_in_end_to_end(stg, monkeypatch, who, ok):
    monkeypatch.setattr(server, "_flow", lambda *a, **k: _Flow())
    monkeypatch.setattr(server, "_verify_email", lambda creds: who)
    assert stg.get("/oauth/start", headers=VIA_TUNNEL, follow_redirects=False).status_code in (302, 307)
    stg.get("/oauth/callback?state=STATE-1&code=abc", headers=VIA_TUNNEL, follow_redirects=False)
    assert _rpc(stg, headers=VIA_TUNNEL).status_code == (400 if ok else 401)
    if ok:                                                   # connecting a mailbox would write the live bucket
        for path in ("/auth", "/auth/callback", "/link"):
            r = stg.get(path, headers=VIA_TUNNEL, follow_redirects=False)
            assert r.status_code == 403 and "live CRM" in r.text, path


# --- cookie ------------------------------------------------------------------------------------
def test_the_cookie_has_its_own_name_and_key(monkeypatch):
    monkeypatch.setenv("AVANTI_SESSION_SECRET", "shared")
    monkeypatch.setenv("AVANTI_ENV", "production")
    assert (staging.cookie_name(), staging.session_secret()) == ("session", "shared")
    monkeypatch.setenv("AVANTI_ENV", "staging")
    assert staging.cookie_name() != "session" and staging.session_secret() not in ("", "shared")
    monkeypatch.delenv("AVANTI_SESSION_SECRET")
    assert staging.session_secret() == ""


# --- what it can touch -------------------------------------------------------------------------
BASIC = {"Authorization": requests.auth._basic_auth_str("sk_live_abc", "")}
TEST_KEY = {"Authorization": requests.auth._basic_auth_str("sk_test_abc", "")}


@pytest.mark.parametrize("method, url, headers", [
    ("POST", "https://www.googleapis.com/upload/drive/v3/files?uploadType=multipart", None),
    ("PATCH", "https://www.googleapis.com/drive/v3/files/abc", None),
    ("DELETE", "https://www.googleapis.com/drive/v3/files/abc", None),
    ("POST", "https://www.googleapis.com/calendar/v3/calendars/primary/events?sendUpdates=all", None),
    ("POST", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send", None),
    ("POST", "https://people.googleapis.com/v1/people:createContact", None),
    ("POST", "https://tasks.googleapis.com/tasks/v1/lists/x/tasks", None),
    ("POST", "https://storage.googleapis.com/upload/storage/v1/b/bucket/o", None),
    ("POST", "https://oauth2.googleapis.com/revoke", None),
    ("POST", "https://us1.api.mailchimp.com/3.0/lists/x", None),
    ("POST", "https://discord.com/api/v10/channels/1/messages", None),
    ("GET", "https://discord.com/api/v10/channels/1/messages", None),
    ("GET", "https://api.stripe.com/v1/charges", BASIC),
    ("POST", "https://api.stripe.com/v1/checkout/sessions", BASIC),
    ("POST", "https://api.stripe.com/v1/checkout/sessions", None),
    ("GET", "https://api.razorpay.com/v1/payments",
     {"Authorization": requests.auth._basic_auth_str("rzp_live_abc", "x")}),
    ("POST", "https://oauth.platform.intuit.com/oauth2/v1/tokens/bearer", None),
    ("POST", "https://oauth2.googleapis.com.example.com/token", None),
    ("POST", "https://drive.googleapis.com/files", {"X-HTTP-Method-Override": "PATCH"}),
])
def test_refused(method, url, headers):
    with pytest.raises(staging.Blocked, match="This is staging"):
        staging.check(method, url, headers)


@pytest.mark.parametrize("method, url, headers", [
    ("GET", "https://www.googleapis.com/drive/v3/files/abc", None),
    ("GET", "https://storage.googleapis.com/bucket/key", None),
    ("POST", "https://oauth2.googleapis.com/token", None),
    ("POST", "https://asia-south1-aiplatform.googleapis.com/v1/x:generateContent", None),
    ("POST", "https://aiplatform.googleapis.com/v1/x:generateContent", None),
    ("POST", "https://bigquery.googleapis.com/bigquery/v2/projects/p/queries", None),
    ("POST", "https://www.googleapis.com/drive/v3/files", {b"X-HTTP-Method-Override": b"GET"}),
    ("POST", "https://api.stripe.com/v1/checkout/sessions", TEST_KEY),
    ("GET", "https://api.razorpay.com/v1/payments",
     {"Authorization": requests.auth._basic_auth_str("rzp_test_abc", "x")}),
])
def test_allowed(method, url, headers):
    staging.check(method, url, headers)


@pytest.fixture
def guarded(monkeypatch):
    """The guard, in force for one test. TestClient is httpx, so it must come off again."""
    import urllib.request

    import aiohttp
    import httplib2
    spots = [(requests.Session, "send"), (httpx.Client, "send"), (httpx.AsyncClient, "send"),
             (httplib2.Http, "request"), (aiohttp.ClientSession, "_request"), (urllib.request.OpenerDirector, "open")]
    before = [(c, n, getattr(c, n)) for c, n in spots]
    monkeypatch.setenv("AVANTI_ENV", "staging")
    monkeypatch.setattr(staging, "_guarded", False)
    assert staging.guard_outbound() is True
    try:
        yield
    finally:
        for c, n, f in before:
            setattr(c, n, f)


def test_every_http_library_goes_through_the_guard(guarded):
    import asyncio
    import urllib.request

    import aiohttp
    import httplib2
    url = "https://www.googleapis.com/drive/v3/files"

    async def by_httpx():
        async with httpx.AsyncClient() as c:
            await c.post(url)

    async def by_aiohttp():
        async with aiohttp.ClientSession() as s:
            await s.post(url)
    for name, call in {
        "requests": lambda: requests.post(url, json={}),
        "httpx": lambda: httpx.post(url),
        "httpx async": lambda: asyncio.run(by_httpx()),
        "aiohttp": lambda: asyncio.run(by_aiohttp()),
        "httplib2": lambda: httplib2.Http().request(url, "POST", body="{}"),
        "httplib2 kw": lambda: httplib2.Http().request(uri=url, method="DELETE"),
        "urllib": lambda: urllib.request.urlopen(url, data=b"{}"),
        "urllib put": lambda: urllib.request.urlopen(urllib.request.Request(url, method="PUT")),
    }.items():
        with pytest.raises(staging.Blocked):
            call()
            pytest.fail(name)


def test_googleapiclient_write_is_stopped(guarded):
    """How the CRM really talks to Drive and Calendar."""
    import httplib2
    from googleapiclient.http import HttpRequest
    req = HttpRequest(httplib2.Http(), lambda resp, content: content,
                      "https://www.googleapis.com/calendar/v3/calendars/primary/events", method="POST", body="{}")
    with pytest.raises(staging.Blocked):
        req.execute()


def test_the_guard_is_off_everywhere_else(monkeypatch):
    before = requests.Session.send
    for env in ("production", "local", "test", ""):
        monkeypatch.setenv("AVANTI_ENV", env)
        assert staging.guard_outbound() is False
    assert requests.Session.send is before


def test_a_google_token_cannot_be_revoked_from_staging(stg, monkeypatch):
    monkeypatch.setattr(server, "_is_admin", lambda u: True)
    with pytest.raises(staging.Blocked, match="revoke"):
        server.revokeGmail(OWNER, MEMBER)


# --- what it looks like ------------------------------------------------------------------------
def test_every_page_says_staging_and_noindex(stg, monkeypatch, tmp_path):
    db = tmp_path / "crm.staging.sqlite"
    (tmp_path / "crm.staging.sqlite.refreshed").touch()
    os.utime(str(db) + ".refreshed", (1798000000, 1798000000))
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(db))
    r = stg.get("/login", headers=VIA_TUNNEL)
    assert 'id="staging-strip"' in r.text and "STAGING, not the live CRM" in r.text
    assert "data copied 23 Dec 2026" in r.text and "https://live.example.org" in r.text
    assert "noindex" in r.headers["x-robots-tag"]
    assert "noindex" in _rpc(stg, headers=VIA_TUNNEL).headers["x-robots-tag"]
    assert "staging-strip" not in _rpc(stg, headers=VIA_TUNNEL).text
    app = TestClient(server.app, base_url="http://localhost:8081")
    first = app.get("/")
    assert first.text.count('id="staging-strip"') == 1 and "</html>" in first.text
    assert first.text.index("<body") < first.text.index("staging-strip")
    assert "etag" not in first.headers
    assert app.get("/", headers={"if-none-match": "*"}).status_code == 200


def test_no_strip_and_no_noindex_off_staging(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "local")
    r = TestClient(server.app).get("/login")
    assert "staging-strip" not in r.text and "x-robots-tag" not in r.headers


# --- the process as it really starts -----------------------------------------------------------
BOOT = textwrap.dedent('''
    import httpx, requests, server, staging
    from fastapi.testclient import TestClient
    assert requests.Session.send.__wrapped__ and staging._guarded          # the guard is on at import
    httpx.Client.send = httpx.Client.send.__wrapped__                      # TestClient itself is httpx
    c = TestClient(server.app, base_url="https://staging.example.org")
    via = {"cf-connecting-ip": "203.0.113.9"}
    assert c.get("/", headers=via, follow_redirects=False).headers["location"] == "/login"
    assert c.post("/api/rpc", json={"method": "x", "args": []}, headers=via).status_code == 401
    r = c.get("/oauth/start", headers=via, follow_redirects=False)
    assert "redirect_uri=https%3A%2F%2Fstaging.example.org%2Foauth%2Fcallback" in r.headers["location"], r.headers
    names = [k.split("=")[0] for k in r.headers.get_list("set-cookie")]
    assert names == ["crm_staging_session"], names
    import itsdangerous, base64, json
    forged = itsdangerous.TimestampSigner("shared").sign(base64.b64encode(json.dumps({"user": "OWNER"}).encode())).decode()
    for name in ("session", "crm_staging_session"):                        # a live-CRM cookie, either name
        c.cookies.clear()
        assert c.post("/api/rpc", json={"method": "x", "args": []},
                      headers={**via, "cookie": f"{name}={forged}"}).status_code == 401
    print("BOOT-OK")
''').replace("OWNER", OWNER)


def _boot(tmp_path, live_team, **env):
    base = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST") and k != "AVANTI_DEV_USER"}
    client = ('{"web":{"client_id":"test-client","client_secret":"test","auth_uri":"https://accounts.google.com/o/oauth2/auth",'
              '"token_uri":"https://oauth2.googleapis.com/token"}}')
    base.update(AVANTI_ENV="staging", AVANTI_DATASTORE="sqlite", AVANTI_SQLITE_PATH=str(tmp_path / "crm.staging.sqlite"),
                AVANTI_TABLES_DIR=str(tmp_path), AVANTI_WEB_BASE_URL="https://staging.example.org",
                AVANTI_TEAM_DB_PATH=str(live_team), AVANTI_SESSION_SECRET="shared", WEB_OAUTH_CLIENT_JSON=client,
                AVANTI_LOOPBACK_BYPASS="1", AVANTI_FAKE_LLM="1", AVANTI_FAKE_DRIVE="1", AVANTI_GCS_BUCKET="")
    base.update(env)
    return subprocess.run([sys.executable, "-c", BOOT], cwd=ROOT, env=base, capture_output=True, text=True, timeout=120)


def test_booted_as_on_the_vm(tmp_path, live_team):
    r = _boot(tmp_path, live_team)
    assert "BOOT-OK" in r.stdout, r.stdout[-2000:] + r.stderr[-3000:]


def test_boot_fails_without_the_oauth_client(tmp_path, live_team):
    r = _boot(tmp_path, live_team, WEB_OAUTH_CLIENT_JSON="")
    assert r.returncode != 0 and "refusing to boot in staging" in r.stderr


def test_run_staging_sets_what_staging_needs():
    """The start script: a required setting dropped from it would only show on the VM."""
    s = (ROOT / "vm" / "run_staging.sh").read_text()
    for line in ("export AVANTI_ENV=staging", "export AVANTI_TEAM_DB_PATH=/data/crm.sqlite",
                 "export AVANTI_WEB_BASE_URL=https://staging-crm.avantifellows.org", "--host 127.0.0.1"):
        assert line in s, line
    assert "unset WEB_OAUTH_CLIENT_JSON" not in s
    drop = next(ln for ln in s.splitlines() if ln.startswith("unset DISCORD_BOT_TOKEN"))
    for k in ("AVANTI_ADMIN_TOKEN", "AVANTI_BUDGET_API_TOKEN", "AVANTI_AGENT_TOKEN", "MAILCHIMP_API_KEY"):
        assert k in drop
    assert s.index("vm_secrets.py)") < s.index("unset DISCORD_BOT_TOKEN")      # after the secrets are loaded
