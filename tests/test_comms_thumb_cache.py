"""The thumbnail path must not hit the network once a thumbnail is on local disk.

Before this cache, every /comms-img request made a GCS round trip even on a HIT, so one
Comms page with 50 photos meant 50 downloads through the VM. Thumbnails are
content-addressed by Drive file id and never change, so disk is the right place for them.
"""
import asyncio
import os

import gcs_sync
import server


class _Req:
    session = {"user": "tester@avantifellows.org"}


def _isolate(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "_THUMB_DIR", str(tmp_path / "thumbs"))


def test_second_read_never_touches_gcs(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    calls = []

    monkeypatch.setattr(server.webdb, "one", lambda *a, **k: None)
    monkeypatch.setattr(gcs_sync, "pull_bytes",
                        lambda key: calls.append(key) or b"\xff\xd8thumb-bytes")

    first = server.comms_thumb_bytes("1AbCdEfGhIjKlMnOp")
    second = server.comms_thumb_bytes("1AbCdEfGhIjKlMnOp")

    assert first == second == b"\xff\xd8thumb-bytes"
    assert len(calls) == 1, f"GCS was hit {len(calls)} times; the disk cache did not serve"


def test_legacy_db_blob_is_written_through_to_disk(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    def _no_gcs(key):
        raise AssertionError("GCS must not be consulted when a legacy blob exists")

    monkeypatch.setattr(server.webdb, "one", lambda *a, **k: {"thumb": b"\xff\xd8legacy"})
    monkeypatch.setattr(gcs_sync, "pull_bytes", _no_gcs)

    assert server.comms_thumb_bytes("1LegacyBlobFileId") == b"\xff\xd8legacy"
    # Now the DB is irrelevant: disk serves it.
    monkeypatch.setattr(server.webdb, "one", lambda *a, **k: None)
    assert server.comms_thumb_bytes("1LegacyBlobFileId") == b"\xff\xd8legacy"


def test_partial_writes_are_never_visible(monkeypatch, tmp_path):
    """The write is tmp-file + rename, so a reader sees a whole JPEG or nothing."""
    _isolate(monkeypatch, tmp_path)
    server._thumb_disk_put("1AtomicWriteFileId", b"\xff\xd8complete")
    leftovers = [f for f in os.listdir(server._THUMB_DIR) if f.endswith(".tmp")]
    assert not leftovers, f"temp files left behind: {leftovers}"
    assert server._thumb_disk_get("1AtomicWriteFileId") == b"\xff\xd8complete"


def test_prune_evicts_least_recently_used_and_respects_the_cap(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    payload = b"x" * 1000
    for i in range(10):
        server._thumb_disk_put(f"1PruneTestFileId{i:02d}", payload)
    # Touch one so it is the most recently USED, not the most recently written.
    keep = "1PruneTestFileId00"
    server._thumb_disk_get(keep)

    freed = server._thumb_prune(cap=5000)
    assert freed >= 5000, "prune freed nothing"
    remaining = os.listdir(server._THUMB_DIR)
    assert len(remaining) <= 5
    assert f"{keep}.jpg" in remaining, "prune evicted the most recently used thumbnail"


def test_cache_header_tells_the_browser_never_to_re_ask(monkeypatch, tmp_path):
    _isolate(monkeypatch, tmp_path)
    monkeypatch.setattr(server, "comms_thumb_bytes", lambda fid: b"\xff\xd8jpeg")
    resp = asyncio.run(server.comms_img("1CacheHeaderFileId", _Req(), w=400))
    cc = resp.headers["Cache-Control"]
    assert "immutable" in cc and "max-age=31536000" in cc and "private" in cc, cc


def test_cache_failures_never_break_a_request(monkeypatch, tmp_path):
    """The cache is best-effort: an unwritable directory must not fail the fetch."""
    monkeypatch.setattr(server, "_THUMB_DIR", "/proc/nonexistent/cannot-create")
    monkeypatch.setattr(server.webdb, "one", lambda *a, **k: None)
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda key: b"\xff\xd8still-served")
    assert server.comms_thumb_bytes("1UnwritableDirFileId") == b"\xff\xd8still-served"
