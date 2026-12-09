"""PR-1C — _overlay_map memoized on the parquet (mtime, size).

Repeated canonical reads must not re-parse the overlay parquet; a refresh that
rewrites the file (new size/mtime) must invalidate the cache.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402
import datastore  # noqa: E402
import server  # noqa: E402


@pytest.fixture
def tables_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    server._overlay_cache.clear()
    return tmp_path


def _write_accounts(tables_dir, rows):
    pd.DataFrame(rows).to_parquet(tables_dir / "accounts.parquet", index=False)


def _count_reads(monkeypatch):
    calls = {"n": 0}
    real = pd.read_parquet
    def counted(*a, **k):
        calls["n"] += 1
        return real(*a, **k)
    monkeypatch.setattr(server.pd, "read_parquet", counted)
    return calls


def test_repeated_reads_parse_once(tables_dir, monkeypatch):
    _write_accounts(tables_dir, [{"account_id": "ACC-1", "legal_name": "hi", "domain": "x.org"}])
    calls = _count_reads(monkeypatch)
    m1 = server._overlay_map("accounts")
    m2 = server._overlay_map("accounts")
    assert calls["n"] == 1                      # second call served from cache
    assert m1 is m2                             # same cached object
    assert m1["ACC-1"]["legal_name"] == "hi" and m1["ACC-1"]["domain"] == "x.org"


def test_file_change_invalidates(tables_dir, monkeypatch):
    _write_accounts(tables_dir, [{"account_id": "ACC-1", "legal_name": "old", "domain": "x.org"}])
    calls = _count_reads(monkeypatch)
    assert server._overlay_map("accounts")["ACC-1"]["legal_name"] == "old"
    # pipeline refresh rewrites the parquet (row added → size changes)
    _write_accounts(tables_dir, [{"account_id": "ACC-1", "legal_name": "new", "domain": "x.org"},
                                 {"account_id": "ACC-2", "legal_name": "two", "domain": "y.org"}])
    m = server._overlay_map("accounts")
    assert calls["n"] == 2                      # re-parsed after the change
    assert m["ACC-1"]["legal_name"] == "new" and "ACC-2" in m


def test_missing_parquet_returns_empty(tables_dir):
    assert server._overlay_map("accounts") == {}
