"""The global task list (getTodos with no account), built once and shared by every caller.

Why (measured on staging, 21 Dec 2026, same data and VM as prod): getTodos takes ~0.35 s with
the row cache warm and ~0.8 s cold, but the Tasks page took 2-3.5 s on prod. Prod's
`[slow-rpc]` log shows why: the slow getTodos calls land in the same second as a Giving load,
whose getNeedsCounts builds the whole list again, with getDashboard beside them. Those threads
share one GIL, so each runs about as slowly as all of them together: on staging, the four RPCs
together after a write took 3.1-3.6 s each. Any write (a save, a cron step, the five-minute
last-seen bump) empties the row cache, so on prod the cold case is the usual one.

The list is the same for every user (getTodos ignores `user` unless an account is given), so it
is built once per change to its inputs: concurrent callers wait for the one build in progress
instead of each starting their own, and later callers reuse it until something changes.

When does a stored list go stale? Its key covers every input getTodos reads (a test opens the
files it touches and checks each is in here):
  - the SQLite database: webdb._db_stamp(), SQLite's own change counter, as the row cache uses.
    On the VM the derived tables live in that same file (AVANTI_DATASTORE=sqlite);
  - every parquet in datastore.TABLES_DIR (the canonical overlays and, under the parquet
    backend, the derived tables), plus open_questions.PATH and channel_links.PATH;
  - today's date, since overdue / near-term / "Nd late" are worked out against it.
TTL_S caps how long one list is reused even when nothing above changed (a meeting's prep window
opening at a time of day, say).
"""
from __future__ import annotations

import datetime
import os
import threading
import time

TTL_S = 60

# RLock: a build that ever reached getTodos again on the same thread must not deadlock.
_lock = threading.RLock()
_held = None   # (key, built at (monotonic), items)


def clear() -> None:
    """Forget the stored list (tests; or after an out-of-band change to an input)."""
    global _held
    with _lock:
        _held = None


def _sig(path) -> tuple | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def _key():
    """A value that changes whenever the global task list may have; None = don't cache."""
    import channel_links
    import datastore
    import open_questions
    import webdb
    stamp = webdb._db_stamp()
    if stamp is None:
        return None
    if (datastore._backend() == "sqlite"
            and os.path.abspath(datastore._sqlite_path()) != os.path.abspath(webdb.DB_PATH)):
        return None   # derived tables in a second database, whose changes this key cannot see
    try:
        with os.scandir(datastore.TABLES_DIR) as it:
            files = sorted((e.name, *(_sig(e.path) or ())) for e in it if e.name.endswith(".parquet"))
    except OSError:
        return None
    return (stamp, tuple(files), _sig(open_questions.PATH), _sig(channel_links.PATH),
            datetime.date.today().isoformat())


def items(build) -> list[dict]:
    """build() -> the global task list, or the stored one if none of its inputs has changed.
    Callers get fresh dicts, so one that edits a row cannot change the stored list."""
    global _held
    if _key() is None:
        return build()
    with _lock:   # single flight: a caller arriving mid-build waits for it, then reuses it
        key = _key()   # taken again, and BEFORE the build: a write during it makes the next call miss
        held = _held
        if held and key is not None and held[0] == key and time.monotonic() - held[1] < TTL_S:
            out = held[2]
        else:
            out = build()
            _held = (key, time.monotonic(), out) if key is not None else None
    return [dict(t) for t in out]
