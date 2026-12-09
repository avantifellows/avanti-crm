"""Where does a slow page spend its time, on prod's own data?

`profileRpc` runs one READ RPC under cProfile and returns the wall time plus the hottest
functions. It exists because a page that loads in a second on a laptop snapshot took 11-18 s
(and Giving, minutes) on prod in Nov 2026, and prod's data can't be copied off the VM to
profile: the answer has to be measured where the data lives.

Admin-only, and limited to the RPCs that are already readable by anyone signed in
(server._READ_OK) plus a few editor-only list views, so profiling can never run a write.
`timed` is the per-call wrapper run_rpc uses to log every call slower than SLOW_MS.
"""
from __future__ import annotations

import cProfile
import io
import pstats
import sys
import time

SLOW_MS = 2000
# Editor-only list views that write nothing; safe to profile alongside server._READ_OK.
_EXTRA_READS = {"listReceiptQueue", "getReceiptEmailCheck"}


def timed(method: str, user: str, fn, *args):
    """Call fn; log `[slow-rpc] method=… ms=…` to stderr when it takes longer than SLOW_MS."""
    t0 = time.perf_counter()
    try:
        return fn(user, *args)
    finally:
        ms = (time.perf_counter() - t0) * 1000
        if ms >= SLOW_MS:
            print(f"[slow-rpc] method={method} ms={ms:.0f} user={user}", file=sys.stderr, flush=True)


def profileRpc(user, method, args=None, top=40):
    """{ms, top: [...cumulative-time lines]} for one read RPC run under cProfile."""
    import server
    if not server._is_admin(user):
        raise PermissionError("Only an admin can profile an RPC")
    if method not in server._READ_OK and method not in _EXTRA_READS:
        raise ValueError(f"{method} is not a read-only RPC; only reads can be profiled")
    fn = server.RPC.get(method)
    if not fn:
        raise ValueError(f"unknown method: {method}")
    prof = cProfile.Profile()
    t0 = time.perf_counter()
    prof.enable()
    try:
        fn(user, *(args or []))
    finally:
        prof.disable()
    ms = (time.perf_counter() - t0) * 1000
    buf = io.StringIO()
    st = pstats.Stats(prof, stream=buf)
    st.sort_stats("cumulative").print_stats(int(top or 40))
    lines = [ln.rstrip() for ln in buf.getvalue().splitlines() if ln.strip()]
    # pstats prints a header then the table; keep the table rows, trimmed of absolute paths.
    start = next((i for i, ln in enumerate(lines) if ln.lstrip().startswith("ncalls")), 0)
    table = [ln.replace("/opt/avanti-crm/", "").replace(sys.prefix, "<venv>") for ln in lines[start:]]
    return {"method": method, "ms": round(ms), "top": table}
