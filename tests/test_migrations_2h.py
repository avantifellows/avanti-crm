"""PR-2H — migration atomicity + column drift.

Builds a DB from an *older* schema snapshot (accounts predating domain/board_poc,
target_gifts on the old account_id PK) and asserts ensure_schema() brings it
forward: the missing columns get added, the as_vg→board_poc fold preserves data,
and the target_gifts rebuild is complete (rows preserved, no stranded temp table).
"""
import os
import sqlite3
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402


def _old_db(path):
    """A pre-migration DB: accounts without domain/board_poc (but with legacy as_vg),
    and target_gifts on the old account_id primary key (no target_id)."""
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE accounts (account_id TEXT PRIMARY KEY, account_name TEXT, "
              "type TEXT, fr_poc TEXT, as_vg TEXT, created_by TEXT, created_at TEXT)")
    c.execute("INSERT INTO accounts VALUES ('ACC-1','Acme Trust','Foundation','AS','VG','seed','2024-01-01')")
    c.execute("CREATE TABLE target_gifts (account_id TEXT PRIMARY KEY, contact_id TEXT, "
              "amount REAL, currency TEXT, entity TEXT, expected_date TEXT, basis_date TEXT, "
              "basis_amount REAL, status TEXT, owner TEXT, manual TEXT, updated_by TEXT, updated_at TEXT)")
    c.execute("INSERT INTO target_gifts (account_id, entity, amount, currency) "
              "VALUES ('ACC-1','AF India',100,'INR')")
    c.execute("INSERT INTO target_gifts (account_id, entity, amount, currency) "
              "VALUES ('ACC-2','AF USA',200,'USD')")
    c.commit()
    c.close()


@pytest.fixture
def olddb(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    _old_db(p)
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _cols(path, table):
    c = sqlite3.connect(path)
    try:
        return {r[1] for r in c.execute(f'PRAGMA table_info("{table}")').fetchall()}
    finally:
        c.close()


def test_missing_columns_added(olddb):
    cols = _cols(olddb, "accounts")
    assert "domain" in cols and "board_poc" in cols
    # as_vg value folded into board_poc (rename/fold in _migrate_board_poc)
    assert webdb.one("accounts", "account_id", "ACC-1")["board_poc"] == "VG"


def test_account_save_works_after_migration(olddb):
    webdb.insert("accounts", {"account_id": "ACC-NEW", "account_name": "New Co",
                              "type": "Foundation", "domain": "new.org", "board_poc": "AS",
                              "created_by": "t", "created_at": webdb.now_iso()})
    r = webdb.one("accounts", "account_id", "ACC-NEW")
    assert r["domain"] == "new.org" and r["board_poc"] == "AS"


def test_target_gifts_rebuilt_completely(olddb):
    cols = _cols(olddb, "target_gifts")
    assert "target_id" in cols
    rows = {r["target_id"]: r for r in webdb.rows("target_gifts")}
    # both old rows preserved, target_id = account_id:entity
    assert "ACC-1:AF India" in rows and "ACC-2:AF USA" in rows
    assert rows["ACC-1:AF India"]["amount"] == 100
    # the temporary rename target must not survive the rebuild
    c = sqlite3.connect(olddb)
    try:
        left = c.execute("SELECT name FROM sqlite_master WHERE name='_target_gifts_old'").fetchone()
    finally:
        c.close()
    assert left is None
