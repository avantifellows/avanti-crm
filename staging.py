"""Everything the staging copy does differently because real people open it over the internet.

Staging (vm/run_staging.sh, AVANTI_ENV=staging) is a second server on the production VM with a COPY
of the production database. It is reached at its own hostname with the same Google sign-in as the
live CRM. All of it lives here, and every check fails CLOSED. Off staging each function is a no-op.

Who gets in
    active_on_prod(email)   The team table on staging is as old as the last refresh, so someone
                            deactivated on the live CRM would keep staging until the next one. The
                            allowlist check therefore also reads the LIVE team table (read-only,
                            AVANTI_TEAM_DB_PATH). Unset or unreadable = nobody.
    PUBLIC / is_public      The live CRM has public pages (giving, donor portal, policies). On
                            staging they need sign-in too. Only the sign-in pages, the health
                            check, the deploy flag and the two signature-checked payment webhooks
                            answer an anonymous request.
    loopback_bypass(req)    No-login access for the maintainer's SSH tunnel and for curl on the VM,
                            as AVANTI_DEV_USER (else the first owner). Needs ALL of: the switch
                            AVANTI_LOOPBACK_BYPASS=1, a loopback peer, no proxy header, and a
                            localhost Host header. A request through cloudflared fails the last two.
    missing_config()        What must be set before staging may boot at all.
    session_secret / COOKIE The session cookie has its own name and its own signing key, derived
                            from the shared secret: a staging cookie is worthless on the live CRM
                            and the other way round.

What it can touch
    guard_outbound()        Staging holds production credentials (it reads mail, Drive and the
                            bucket). This wraps the HTTP libraries so that this process can only
                            READ from outside: anything but GET/HEAD/OPTIONS raises Blocked, except
                            the calls in _allowed(). Discord is refused outright, and Stripe and
                            Razorpay are refused unless the key is a sandbox key.

What it looks like
    Banner                  A strip on every HTML page saying this is staging and how old the data
                            is. deploy-staging.sh --refresh-db touches <database>.refreshed.
    (web_security.SecurityHeaders adds X-Robots-Tag: noindex.)
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import html
import logging
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import web_security
from apierrors import UserError

log = logging.getLogger(__name__)
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
PUBLIC = ("/login", "/oauth/start", "/oauth/callback", "/healthz", "/api/deploy-state",
          "/give/webhook", "/give/india/webhook")
CONNECT_OFF = ("/auth", "/link")   # connecting a Google account writes its token to the live bucket


def on() -> bool:
    return web_security.env() == "staging"


# ------------------------------------------------------------------ who gets in
def missing_config() -> list[str]:
    return [k for k in ("WEB_OAUTH_CLIENT_JSON", "AVANTI_SESSION_SECRET", "AVANTI_TEAM_DB_PATH")
            if not os.environ.get(k)]


def is_public(path: str) -> bool:
    return path in PUBLIC


def active_on_prod(email: str, emails_of) -> bool:
    """Is `email` on an ACTIVE row of the live team table? `emails_of(row)` is server._emails_of."""
    if not on():
        return True
    path = os.environ.get("AVANTI_TEAM_DB_PATH", "")
    if not path:
        log.error("staging sign-in refused: AVANTI_TEAM_DB_PATH is not set")
        return False
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            con.row_factory = sqlite3.Row
            rows = [dict(r) for r in con.execute("SELECT email, other_emails, active FROM team")]
        finally:
            con.close()
    except sqlite3.Error:
        log.exception("staging sign-in refused: cannot read the live team table")
        return False
    return any(str(r["active"]) == "1" and email in emails_of(r) for r in rows)


def loopback_bypass(req) -> bool:
    if not on() or os.environ.get("AVANTI_LOOPBACK_BYPASS") != "1" or not web_security.direct_local(req):
        return False
    try:
        return urlsplit("//" + (req.headers.get("host") or "")).hostname in LOCAL_HOSTS
    except ValueError:   # a malformed Host header
        return False


def cookie_name() -> str:
    return "crm_staging_session" if on() else "session"


def session_secret() -> str:
    """The key that signs session cookies ("" when none is configured)."""
    s = os.environ.get("AVANTI_SESSION_SECRET") or ""
    return hmac.new(s.encode(), b"avanti-crm staging session", hashlib.sha256).hexdigest() if s and on() else s


# ------------------------------------------------------------------ what it can touch
class Blocked(UserError):
    """Staging tried to change something outside itself. /api/rpc shows the message."""


def refuse(what: str) -> None:
    """For a function that swallows errors, so guard_outbound()'s refusal would never be seen."""
    if on():
        raise Blocked(f"This is staging, so it can't {what}. Do this on the live CRM.")


_READS = ("GET", "HEAD", "OPTIONS")
_TOKEN_URLS = {("oauth2.googleapis.com", "/token"), ("oauth2.googleapis.com", "/tokeninfo"),
               ("accounts.google.com", "/o/oauth2/token"), ("www.googleapis.com", "/oauth2/v4/token")}


def _header(headers, name: str) -> str:
    for k, v in (headers or {}).items():
        k = k.decode("latin-1") if isinstance(k, bytes) else str(k)
        if k.lower() == name:
            return v.decode("latin-1") if isinstance(v, bytes) else str(v)
    return ""


def _basic_user(headers) -> str:
    kind, _, val = _header(headers, "authorization").partition(" ")
    if kind.lower() != "basic":
        return ""
    try:
        return base64.b64decode(val).decode().partition(":")[0]
    except ValueError:
        return ""


def _under(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def _allowed(method: str, url: str, headers) -> bool:
    u = urlsplit(str(url))
    host, path = (u.hostname or "").lower(), u.path
    if _under(host, "discord.com") or _under(host, "discordapp.com") or _under(host, "discord.gg"):
        return False
    if _under(host, "stripe.com"):
        return _basic_user(headers).startswith(("sk_test_", "rk_test_"))
    if _under(host, "razorpay.com"):
        return _basic_user(headers).startswith("rzp_test_")
    if method.upper() in _READS:
        return True
    if (host, path) in _TOKEN_URLS:                                     # signing in, refreshing a token
        return True
    if host == "aiplatform.googleapis.com" or host.endswith("-aiplatform.googleapis.com") \
            or host == "api.anthropic.com":                             # asking a model
        return True
    if host == "bigquery.googleapis.com" and path.endswith("/queries"):   # student_stories' SELECT
        return True
    # googleapiclient sends a GET with a very long URL as a POST carrying this header.
    return _under(host, "googleapis.com") and _header(headers, "x-http-method-override").upper() == "GET"


def check(method: str, url, headers=None) -> None:
    if _allowed(method or "GET", str(url), headers):
        return
    host = urlsplit(str(url)).hostname or "?"
    print(f"[staging] blocked {method} to {host}", flush=True)
    raise Blocked(f"This is staging, so nothing is sent to or changed in {host}. Do this on the live CRM.")


_guarded = False


def guard_outbound() -> bool:
    """Wrap every HTTP client the app uses. Called once, when server.py is imported on staging
    (the web process and its housekeeping child both import it). True if it is in force."""
    global _guarded
    if not on() or _guarded:
        return _guarded
    import urllib.request

    import aiohttp
    import httplib2
    import httpx
    import requests

    def wrap(cls, name, look):
        """Replace cls.name with a version that runs check(*look(args, kwargs)) first."""
        real = getattr(cls, name)

        def guarded(self, *a, **kw):
            check(*look(a, kw))
            return real(self, *a, **kw)
        guarded.__wrapped__ = real
        setattr(cls, name, guarded)

    def prepared(a, kw):            # requests + httpx: a request object
        r = a[0] if a else kw["request"]
        return r.method, r.url, r.headers

    def h2(a, kw):                  # httplib2.Http.request(uri, method="GET", body=None, headers=None, ...)
        return (a[1] if len(a) > 1 else kw.get("method", "GET"), a[0] if a else kw["uri"],
                a[3] if len(a) > 3 else kw.get("headers"))

    def aio(a, kw):                 # aiohttp.ClientSession._request(method, url, **kw)
        return a[0] if a else kw["method"], a[1] if len(a) > 1 else kw["str_or_url"], kw.get("headers")

    def url_open(a, kw):            # OpenerDirector.open(url or Request, data=None, ...)
        r, data = a[0] if a else kw["fullurl"], a[1] if len(a) > 1 else kw.get("data")
        if isinstance(r, str):
            return "POST" if data is not None else "GET", r, None
        return "POST" if data is not None else r.get_method(), r.full_url, dict(r.header_items())

    wrap(requests.Session, "send", prepared)
    wrap(httpx.Client, "send", prepared)
    wrap(httpx.AsyncClient, "send", prepared)
    wrap(httplib2.Http, "request", h2)
    wrap(aiohttp.ClientSession, "_request", aio)
    wrap(urllib.request.OpenerDirector, "open", url_open)
    _guarded = True
    print("[staging] outbound guard on: this process reads from outside and changes nothing there", flush=True)
    return True


# ------------------------------------------------------------------ what it looks like
_IST = timezone(timedelta(hours=5, minutes=30))
_BODY = re.compile(rb"<body\b[^>]*>", re.I)


def refreshed_at() -> str:
    """When the database was last copied from the live CRM, e.g. "22 Dec 2026, 14:17 IST", or ""."""
    try:
        t = os.stat(os.environ.get("AVANTI_SQLITE_PATH", "") + ".refreshed").st_mtime
    except OSError:
        return ""
    return datetime.fromtimestamp(t, _IST).strftime("%-d %b %Y, %H:%M IST")


def banner_html() -> str:
    when, live = refreshed_at(), os.environ.get("AVANTI_LIVE_URL", "")
    link = f' <a href="{html.escape(live, quote=True)}">Open the live CRM</a>' if live else ""
    # The strip is fixed, so the page moves down by its height, and the app's own sticky sidebar
    # and header stick below it instead of under it. On a phone the sentence takes 2-3 lines.
    return ("<style>:root{--stg:28px}@media(max-width:760px){:root{--stg:44px}}"
            "@media(max-width:480px){:root{--stg:60px}}"
            "#staging-strip{position:fixed;top:0;left:0;right:0;height:var(--stg);z-index:9999;background:#c2410c;"
            "color:#fff;font:600 12.5px/18px -apple-system,Segoe UI,Roboto,Arial,sans-serif;text-align:center;"
            "padding:0 10px;display:flex;align-items:center;justify-content:center;overflow:hidden}"
            "#staging-strip a{color:#fff;text-decoration:underline;white-space:nowrap}html{padding-top:var(--stg)}"
            "#nav{top:var(--stg)!important;height:calc(100vh - var(--stg))!important}"
            "header.glass{top:var(--stg)!important}"
            "#gmailNag{display:none}</style>"   # the "Connect Google" card: /auth is off here (connect_off)
            '<div id="staging-strip" role="status"><span>STAGING, not the live CRM. Changes here are wiped at the '
            f'next refresh{f" (data copied {when})" if when else ""}.{link}</span></div>')


class Banner:
    """ASGI middleware: put banner_html() at the top of every HTML page. Sits inside GZip, so it
    sees plain bytes. Conditional request headers are dropped, because the page's ETag does not
    cover the strip and a 304 would keep an old date on screen."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not on():
            return await self.app(scope, receive, send)
        scope = {**scope, "headers": [(k, v) for k, v in scope["headers"]
                                      if k not in (b"if-none-match", b"if-modified-since")]}
        start, chunks = None, []

        async def _send(msg):
            nonlocal start
            if msg["type"] == "http.response.start":
                kind = next((v for k, v in msg.get("headers", []) if k.lower() == b"content-type"), b"")
                if kind.startswith(b"text/html") and scope.get("method") != "HEAD":
                    start = msg          # held until the body is complete: its length changes
                    return
            elif start is not None and msg["type"] == "http.response.body":
                chunks.append(msg.get("body", b""))
                if msg.get("more_body"):
                    return
                body, strip = b"".join(chunks), banner_html().encode()
                m = _BODY.search(body)
                at = m.end() if m else 0
                body = body[:at] + strip + body[at:]
                headers = [(k, v) for k, v in start["headers"] if k.lower() not in (b"content-length", b"etag")]
                await send({**start, "headers": headers + [(b"content-length", str(len(body)).encode())]})
                msg = {"type": "http.response.body", "body": body}
            await send(msg)

        await self.app(scope, receive, _send)


def connect_off(path: str):
    """The page shown in place of /auth on staging, else None."""
    if not on() or not web_security._under(path, CONNECT_OFF):
        return None
    from fastapi.responses import HTMLResponse
    return HTMLResponse("<!doctype html><title>Staging</title><body><h1>Connect Google on the live CRM</h1>"
                        "<p>Staging can't connect a mailbox, calendar or contacts: it uses the connections made "
                        'on the live CRM. <a href="/">Back to staging</a></p></body>', status_code=403)
