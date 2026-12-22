"""PR-2H — migration atomicity + column drift.

Builds a DB from an *older* schema snapshot (accounts predating domain/board_poc) and asserts
ensure_schema() brings it forward: the missing columns get added and the as_vg→board_poc fold
preserves data. The retired target_gifts table is left as it was.
"""
import os
import sqlite3
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

import datastore  # noqa: E402
import webdb  # noqa: E402


def _old_db(path):
    """A pre-migration DB: accounts without domain/board_poc (but with legacy as_vg),
    and the retired target_gifts table still holding a row."""
    c = sqlite3.connect(path)
    c.execute("CREATE TABLE accounts (account_id TEXT PRIMARY KEY, account_name TEXT, "
              "type TEXT, fr_poc TEXT, as_vg TEXT, created_by TEXT, created_at TEXT)")
    c.execute("INSERT INTO accounts VALUES ('ACC-1','Acme Trust','Foundation','AS','VG','seed','2024-01-01')")
    c.execute("CREATE TABLE target_gifts (account_id TEXT PRIMARY KEY, contact_id TEXT, "
              "amount REAL, currency TEXT, entity TEXT, expected_date TEXT, basis_date TEXT, "
              "basis_amount REAL, status TEXT, owner TEXT, manual TEXT, updated_by TEXT, updated_at TEXT)")
    c.execute("INSERT INTO target_gifts (account_id, entity, amount, currency) "
              "VALUES ('ACC-1','AF India',100,'INR')")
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


def test_retired_asks_are_kept_but_never_recreated(olddb, tmp_path, monkeypatch):
    """target_gifts (retired Dec 2026): a database that has it keeps its rows; one that does not
    never gets it back, from the schema or from an old parquet copy."""
    rows = webdb.rows("target_gifts")
    assert [r["amount"] for r in rows] == [100]
    assert "target_gifts" not in webdb.HUMAN_DDL and "target_gifts" not in webdb._COLUMN_MIGRATIONS
    pd.DataFrame([{"account_id": "ACC-1", "amount": 5}]).to_parquet(tmp_path / "target_gifts.parquet")
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    fresh = sqlite3.connect(":memory:")
    assert webdb._import_derived(fresh) == {}
