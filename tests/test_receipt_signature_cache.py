"""The signature is best-effort — so a bad fetch must fall back to the typed name, not poison it.

`download_to_filename` creates the file before it writes, so a failed download left a **0-byte**
file behind. The `except` caught the error and moved on, but the file now existed, so the fallback
below it never ran: `ImageReader` raised `UnidentifiedImageError` on the empty file and every
receipt after it failed — until somebody deleted the file by hand. It cost two debugging sessions
on 2026-08-11 (an expired local credential, then a 403).
"""
from __future__ import annotations

import os

import pytest

import receipts


@pytest.fixture(autouse=True)
def _fresh(monkeypatch, tmp_path):
    """Point the cache at a temp dir and reset the module-level memo between tests."""
    monkeypatch.setattr(receipts, "_SIG_CACHE", None, raising=False)
    monkeypatch.setattr(receipts, "_SIG_BLOB", "sig.png", raising=False)
    monkeypatch.setattr(receipts, "__file__", str(tmp_path / "receipts.py"), raising=False)
    monkeypatch.delenv("AVANTI_GCS_BUCKET", raising=False)
    yield tmp_path


def _local(tmp_path):
    return os.path.join(str(tmp_path), "sig.png")


class _DyingBlob:
    """Reproduces the real sequence: download_to_filename CREATES the file, then the request
    fails. That leftover is what poisoned the cache — mocking the client to raise before it ever
    touches the disk tests nothing."""

    def download_to_filename(self, path):
        open(path, "wb").close()                           # the 0 bytes that caused all this
        raise RuntimeError("403 The billing account for the owning project is disabled")


class _DyingClient:
    def __init__(self, *a, **k):
        pass

    def bucket(self, *a, **k):
        return self

    def blob(self, *a, **k):
        return _DyingBlob()


def test_a_failed_fetch_leaves_no_file_behind(monkeypatch, _fresh):
    """The actual bug: a 0-byte leftover that then looks like a valid cache."""
    import google.cloud.storage as gstorage
    monkeypatch.setattr(gstorage, "Client", _DyingClient)
    assert receipts._signature_reader() is None            # falls back to the typed name
    assert not os.path.exists(_local(_fresh)), "a failed fetch must not leave a cache file"
    assert not os.path.exists(_local(_fresh) + ".part")


def test_an_empty_file_already_on_disk_does_not_raise(monkeypatch, _fresh):
    """Someone else's leftover, or an older build's. It must read as 'no signature', not blow up
    every receipt."""
    open(_local(_fresh), "wb").close()                     # 0 bytes
    import google.cloud.storage as gstorage
    monkeypatch.setattr(gstorage, "Client", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no net")))
    assert receipts._signature_reader() is None


def test_a_corrupt_file_falls_back_instead_of_raising(monkeypatch, _fresh):
    """Not empty, but not an image either — the same fallback, not UnidentifiedImageError."""
    with open(_local(_fresh), "wb") as f:
        f.write(b"this is not a png")
    import google.cloud.storage as gstorage
    monkeypatch.setattr(gstorage, "Client", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no net")))
    assert receipts._signature_reader() is None


def test_a_good_file_is_used(monkeypatch, _fresh):
    import base64
    png = base64.b64decode(
        b"iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
    with open(_local(_fresh), "wb") as f:
        f.write(png)
    assert receipts._signature_reader() is not None
