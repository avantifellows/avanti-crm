"""The CRM pauses while a deploy is going out.

Every deploy path runs deploy.sh (or deploy-staging.sh): a laptop, a cloud session over the IAP
tunnel, and the Deploy page's job on the VM. Before it copies any code, the script raises a flag
file beside the tree it deploys (`/opt/avanti-crm.deploying`, staging
`/opt/avanti-crm-staging.deploying`; scripts/deploy_pause.sh) and clears it when it exits, however
it exits. This module reads that flag:

  GET /api/deploy-state   {deploying, boot}: what every open tab checks (apps_script/modules/deploy_pause.js).
                          `boot` changes each time the server starts, so a tab can tell "the new
                          version is up" from "the deploy stopped before the restart".
                          Public (server._is_public): every open tab polls it, and behind the login
                          gate each poll would count as user activity. It says nothing but this.
  write RPCs              refused with 503 while the flag is up (web and connector), so nothing is
                          saved into a tree that is being replaced. Reads keep working.

A stuck flag cannot lock anyone out: the flag carries its own expiry (20 min by default), and a
flag older than an hour is ignored whatever it says.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

DEFAULT_TTL = 20 * 60          # deploy.sh writes its own `until`; this is for a flag without one
MAX_AGE = 60 * 60              # never honour a flag older than this, whatever it says
BOOT = uuid.uuid4().hex[:12]   # one per server process
RPC_PATHS = ("/api/rpc", "/api/agent/rpc")
ALSO_OK = {"getDeployStatus"}  # the Deploy page keeps showing its log while a deploy runs
REFUSAL = ("The CRM is updating, so this change was not saved. "
           "Try again in a minute, once the update is done.")


def flag_path() -> Path:
    """The flag beside this tree: /opt/avanti-crm → /opt/avanti-crm.deploying."""
    if os.environ.get("AVANTI_DEPLOY_FLAG"):
        return Path(os.environ["AVANTI_DEPLOY_FLAG"])
    here = Path(__file__).resolve().parent
    return here.with_name(here.name + ".deploying")


def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def state(now: float | None = None) -> dict:
    """{"deploying": bool, ...}. A flag that can't be parsed still pauses, for DEFAULT_TTL
    from when it was written: better a short pause than writes during a deploy."""
    p = flag_path()
    try:
        mtime = p.stat().st_mtime
    except FileNotFoundError:
        return {"deploying": False}
    now = time.time() if now is None else now
    try:
        d = json.loads(p.read_text())
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError) as e:
        print(f"[deploy-pause] unreadable flag {p} ({type(e).__name__}: {e}); pausing from its mtime", flush=True)
        d = {}
    since = _num(d.get("since")) or mtime
    until = min(_num(d.get("until")) or since + DEFAULT_TTL, since + MAX_AGE, mtime + MAX_AGE)
    if now >= until:
        return {"deploying": False, "expired": True}
    return {"deploying": True, "since": int(since), "until": int(until)}


def active() -> bool:
    return state()["deploying"]


def allowed(method) -> bool:
    """While paused: reads only (server._READ_OK, the same list a viewer may call)."""
    import server  # late: server imports this module
    return isinstance(method, str) and (method in server._READ_OK or method in ALSO_OK)


class PauseWrites:
    """ASGI middleware: while the flag is up, a write RPC gets 503 before it runs. Off the flag
    it passes every request through untouched (one stat per POST to the two RPC paths)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or scope.get("method") != "POST"
                or scope.get("path") not in RPC_PATHS or not active()):
            return await self.app(scope, receive, send)
        chunks, more = [], True
        while more:
            msg = await receive()
            if msg["type"] == "http.disconnect":
                return
            chunks.append(msg.get("body", b""))
            more = msg.get("more_body", False)
        body = b"".join(chunks)
        try:
            method = json.loads(body or b"{}").get("method")
        except (ValueError, AttributeError):
            method = None   # malformed: let the route answer it as it always does
        if method is not None and not allowed(method):
            from fastapi.responses import JSONResponse
            resp = JSONResponse({"error": REFUSAL, "updating": True}, status_code=503,
                                headers={"Retry-After": "30", "Cache-Control": "no-store"})
            return await resp(scope, receive, send)
        replayed = False

        async def replay():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()
        return await self.app(scope, replay, send)


def install(app) -> None:
    """Mount /api/deploy-state and the write pause (server.py, beside giving.install)."""
    from fastapi.responses import JSONResponse

    @app.get("/api/deploy-state")
    def deploy_state():
        return JSONResponse({**state(), "boot": BOOT}, headers={"Cache-Control": "no-store"})

    app.add_middleware(PauseWrites)   # inside the login gate: only signed-in requests reach it
