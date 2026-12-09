"""Regression: webdb._conn() must not leak file descriptors.

`with sqlite3.connect(...) as c` commits/rolls back but does NOT close the
connection, so every `with _conn() as c:` used to leak the connection's db +
WAL (-wal/-shm) handles until GC. Across a long-lived process making thousands
of calls (this suite; a busy server) the fds piled up and hit the OS per-process
limit ("Too many open files"). _conn() is now a closing context manager; this
test pins that a burst of calls keeps the open-fd count flat.
"""
import os
import sqlite3

import pytest


def _open_fds():
    """Count this process's open fds via /dev/fd (Linux + macOS). Skip elsewhere."""
    try:
        return len(os.listdir("/dev/fd"))
    except (FileNotFoundError, NotImplementedError):
        pytest.skip("/dev/fd not available on this platform")


def test_conn_does_not_leak_fds(tmp_path, monkeypatch):
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)

    webdb.ensure_schema()
    webdb.insert("accounts", {"account_id": "A1", "account_name": "n1", "type": "Foundation",
                              "created_by": "t", "created_at": webdb.now_iso()})

    baseline = _open_fds()
    for _ in range(300):
        webdb.rows("accounts")
        webdb.one("accounts", "account_id", "A1")
    growth = _open_fds() - baseline
    # Pre-fix this grew by ~4 per call (~2400 for 600 calls). Allow a tiny slack
    # for interpreter bookkeeping; anything above a handful means a real leak.
    assert growth <= 5, f"fd leak: +{growth} fds over 600 _conn() calls"


def test_conn_closes_and_commits(tmp_path, monkeypatch):
    """The context manager still commits on success (write is durable) and closes."""
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    webdb.ensure_schema()
    webdb.insert("accounts", {"account_id": "A2", "account_name": "keep", "type": "Foundation",
                              "created_by": "t", "created_at": webdb.now_iso()})

    # Re-open independently: the insert must have been committed, not lost on close.
    raw = sqlite3.connect(db)
    try:
        got = raw.execute("SELECT account_name FROM accounts WHERE account_id='A2'").fetchone()
    finally:
        raw.close()
    assert got and got[0] == "keep"
