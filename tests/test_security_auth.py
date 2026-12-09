"""Fail-closed auth for the open-source release (web_security.py + the server.py gate).

Pins: the OAuth `state` is checked explicitly and used once (a forged /auth/callback could attach
an attacker's Google account to a signed-in member); a deactivated member's session stops working
within a minute; no-login "open mode" needs a declared AVANTI_ENV and a loopback, unproxied peer;
/api/rpc takes JSON only; token-less admin / budget / connector routes are refused when AVANTI_ENV
is unset; the security headers are on every response.
"""
import os
import tempfile
import types

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent_rpc  # noqa: E402
import server  # noqa: E402
import web_security  # noqa: E402

MEMBER = "member@example.org"


class FakeFlow:
    code_verifier = "verifier"
    credentials = object()

    def authorization_url(self, **kw):
        return "https://accounts.example.org/o/auth", "STATE-1"

    def fetch_token(self, **kw):
        pass


@pytest.fixture
def oauth(monkeypatch):
    """OAuth configured (as in prod), Google faked, the allowlist a set the test controls."""
    allowed = {MEMBER}
    monkeypatch.setattr(server, "_CLIENT_CONFIG", {"web": {"client_id": "test-client"}})
    monkeypatch.setattr(server, "_flow", lambda *a, **k: FakeFlow())
    monkeypatch.setattr(server, "_verify_email", lambda creds: MEMBER)
    monkeypatch.setattr(server, "_email_allowed", lambda e: e in allowed)
    monkeypatch.setattr(web_security, "_SEEN", {})
    # https: the session cookie is Secure (https_only=True) and is not sent over http.
    return TestClient(server.app, base_url="https://testserver"), allowed


def _login(c):
    assert c.get("/oauth/start", follow_redirects=False).status_code in (302, 307)
    r = c.get("/oauth/callback?state=STATE-1&code=abc", follow_redirects=False)
    assert r.status_code in (302, 307) and r.headers["location"] == "/"


def _rpc(c, **kw):
    return c.post("/api/rpc", json={"method": "noSuchMethod", "args": []}, **kw)


# --- OAuth state -------------------------------------------------------------------------------
def test_login_needs_the_state_this_browser_started(oauth):
    c, _ = oauth
    assert c.get("/oauth/callback?state=STATE-1&code=abc", follow_redirects=False).status_code == 400
    assert _rpc(c).status_code == 401                       # no session was created
    _login(c)
    assert _rpc(c).status_code == 400                       # signed in: past the gate ("unknown method")


def test_state_is_single_use(oauth):
    c, _ = oauth
    _login(c)
    c.get("/logout", follow_redirects=False)
    assert c.get("/oauth/callback?state=STATE-1&code=abc", follow_redirects=False).status_code == 400


def test_forged_auth_callback_cannot_attach_an_identity(oauth, monkeypatch):
    """The account-takeover shape: a signed-in member opens a crafted /auth/callback carrying the
    attacker's code. With no stored state oauthlib skipped the check and the attacker's address
    became one of the member's identities."""
    c, _ = oauth
    attached = []
    monkeypatch.setattr(server, "_attach_identity", lambda me, new: attached.append((me, new)) or (True, ""))
    monkeypatch.setattr(server.email_sync, "save_token", lambda email, creds: "slug")
    _login(c)
    for q in ("state=forged&code=x", "code=x"):
        assert c.get(f"/auth/callback?{q}", follow_redirects=False).status_code == 400, q
    assert attached == []
    c.get("/auth/start", follow_redirects=False)            # the real flow still works
    assert c.get("/auth/callback?state=STATE-1&code=x", follow_redirects=False).status_code in (302, 307)
    assert attached == [(MEMBER, MEMBER)]


def test_link_callback_route_is_gone(oauth):
    c, _ = oauth
    _login(c)
    assert c.get("/link/callback?code=x", follow_redirects=False).status_code == 404


# --- revocation --------------------------------------------------------------------------------
def test_deactivated_member_is_signed_out_at_the_next_check(oauth, monkeypatch):
    c, allowed = oauth
    _login(c)
    assert _rpc(c).status_code == 400
    allowed.discard(MEMBER)                                 # an admin deactivates them
    monkeypatch.setattr(web_security, "_SEEN", {})          # ...and the minute passes
    assert _rpc(c).status_code == 401
    allowed.add(MEMBER)
    assert _rpc(c).status_code == 401                       # the session itself was cleared


# --- open (no-login) mode ----------------------------------------------------------------------
def test_open_mode_serves_loopback_only(monkeypatch):
    monkeypatch.setattr(server, "_CLIENT_CONFIG", None)
    monkeypatch.setenv("AVANTI_ENV", "staging")
    c = TestClient(server.app)
    assert _rpc(c).status_code == 400                       # direct, local: served as the dev user
    for h in ("cf-connecting-ip", "x-forwarded-for", "cf-ray"):  # through cloudflared / a proxy
        assert _rpc(c, headers={h: "203.0.113.9"}).status_code == 403, h
    assert c.get("/legal", headers={"cf-connecting-ip": "203.0.113.9"}).status_code == 200   # public


def test_direct_local_peers():
    def req(host, headers=None):
        return types.SimpleNamespace(client=types.SimpleNamespace(host=host), headers=headers or {})
    assert web_security.direct_local(req("127.0.0.1")) and web_security.direct_local(req("::1"))
    assert not web_security.direct_local(req("10.0.0.7"))
    assert not web_security.direct_local(req("127.0.0.1", {"x-forwarded-for": "203.0.113.9"}))
    assert not web_security.direct_local(types.SimpleNamespace(client=None, headers={}))


def test_no_oauth_and_no_declared_env_refuses(monkeypatch):
    """A fork started with bare `uvicorn server:app`: was the whole CRM, anonymously, as owner-admin."""
    monkeypatch.setattr(server, "_CLIENT_CONFIG", None)
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    monkeypatch.setattr(web_security, "_under_test", lambda: False)
    c = TestClient(server.app)
    assert _rpc(c).status_code == 503
    assert c.get("/", follow_redirects=False).status_code == 503
    assert c.get("/legal").status_code == 200               # public pages still answer
    for env in ("production", "prod"):
        monkeypatch.setenv("AVANTI_ENV", env)
        assert server._open_mode() is False


# --- token-less machine routes -----------------------------------------------------------------
def test_tokenless_routes_refused_when_env_unset(monkeypatch):
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    for k in ("AVANTI_ADMIN_TOKEN", "AVANTI_BUDGET_API_TOKEN", "AVANTI_AGENT_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(web_security, "_under_test", lambda: False)
    assert server._admin_ok(types.SimpleNamespace(headers={})) is False
    c = TestClient(server.app)
    assert c.post("/admin/refresh").status_code == 403
    assert c.post("/admin/kb-autofill", json={"apply": True}).status_code in (403, 503)   # login-gated too
    assert c.get("/api/budget/grants").status_code == 403
    assert agent_rpc.token_ok(None, False) is False
    monkeypatch.setenv("AVANTI_ENV", "local")
    assert server._admin_ok(types.SimpleNamespace(headers={})) is True
    assert agent_rpc.token_ok(None, False) is True
    monkeypatch.setenv("AVANTI_ENV", "staging")
    assert agent_rpc.token_ok(None, False) is False         # staging DB is a prod copy


def test_admin_token_compare(monkeypatch):
    monkeypatch.setenv("AVANTI_ADMIN_TOKEN", "s3cret")
    assert server._admin_ok(types.SimpleNamespace(headers={"X-Admin-Token": "s3cret"}))
    assert not server._admin_ok(types.SimpleNamespace(headers={"X-Admin-Token": "s3cre"}))
    assert not server._admin_ok(types.SimpleNamespace(headers={}))


# --- request shape + headers -------------------------------------------------------------------
def test_rpc_takes_json_only():
    c = TestClient(server.app)
    r = c.post("/api/rpc", content='{"method": "noSuchMethod", "args": []}',
               headers={"content-type": "text/plain"})
    assert r.status_code == 415
    assert _rpc(c).status_code == 400


def test_security_headers():
    c = TestClient(server.app)
    r = _rpc(c)
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "SAMEORIGIN"
    assert r.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    legal = c.get("/legal")
    assert legal.headers["x-content-type-options"] == "nosniff"
    assert "x-frame-options" not in legal.headers          # public pages may be framed


# --- Content-Security-Policy -------------------------------------------------------------------
def _csp(r) -> dict:
    """The header as {directive: [sources]}."""
    out = {}
    for part in r.headers["content-security-policy"].split(";"):
        name, *srcs = part.split()
        out[name] = srcs
    return out


def _common(p: dict):
    assert p["default-src"] == ["'self'"]
    assert p["object-src"] == ["'none'"]
    assert p["base-uri"] == ["'self'"]
    assert p["connect-src"][0] == "'self'" and p["img-src"][0] == "'self'"
    assert "'unsafe-eval'" not in p["script-src"]           # the SPA has no eval (Preview.html _uSearchKey)
    assert "*" not in p["script-src"] and "https:" not in p["script-src"]


def test_csp_on_the_app_shell():
    c = TestClient(server.app)
    r = c.get("/")
    assert r.status_code == 200 and "<html" in r.text.lower()
    p = _csp(r)
    _common(p)
    assert p["frame-ancestors"] == ["'none'"]
    assert p["form-action"] == ["'self'"]
    assert "https://cdn.jsdelivr.net" in p["script-src"]    # marked + DOMPurify
    assert "https://fonts.gstatic.com" in p["font-src"]
    assert not any("stripe" in s or "razorpay" in s for s in p["script-src"])   # payment origins stay on /give
    assert _csp(_rpc(c)) == p and _csp(c.get("/login")) == p


def test_csp_on_the_public_pages():
    c = TestClient(server.app)
    for path in ("/give", "/give/india", "/give/start"):
        r = c.get(path)
        assert r.status_code == 200, path
        p = _csp(r)
        _common(p)
        assert "frame-ancestors" not in p, path             # the giving pages may be framed, as before
        for host in ("https://js.stripe.com", "https://checkout.razorpay.com"):
            assert host in p["script-src"], (path, host)
        assert "https://api.razorpay.com" in p["frame-src"] and "https://hooks.stripe.com" in p["frame-src"]
        assert "https://checkout.stripe.com" in p["form-action"] and "https://rzp.io" in p["form-action"]
        assert "https://cdn.tailwindcss.com" not in p["script-src"]
    for path in ("/legal", "/privacy", "/terms"):
        p = _csp(c.get(path))
        _common(p)
        assert "frame-ancestors" not in p, path
    donor = _csp(c.get("/donor/not-a-token"))               # the donor portal: app profile, never framed
    _common(donor)
    assert donor["frame-ancestors"] == ["'none'"] and donor["form-action"] == ["'self'"]
    assert "https://js.stripe.com" in web_security.csp("/admin/stripe-fc")   # bank-link page loads Stripe.js
    assert "https://js.stripe.com" not in web_security.csp("/giveaway")


def test_csp_left_alone_when_a_route_sets_its_own():
    import asyncio

    sent = []

    async def app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200,
                    "headers": [(b"content-security-policy", b"sandbox")]})

    async def send(msg):
        sent.append(msg)
    asyncio.run(web_security.SecurityHeaders(app)({"type": "http", "path": "/"}, None, send))
    got = [v for k, v in sent[0]["headers"] if k == b"content-security-policy"]
    assert got == [b"sandbox"]
