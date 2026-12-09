"""The /comms-img handler must not run its network work on the event loop.

Regression test for the 2026-09-15 outage: `comms_img` was `async def` but called
`comms_thumb_bytes()` inline, and that function makes a GCS round trip on every cache
HIT (plus a Drive fetch and a resize on a miss). One person opening the Comms page fired
dozens of those, each freezing the single uvicorn loop for a whole round trip, so prod
stopped answering anything — Cloudflare 524s, /healthz timing out on localhost, the
Discord shard 17.9s behind — while load average sat at 0.21, because nothing was
CPU-bound and everything was waiting on a socket.

The test does not time the handler (wall-clock assertions are flaky on a loaded box). It
pins the structural property that was missing: while the handler is inside its fetch, the
event loop is still free to run other work.
"""
import asyncio
import threading

import server


class _Req:
    """Minimal stand-in for the Request the route reads: a logged-in session."""
    session = {"user": "tester@avantifellows.org"}


def test_comms_img_yields_the_event_loop(monkeypatch):
    entered = threading.Event()   # set from inside the (blocking) fetch
    release = threading.Event()   # set by the test to let the fetch return

    def blocking_fetch(file_id):
        entered.set()
        assert release.wait(5), "handler was never released"
        return b"\xff\xd8jpegbytes"

    monkeypatch.setattr(server, "comms_thumb_bytes", blocking_fetch)

    async def main():
        task = asyncio.create_task(server.comms_img("1AbCdEfGhIjKlMnOp", _Req(), w=400))
        # Give the handler its turn, then wait for it to be inside the blocking call.
        for _ in range(500):
            if entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert entered.is_set(), "handler never reached the fetch"

        # THE ASSERTION. The handler is blocked in its fetch right now. If that fetch were
        # running on the loop, no other coroutine could make progress and this would hang
        # until the timeout — which is exactly what took prod down.
        await asyncio.wait_for(asyncio.sleep(0), timeout=2)

        release.set()
        return await asyncio.wait_for(task, timeout=5)

    resp = asyncio.run(main())
    assert resp.status_code == 200
    assert resp.media_type == "image/jpeg"
    assert bytes(resp.body) == b"\xff\xd8jpegbytes"


def test_admin_refresh_yields_the_event_loop(monkeypatch):
    """The nightly cron hook was the same bug on a bigger payload.

    /admin/refresh ran a parquet pull from GCS, an import into SQLite, two HTTP pulls to
    the budget app and an instruction sweep — all inline on the loop. It happens at 03:00,
    so nobody watched the app stop answering while it ran.
    """
    entered = threading.Event()
    release = threading.Event()

    def blocking_refresh(*a, **k):
        entered.set()
        assert release.wait(5), "handler was never released"
        return {}

    monkeypatch.setattr(server, "_admin_ok", lambda req: True)
    monkeypatch.setattr(server.webdb, "refresh_derived", blocking_refresh)
    monkeypatch.setattr(server._budget_api, "nightly_refresh", lambda: {})
    monkeypatch.setattr(server, "process_instructions", lambda: {})
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "test-bucket")

    async def main():
        task = asyncio.create_task(server.admin_refresh(_Req()))
        for _ in range(500):
            if entered.is_set():
                break
            await asyncio.sleep(0.01)
        assert entered.is_set(), "handler never reached the refresh"
        await asyncio.wait_for(asyncio.sleep(0), timeout=2)   # loop must still be free
        release.set()
        return await asyncio.wait_for(task, timeout=5)

    out = asyncio.run(main())
    assert "refreshed" in out
