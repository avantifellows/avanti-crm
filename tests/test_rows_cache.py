"""webdb.rows() caches whole-table reads, and every kind of change invalidates the cache.

The cache exists because full-table reads were most of the cost of the Giving page on prod
(getDashboard: 912 of 1,057 ms in rows(), 21 Nov 2026). What makes it safe is that it keys on
SQLite's own change counter, so these tests write through every path a change can arrive by:
webdb's own write helpers, a raw connection (a cron process), a second thread, a new table,
and a different database file swapped onto the same path.
"""
import shutil
import sqlite3
import threading

import pytest


@pytest.fixture
def db(tmp_path, monkeypatch):
    import webdb
    path = tmp_path / "c.sqlite"
    c = sqlite3.connect(path)
    c.execute("PRAGMA journal_mode=WAL")
    c.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
    c.executemany("INSERT INTO t VALUES (?, ?)", [("1", "a"), ("2", "b")])
    c.commit()
    c.close()
    monkeypatch.setattr(webdb, "DB_PATH", str(path))
    webdb.rows_cache_clear()
    yield path
    webdb.rows_cache_clear()


def _names(rows):
    return sorted(r["name"] for r in rows)


def test_second_read_is_served_from_cache(db, monkeypatch):
    import webdb
    assert _names(webdb.rows("t")) == ["a", "b"]
    opened = []
    real = webdb._conn

    def spy():
        opened.append(1)
        return real()

    monkeypatch.setattr(webdb, "_conn", spy)
    assert _names(webdb.rows("t")) == ["a", "b"]
    assert not opened, "an unchanged table must not be re-read"


def test_callers_get_copies(db):
    import webdb
    first = webdb.rows("t")
    first[0]["name"] = "MUTATED"
    first.append({"id": "x", "name": "junk"})
    assert _names(webdb.rows("t")) == ["a", "b"]


def test_webdb_write_invalidates(db):
    import webdb
    webdb.rows("t")
    webdb.update_fields("t", "id", "1", {"name": "z"})
    assert _names(webdb.rows("t")) == ["b", "z"]


def test_raw_connection_write_invalidates(db):
    import webdb
    webdb.rows("t")
    c = sqlite3.connect(db)      # what a cron process does
    c.execute("INSERT INTO t VALUES ('3', 'c')")
    c.commit()
    c.close()
    assert _names(webdb.rows("t")) == ["a", "b", "c"]


def test_write_from_another_thread_invalidates(db):
    import webdb
    webdb.rows("t")
    th = threading.Thread(target=lambda: webdb.update_fields("t", "id", "2", {"name": "y"}))
    th.start()
    th.join()
    assert _names(webdb.rows("t")) == ["a", "y"]


def test_read_on_another_thread_sees_main_thread_write(db):
    import webdb
    out = {}
    th = threading.Thread(target=lambda: out.setdefault("before", webdb.rows("t")))
    th.start()
    th.join()
    webdb.update_fields("t", "id", "1", {"name": "q"})
    th = threading.Thread(target=lambda: out.setdefault("after", webdb.rows("t")))
    th.start()
    th.join()
    assert _names(out["after"]) == ["b", "q"]


def test_new_table_is_seen_by_has_table(db):
    import webdb
    assert webdb.rows("u") == []
    assert webdb.has_table("u") is False
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE u (id TEXT)")
    c.execute("INSERT INTO u VALUES ('k')")
    c.commit()
    c.close()
    assert webdb.has_table("u") is True
    assert webdb.rows("u") == [{"id": "k"}]


def test_file_swapped_onto_path_is_not_served_stale(db, tmp_path):
    import webdb
    webdb.rows("t")
    other = tmp_path / "other.sqlite"
    c = sqlite3.connect(other)
    c.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
    c.execute("INSERT INTO t VALUES ('9', 'restored')")
    c.commit()
    c.close()
    for side in ("-wal", "-shm"):
        p = db.with_name(db.name + side)
        if p.exists():
            p.unlink()
    db.unlink()
    shutil.copyfile(other, db)   # a restore: a new file at the same path
    assert _names(webdb.rows("t")) == ["restored"]


def test_switching_db_path_does_not_leak_rows(db, tmp_path, monkeypatch):
    import webdb
    webdb.rows("t")
    second = tmp_path / "second.sqlite"
    c = sqlite3.connect(second)
    c.execute("CREATE TABLE t (id TEXT PRIMARY KEY, name TEXT)")
    c.execute("INSERT INTO t VALUES ('5', 'second')")
    c.commit()
    c.close()
    monkeypatch.setattr(webdb, "DB_PATH", str(second))
    assert _names(webdb.rows("t")) == ["second"]


def test_where_reads_are_never_cached(db):
    import webdb
    assert _names(webdb.rows("t", "id=?", ("1",))) == ["a"]
    webdb.update_fields("t", "id", "1", {"name": "w"})
    assert _names(webdb.rows("t", "id=?", ("1",))) == ["w"]


def test_big_tables_are_not_cached(db, monkeypatch):
    import webdb
    monkeypatch.setattr(webdb, "_ROWS_CACHE_MAX_ROWS", 1)
    webdb.rows("t")
    assert (webdb.DB_PATH, "t") not in webdb._ROWS_CACHE
