"""Restore points before merges: one per batch, and only the newest few kept.

Every merge RPC wrote a full ~62 MB copy of the live DB to `/data/crm.premerge-<ts>.sqlite`
and nothing ever removed one — deploy.sh rotates `crm.pre-*.sqlite`, which `crm.premerge-*`
does not match. A batch of 32 duplicate merges on 2026-10-26 added ~2 GB to a 20 GB disk.
"""
import os
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

import db_backup

T0 = datetime(2026, 10, 26, 9, 0, 0, tzinfo=timezone.utc)


@pytest.fixture
def db(tmp_path):
    path = str(tmp_path / "crm.sqlite")
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE t (x)")
        c.execute("INSERT INTO t VALUES (1)")
    return path


def _backups(db, prefix="crm.premerge-"):
    return sorted(f for f in os.listdir(os.path.dirname(db)) if f.startswith(prefix))


def test_backup_is_a_readable_copy(db):
    bk = db_backup.backup(db, "merge", now=T0)
    assert os.path.basename(bk) == "crm.premerge-20261026-090000.sqlite"
    assert sqlite3.connect(bk).execute("SELECT x FROM t").fetchall() == [(1,)]


def test_a_batch_of_merges_shares_one_restore_point(db):
    first = db_backup.backup(db, "merge", now=T0)
    for mins in (1, 5, 14):
        assert db_backup.backup(db, "merge", now=T0 + timedelta(minutes=mins)) == first
    assert _backups(db) == ["crm.premerge-20261026-090000.sqlite"]


def test_a_new_backup_once_the_last_is_stale(db):
    db_backup.backup(db, "merge", now=T0)
    later = db_backup.backup(db, "merge", now=T0 + timedelta(minutes=16))
    assert os.path.basename(later) == "crm.premerge-20261026-091600.sqlite"
    assert len(_backups(db)) == 2


def test_another_tag_is_not_reused(db):
    db_backup.backup(db, "merge", now=T0)
    other = db_backup.backup(db, "locgeo", now=T0 + timedelta(minutes=1))
    assert os.path.basename(other) == "crm.prelocgeo-20261026-090100.sqlite"


def test_only_the_newest_five_are_kept(db):
    for h in range(8):
        db_backup.backup(db, "merge", now=T0 + timedelta(hours=h))
    assert _backups(db) == [f"crm.premerge-20261026-{9 + h:02d}0000.sqlite" for h in range(3, 8)]


def test_prune_leaves_other_files_alone(db, tmp_path):
    keep = ["crm.pre-deploy-20260101-000000.sqlite",        # deploy.sh rotates these itself
            "crm.premerge-x-20260101-000000.sqlite",        # a different tag sharing the prefix
            "crm.staging.premerge-20260101-000000.sqlite"]  # staging's, which shares /data
    for name in keep:
        (tmp_path / name).write_text("")
    for h in range(7):
        db_backup.backup(db, "merge", now=T0 + timedelta(hours=h))
    left = set(os.listdir(tmp_path))
    assert set(keep) <= left
    assert len(_backups(db, "crm.premerge-2")) == 5


def test_staging_never_reuses_a_prod_backup(db, tmp_path):
    staging = str(tmp_path / "crm.staging.sqlite")
    with sqlite3.connect(staging) as c:
        c.execute("CREATE TABLE t (x)")
    db_backup.backup(db, "merge", now=T0)
    bk = db_backup.backup(staging, "merge", now=T0 + timedelta(minutes=1))
    assert os.path.basename(bk) == "crm.staging.premerge-20261026-090100.sqlite"


def test_a_failed_copy_leaves_nothing_to_reuse(db, monkeypatch):
    real = sqlite3.connect

    class Boom:
        def __init__(self, path):
            self.c = real(path)

        def backup(self, dest):
            raise sqlite3.OperationalError("disk full")

        def close(self):
            self.c.close()

    monkeypatch.setattr(db_backup.sqlite3, "connect",
                        lambda p: Boom(p) if p == db else real(p))
    with pytest.raises(sqlite3.OperationalError):
        db_backup.backup(db, "merge", now=T0)
    assert _backups(db) == []


def test_merge_rpcs_go_through_the_debounced_backup(db, monkeypatch):
    import server
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", db)
    a = server._backup_db("merge")
    b = server._backup_db("merge")
    assert a == b and len(_backups(db)) == 1
