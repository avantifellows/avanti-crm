"""gcs_sync.pull/push skip a file whose MD5 already matches the bucket's copy.

The nightly pull (147 s) and push (119 s) moved every file every night although most were
unchanged (job_runs, 22 Nov 2026). The comparison uses the MD5 GCS returns in its listing.
"""
import base64
import hashlib
import os

import gcs_sync


def _md5(b: bytes) -> str:
    return base64.b64encode(hashlib.md5(b).digest()).decode()


class _Blob:
    def __init__(self, store, name):
        self.store, self.name = store, name

    @property
    def md5_hash(self):
        return _md5(self.store[self.name]) if self.name in self.store else None

    def download_to_filename(self, dest):
        self.store.setdefault("_downloads", []).append(self.name)
        with open(dest, "wb") as f:
            f.write(self.store[self.name])

    def upload_from_filename(self, src):
        self.store.setdefault("_uploads", []).append(self.name)
        with open(src, "rb") as f:
            self.store[self.name] = f.read()


class _Bucket:
    def __init__(self, store):
        self.store = store

    def list_blobs(self, prefix):
        return [_Blob(self.store, k) for k in sorted(self.store) if k.startswith(prefix)]

    def blob(self, name):
        return _Blob(self.store, name)

    def get_blob(self, name):
        return _Blob(self.store, name) if name in self.store else None


class _Client:
    def __init__(self, store):
        self.store = store

    def bucket(self, name):
        return _Bucket(self.store)


def _setup(tmp_path, monkeypatch, store):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(gcs_sync, "BUCKET", "b")
    monkeypatch.setattr(gcs_sync, "SYNC_DIRS", ["data"])
    monkeypatch.setattr(gcs_sync, "SYNC_FILES", [])
    monkeypatch.setattr(gcs_sync, "_read_only", lambda: False)
    monkeypatch.setattr(gcs_sync, "_client", lambda: _Client(store))


def test_push_uploads_only_changed_files(tmp_path, monkeypatch):
    store = {"data/same.parquet": b"same", "data/old.parquet": b"old"}
    _setup(tmp_path, monkeypatch, store)
    os.makedirs("data")
    for n, b in (("same", b"same"), ("old", b"new"), ("fresh", b"fresh")):
        (tmp_path / "data" / f"{n}.parquet").write_bytes(b)
    gcs_sync.push()
    assert sorted(store["_uploads"]) == ["data/fresh.parquet", "data/old.parquet"]
    assert store["data/old.parquet"] == b"new"


def test_pull_downloads_only_changed_files(tmp_path, monkeypatch):
    store = {"data/same.parquet": b"same", "data/changed.parquet": b"v2", "data/missing.parquet": b"m"}
    _setup(tmp_path, monkeypatch, store)
    os.makedirs("data")
    (tmp_path / "data" / "same.parquet").write_bytes(b"same")
    (tmp_path / "data" / "changed.parquet").write_bytes(b"v1")
    gcs_sync.pull()
    assert sorted(store["_downloads"]) == ["data/changed.parquet", "data/missing.parquet"]
    assert (tmp_path / "data" / "changed.parquet").read_bytes() == b"v2"


def test_pull_skips_retired_prefixes(tmp_path, monkeypatch):
    store = {"data/snapshots/gmail/2026-04-20.parquet": b"old", "data/x.parquet": b"x"}
    _setup(tmp_path, monkeypatch, store)
    gcs_sync.pull()
    assert store["_downloads"] == ["data/x.parquet"]
