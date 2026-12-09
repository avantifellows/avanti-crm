"""PR-5A — comms thumbnails cached in GCS instead of the SQLite BLOB.

comms_thumb_bytes lookup order: legacy DB blob → GCS → Drive(fetch+resize+store).
New thumbs go to GCS (blob NULL) when GCS is writable, else fall back to a DB blob.
The backfill endpoint moves existing blobs to GCS and NULLs them.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import gcs_sync  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


@pytest.fixture(autouse=True)
def _no_pil(monkeypatch):
    # identity resize so tests need neither PIL nor real image bytes
    monkeypatch.setattr(server, "_resize_jpeg", lambda raw, w: raw, raising=True)


def _fake_drive(raw: bytes):
    class _Exec:
        def execute(self):
            return raw
    class _Files:
        def get_media(self, **kw):
            return _Exec()
    class _Svc:
        def files(self):
            return _Files()
    return lambda: _Svc()


# --- lookup order ---------------------------------------------------------------
def test_legacy_blob_served_first(db, monkeypatch):
    webdb.insert("comms_photos", {"file_id": "FID0000001", "thumb": b"OLDBLOB",
                                  "fetched_at": webdb.now_iso()})
    # neither GCS nor Drive should be consulted
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda k: (_ for _ in ()).throw(AssertionError("GCS hit")))
    monkeypatch.setattr(server, "_drive_svc", _fake_drive(b"NOPE"))
    assert server.comms_thumb_bytes("FID0000001") == b"OLDBLOB"


def test_gcs_hit_when_no_blob(db, monkeypatch):
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda k: b"FROMGCS" if k == "comms-thumbs/FID0000002.jpg" else None)
    monkeypatch.setattr(server, "_drive_svc", _fake_drive(b"NOPE"))
    assert server.comms_thumb_bytes("FID0000002") == b"FROMGCS"


def test_miss_fetches_drive_and_stores_to_gcs(db, monkeypatch):
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda k: None)
    pushed = {}
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda k, d, ct="": pushed.setdefault(k, d) or True)
    monkeypatch.setattr(server, "_drive_svc", _fake_drive(b"RAWBYTES"))
    out = server.comms_thumb_bytes("FID0000003")
    assert out == b"RAWBYTES"
    assert pushed["comms-thumbs/FID0000003.jpg"] == b"RAWBYTES"
    # bookkeeping row exists with NULL blob (thumb lives in GCS, not the DB)
    row = webdb.one("comms_photos", "file_id", "FID0000003")
    assert row is not None and not row.get("thumb")


def test_miss_falls_back_to_db_blob_when_gcs_unwritable(db, monkeypatch):
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda k: None)
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda k, d, ct="": False)  # dev/staging
    monkeypatch.setattr(server, "_drive_svc", _fake_drive(b"RAWBYTES"))
    server.comms_thumb_bytes("FID0000004")
    row = webdb.one("comms_photos", "file_id", "FID0000004")
    assert bytes(row["thumb"]) == b"RAWBYTES"   # cached in the DB since GCS couldn't take it


# --- backfill endpoint ----------------------------------------------------------
def test_backfill_moves_blob_to_gcs_and_nulls_it(db, monkeypatch):
    for i in (1, 2):
        webdb.insert("comms_photos", {"file_id": f"FIDBACK000{i}", "thumb": b"BLOB%d" % i,
                                      "fetched_at": webdb.now_iso()})
    pushed = {}
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "test-bucket")
    monkeypatch.setattr(gcs_sync, "_read_only", lambda: False)
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda k, d, ct="": pushed.setdefault(k, d) or True)
    monkeypatch.setattr(server, "_admin_ok", lambda req: True)
    out = server.admin_migrate_comms_thumbs(object(), limit=300, vacuum=0)
    assert out["migrated"] == 2 and out["remaining"] == 0
    assert pushed["comms-thumbs/FIDBACK0001.jpg"] == b"BLOB1"
    for i in (1, 2):
        assert not webdb.one("comms_photos", "file_id", f"FIDBACK000{i}").get("thumb")


def test_migrate_route_bypasses_login_gate():
    # token-gated admin route must be exempt from the login redirect, like the
    # other pipeline-called /admin/* routes — else the gate 307s it to /login.
    assert server._is_public("/admin/migrate-comms-thumbs")


def test_backfill_refuses_without_writable_gcs(db, monkeypatch):
    monkeypatch.delenv("AVANTI_GCS_BUCKET", raising=False)
    monkeypatch.setattr(server, "_admin_ok", lambda req: True)
    out = server.admin_migrate_comms_thumbs(object(), limit=10)
    # returns a JSONResponse with a 400; assert it's not a success dict
    assert getattr(out, "status_code", None) == 400
