"""ensure_schema() runs its migrations once per database, not once per write.

Every write path calls it (`webdb.insert`, each `replace_*`, the donor-file tools), and its
body is the DDL plus ~77 migrations. On prod one pass costs ~3s and boot was making five —
about 15s of a 23s boot spent re-running the same migrations, with `deploy.sh` health-gating
`/healthz` on the far side, and the boot log printing each migration's summary five times.

The memo is the whole risk of this change, so these tests pin its edges:
  - a **new** database at a path never seen still gets a full run (every test fixture);
  - a **wiped or partial** database at a path already seen gets a full run, not a skip —
    tests/test_web_actions.py deletes the file between tests and relies on this;
  - `force=True` re-runs on demand;
  - the fast path really is fast (no migration work at all).
"""
from __future__ import annotations

import os
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import webdb  # noqa: E402


@pytest.fixture
def counted(tmp_path, monkeypatch):
    """A fresh DB path + a counter on the real migration body."""
    import datastore
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    monkeypatch.setattr(webdb, "_SCHEMA_READY", set(), raising=False)

    calls = {"n": 0}
    real = webdb._run_schema_and_migrations

    def counting():
        calls["n"] += 1
        return real()
    monkeypatch.setattr(webdb, "_run_schema_and_migrations", counting, raising=False)
    return db, calls


def test_the_migrations_run_once_however_often_it_is_called(counted):
    db, calls = counted
    for _ in range(6):
        webdb.ensure_schema()
    assert calls["n"] == 1


def test_a_write_after_the_first_call_does_not_re_migrate(counted):
    """The actual regression: replace_* calls ensure_schema, and boot makes several."""
    db, calls = counted
    webdb.ensure_schema()
    webdb.replace_cost_centre_budgets("2026-27", [{"cost_centre": "Tech", "annual_budget": "1"}])
    webdb.replace_budget_projection("2026-27", [{"cost_centre": "Tech", "grant_id": "G",
                                                 "amount_inr": 1}])
    webdb.replace_grant_allocations("2026-27", [{"grant_code": "G", "line_item": "L",
                                                 "measure": "Committed", "annual_inr": 1}])
    assert calls["n"] == 1


def test_a_different_database_gets_its_own_run(counted, tmp_path, monkeypatch):
    """Each test fixture points DB_PATH somewhere new — none may inherit another's memo."""
    db, calls = counted
    webdb.ensure_schema()
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "other.sqlite"), raising=False)
    webdb.ensure_schema()
    assert calls["n"] == 2


def test_a_wiped_database_at_a_known_path_is_rebuilt(counted):
    """tests/test_web_actions.py deletes the file and calls ensure_schema() again to
    exercise the changelog migration. A memo without the integrity probe would skip it and
    leave the suite on an unmigrated database."""
    db, calls = counted
    webdb.ensure_schema()
    for suffix in ("", "-wal", "-shm"):
        if os.path.exists(db + suffix):
            os.remove(db + suffix)
    webdb.ensure_schema()
    assert calls["n"] == 2
    with sqlite3.connect(db) as c:
        have = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not (set(webdb.HUMAN_DDL) - have)          # fully rebuilt


def test_a_partial_database_is_rebuilt(counted):
    """One dropped table is enough to distrust the memo."""
    db, calls = counted
    webdb.ensure_schema()
    with sqlite3.connect(db) as c:
        c.execute("DROP TABLE grants")
    webdb.ensure_schema()
    assert calls["n"] == 2
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='grants'"
                         ).fetchone()


def test_force_re_runs(counted):
    db, calls = counted
    webdb.ensure_schema()
    webdb.ensure_schema(force=True)
    assert calls["n"] == 2


def test_the_probe_survives_an_unopenable_database(counted, monkeypatch):
    """_schema_intact must answer False, not raise, or every write path inherits the crash."""
    db, calls = counted
    webdb.ensure_schema()

    def boom():
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(webdb, "_conn", boom, raising=False)
    assert webdb._schema_intact() is False
