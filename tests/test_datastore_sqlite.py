"""Tests for the datastore SQLite backend + export mirror.

Parquet stays the default backend (prod untouched); these lock in that the
sqlite backend round-trips and that export_sqlite() builds a queryable mirror.
"""

import sqlite3
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import datastore


def _df():
    return pd.DataFrame({"id": [1, 2], "name": ["a", "b"]})


def test_parquet_is_default(tmp_path, monkeypatch):
    monkeypatch.delenv("AVANTI_DATASTORE", raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    assert datastore._backend() == "parquet"
    datastore.write(_df(), "accounts")
    assert (tmp_path / "accounts.parquet").exists()
    assert datastore.exists("accounts") and not datastore.exists("missing")
    assert list(datastore.read("accounts")["name"]) == ["a", "b"]


def test_sqlite_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(tmp_path / "crm.sqlite"))
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    assert datastore._backend() == "sqlite"
    assert datastore.exists("grants") is False
    datastore.write(_df(), "grants")
    assert datastore.exists("grants") is True
    assert list(datastore.read("grants")["id"]) == [1, 2]
    # write replaces the table
    datastore.write(pd.DataFrame({"id": [9], "name": ["z"]}), "grants")
    assert list(datastore.read("grants")["id"]) == [9]


def test_write_refuses_canonical_clobber(tmp_path, monkeypatch):
    """H1 guard: replace-writing a human-owned table over the live canonical DB is
    refused (it would drop archived/notes/kb rows). Derived tables and force=True
    are allowed; a non-canonical sqlite path is unaffected."""
    canonical = tmp_path / "crm.sqlite"
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(canonical))
    monkeypatch.setenv("AVANTI_CANONICAL_PATH", str(canonical))
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)

    # human-owned table over the live canonical path → refused
    import pytest
    with pytest.raises(RuntimeError, match="human-owned"):
        datastore.write(_df(), "accounts")
    assert datastore.exists("accounts") is False

    # a genuinely-derived table is fine even at the canonical path. `activity`, not the
    # retired `todos` this used to name — that one is in webdb._RETIRED_TABLES now and a
    # retired table is a poor exemplar of a live derived one.
    datastore.write(_df(), "activity")
    assert datastore.exists("activity") is True

    # force=True is the explicit escape hatch
    datastore.write(_df(), "accounts", force=True)
    assert datastore.exists("accounts") is True


def test_write_canonical_ok_on_noncanonical_path(tmp_path, monkeypatch):
    """The guard only fires when the sqlite path IS the canonical DB — a throwaway
    sqlite path (tests, /tmp mirrors) writes canonical tables freely."""
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(tmp_path / "scratch.sqlite"))
    monkeypatch.setenv("AVANTI_CANONICAL_PATH", str(tmp_path / "crm.sqlite"))
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    datastore.write(_df(), "accounts")
    assert list(datastore.read("accounts")["id"]) == [1, 2]


def test_export_sqlite_mirror(tmp_path, monkeypatch):
    monkeypatch.delenv("AVANTI_DATASTORE", raising=False)  # parquet source
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    datastore.write(_df(), "accounts")
    datastore.write(_df().head(1), "contacts")
    dest = tmp_path / "out.sqlite"
    counts = datastore.export_sqlite(str(dest))
    assert counts == {"accounts": 2, "contacts": 1}
    with sqlite3.connect(str(dest)) as c:
        tabs = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = c.execute("SELECT COUNT(*) FROM accounts").fetchone()[0]
    assert {"accounts", "contacts"} <= tabs
    assert rows == 2
