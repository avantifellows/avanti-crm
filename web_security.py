"""Request-level security checks for the CRM web app (server.py may only shrink, so they live here).

Every check fails CLOSED: when the answer is unclear, the request is refused.

open_mode(is_prod)
    May this process run without a login (no OAuth client, every request acts as AVANTI_DEV_USER)?
    Only where that is declared: AVANTI_ENV local / dev / test, or a pytest run. Never in
    production or on staging (people open both over the internet; see staging.py), and never when
    AVANTI_ENV is simply unset: a fork started with `uvicorn server:app` and no configuration used
    to serve the whole CRM, anonymously, as the hardcoded owner-admin.
dev_user()
    The identity open mode acts as. Only an explicit AVANTI_DEV_USER; there is no built-in default.
direct_local(req)
    Open mode serves this machine only: a loopback peer that did not come through a proxy
    (cloudflared and friends add the headers in PROXY_HEADERS). An SSH/IAP tunnel is loopback; a
    `cloudflared tunnel --url http://localhost:8080` quick tunnel is not.
oauth_state_ok(req, key)
    The OAuth `state` round-trip, checked explicitly and used once. oauthlib skips the check when
    the stored state is missing, which let a crafted /auth/callback link attach an attacker's
    Google account to a signed-in member's profile (and so let the attacker sign in as them).
session_user (allowed_cached / remember)
    A signed-in session is re-checked against the team allowlist every RECHECK_SECONDS, so
    deactivating a member ends their access within a minute instead of when the 14-day cookie ends.
SecurityHeaders
    nosniff, a referrer policy that keeps /donor/<token> links out of third-party Referer headers,
    SAMEORIGIN framing outside the public giving pages, and a Content-Security-Policy (csp()).
    On staging also X-Robots-Tag, so no search engine lists it.
csp(path)
    The Content-Security-Policy for a path. Two profiles: the app (the SPA shell, login, donor
    portal, photo and event pages) and the payment pages (/give/**, /admin/stripe-fc), which
    also load Stripe.js / Embedded Checkout and Razorpay Checkout. Inline <script>, inline
    event handlers and inline styles are everywhere in Preview.html and the page builders, so
    script-src and style-src carry 'unsafe-inline'; what the policy buys is the rest: scripts,
    frames and XHR only from the origins listed here, no plugins, no <base> hijack, forms post
    only to us (and, on payment pages, the processors' hosted checkouts), and no framing.
"""
from __future__ import annotations

import hmac
import logging
import os
import sys
import time

log = logging.getLogger(__name__)

OPEN_ENVS = ("local", "dev", "test")
# cloudflared (and any reverse proxy) adds these to every request it carries in from outside.
PROXY_HEADERS = ("cf-connecting-ip", "cf-ray", "cf-ipcountry", "cf-visitor", "cf-access-jwt-assertion",
                 "x-forwarded-for", "x-forwarded-proto", "x-real-ip", "forwarded")
RECHECK_SECONDS = 60
# Public pages that other sites may legitimately show; everything else refuses to be framed.
FRAMEABLE = ("/give", "/photos", "/privacy", "/terms", "/legal")

# ---- Content-Security-Policy ----------------------------------------------------------------
# Every external origin a served page loads from, by directive. Found by grepping
# apps_script/Preview.html, apps_script/modules/*.js and each module that renders HTML.
# Adding a CDN, font or payment widget means adding its origin here; a missing one shows up as
# a "Refused to load" error in the browser console, not as a server error.
_BASE = {
    "default-src": ["'self'"],
    "script-src": ["'self'", "'unsafe-inline'"],
    "style-src": ["'self'", "'unsafe-inline'", "https://fonts.googleapis.com"],   # Figtree / Lora
    "font-src": ["'self'", "data:", "https://fonts.gstatic.com"],
    # Any https image: contact photos and story thumbnails are stored URLs, and an image cannot
    # run code. data: for the inline logos and favicon, blob: for photo previews before upload.
    "img-src": ["'self'", "data:", "blob:", "https:"],
    "connect-src": ["'self'"],
    "frame-src": ["'self'"],
    "object-src": ["'none'"],
    "base-uri": ["'self'"],
    # Sign-in is a link to Google (/oauth/start redirects), never a form, so 'self' is enough.
    "form-action": ["'self'"],
}
# The SPA shell: Tailwind's Play CDN (only when apps_script/tailwind.build.css was not built, e.g.
# a fresh checkout) and marked + DOMPurify for markdown notes.
_APP_EXTRA = {"script-src": ["https://cdn.tailwindcss.com", "https://cdn.jsdelivr.net"]}
# Stripe.js (Embedded Checkout on /give, the fundraiser pages; Financial Connections on
# /admin/stripe-fc) per Stripe's CSP guide, and Razorpay Checkout (checkout.js from
# checkout.razorpay.com, its frame from api.razorpay.com, telemetry to lumberjack.razorpay.com,
# risk bundle from cdn.razorpay.com). form-action: the no-JavaScript fallback posts to us and
# we 303 to Stripe's hosted Checkout or a Razorpay payment link (rzp.io → razorpay.com); Chrome
# applies form-action to that redirect.
_PAY_EXTRA = {
    "script-src": ["https://js.stripe.com", "https://*.js.stripe.com", "https://checkout.stripe.com",
                   "https://checkout.razorpay.com", "https://*.razorpay.com"],
    "frame-src": ["https://js.stripe.com", "https://*.js.stripe.com", "https://hooks.stripe.com",
                  "https://checkout.stripe.com", "https://*.stripe.com", "https://link.com",
                  "https://*.link.com", "https://api.razorpay.com", "https://*.razorpay.com"],
    "connect-src": ["https://api.stripe.com", "https://checkout.stripe.com", "https://*.stripe.com",
                    "https://*.razorpay.com"],
    "form-action": ["https://checkout.stripe.com", "https://rzp.io", "https://razorpay.com",
                    "https://*.razorpay.com"],
}
PAYMENT_PAGES = ("/give", "/admin/stripe-fc")


def _under(path: str, prefixes) -> bool:
    return any(path == p or path.startswith(p + "/") for p in prefixes)


def _policy(extra: dict, frameable: bool) -> str:
    d = {k: list(v) for k, v in _BASE.items()}
    for k, v in extra.items():
        d[k] = d.get(k, []) + v
    if not frameable:   # FRAMEABLE pages keep today's rule (no X-Frame-Options): any site may frame them
        d["frame-ancestors"] = ["'none'"]
    return "; ".join(f"{k} {' '.join(v)}" for k, v in d.items())


_CSP = {(pay, fr): _policy(_PAY_EXTRA if pay else _APP_EXTRA, fr)
        for pay in (False, True) for fr in (False, True)}


def csp(path: str) -> str:
    """The Content-Security-Policy header value for a request path (see the module docstring)."""
    return _CSP[(_under(path, PAYMENT_PAGES), path.startswith(FRAMEABLE))]


def _under_test() -> bool:
    return "pytest" in sys.modules


def env() -> str:
    return os.environ.get("AVANTI_ENV", "").strip().lower()


def open_mode(is_prod: bool) -> bool:
    if is_prod or env() == "staging":
        return False
    return env() in OPEN_ENVS or _under_test()


def dev_user() -> str:
    return (os.environ.get("AVANTI_DEV_USER") or "").strip().lower()


def direct_local(req) -> bool:
    if any(h in req.headers for h in PROXY_HEADERS):
        return False
    host = req.client.host if getattr(req, "client", None) else ""
    return host in ("127.0.0.1", "::1") or (host == "testclient" and _under_test())


def oauth_state_ok(req, key: str) -> bool:
    want = req.session.pop(key, None)
    got = req.query_params.get("state") or ""
    ok = bool(want) and bool(got) and hmac.compare_digest(str(want), got)
    if not ok:
        log.warning("oauth callback refused: %s state %s", key, "missing" if not want else "mismatched")
    return ok


def bootstrap_admins() -> set:
    """Break-glass: always-allowed, always-admin emails, so a wrong/empty team table can never
    lock everyone out (hit twice on 2026-06-10). The owners' addresses are private org config
    (`owner_admins`, org_config.py); AVANTI_BOOTSTRAP_ADMIN (comma-separated) adds others. Empty
    config (tests, a fork) means NO break-glass admins — never everyone."""
    import org_config
    cfg = org_config.get("owner_admins", []) or []
    extra = os.environ.get("AVANTI_BOOTSTRAP_ADMIN", "").split(",")
    return {e.strip().lower() for e in [*cfg, *extra] if isinstance(e, str) and e.strip()}


def open_mode_refusal(req, is_open: bool):
    """None when open mode may serve this (non-public) request, else the refusal response."""
    from fastapi.responses import JSONResponse
    path = req.url.path
    if not is_open:
        print(f"[auth] refused {path}: no OAuth client and AVANTI_ENV={env()!r} is not an open-mode env", flush=True)
        return JSONResponse({"error": "sign-in is not configured (set WEB_OAUTH_CLIENT_JSON, or "
                                      "AVANTI_ENV=local for a local run)"}, status_code=503)
    if not direct_local(req):
        print(f"[auth] refused {path}: open mode serves loopback only (peer/proxy headers)", flush=True)
        return JSONResponse({"error": "this instance has no login and serves this machine only"}, status_code=403)
    return None


def json_only(req):
    """/api/rpc takes JSON only: a cross-site <form> can POST text/plain with no CORS preflight."""
    from fastapi.responses import JSONResponse
    if (req.headers.get("content-type") or "").split(";")[0].strip().lower() != "application/json":
        return JSONResponse({"error": "/api/rpc takes application/json"}, status_code=415)
    return None


def oauth_expired(page: str, href: str):
    from fastapi.responses import HTMLResponse
    return HTMLResponse(page.format(
        title="Sign-in expired — Avanti CRM", h1="That sign-in link has expired",
        sub="It was already used, or it was not started from this browser. Start again.",
        href=href, btn="Start again", extra=""), status_code=400)


_SEEN: dict = {}   # email -> (allowed, checked_at)


async def session_user(req, allowed) -> str:
    """The signed-in email, re-checked against `allowed` (the team allowlist) every
    RECHECK_SECONDS; a member no longer on it has the session cleared and gets ""."""
    import asyncio
    u = req.session.get("user") or ""
    if not u:
        return ""
    ok = allowed_cached(u)
    if ok is None:
        ok = remember(u, await asyncio.to_thread(allowed, u))
    if not ok:
        print(f"[auth] session for {u} is no longer on the team allowlist — signed out", flush=True)
        req.session.clear()
        return ""
    return u


def allowed_cached(email: str):
    """True/False from a check made in the last RECHECK_SECONDS, else None (re-check now)."""
    hit = _SEEN.get(email)
    if hit and time.time() - hit[1] < RECHECK_SECONDS:
        return hit[0]
    return None


def remember(email: str, ok: bool) -> bool:
    _SEEN[email] = (bool(ok), time.time())
    return bool(ok)


class SecurityHeaders:
    """ASGI middleware: adds the headers below to every HTTP response that lacks them."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)
        path = scope.get("path", "")
        extra = [(b"x-content-type-options", b"nosniff"),
                 (b"referrer-policy", b"strict-origin-when-cross-origin"),
                 (b"content-security-policy", csp(path).encode())]
        if not path.startswith(FRAMEABLE):
            extra.append((b"x-frame-options", b"SAMEORIGIN"))
        if env() == "staging":
            extra.append((b"x-robots-tag", b"noindex, nofollow, noarchive"))

        async def _send(msg):
            if msg["type"] == "http.response.start":
                headers = list(msg.get("headers") or [])
                have = {k.lower() for k, _ in headers}
                msg = {**msg, "headers": headers + [(k, v) for k, v in extra if k not in have]}
            await send(msg)

        await self.app(scope, receive, _send)
