"""Field-stream photo tiles stayed grey (Nov 2026).

Half the photos had no cached thumbnail, so the web process fetched each original from
Drive on first view (10-36s apiece) on the same thread pool every RPC uses, through one
shared, timeout-less Drive client. A page of those misses filled the pool: every other
image, even cached ones, and every RPC (getCommsStream returned Cloudflare 524s) queued
behind them.

These tests pin the fix: misses run on /comms-img's own pool and can't block RPC work or
a cached image; thumbnails are made at ingest and backfilled in cron, not in the request
path; and each thread gets its own Drive client.
"""
import asyncio
import os
import threading

os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")  # comms_pull requires it at import

import comms_pull  # noqa: E402
import comms_thumbs  # noqa: E402
import gcs_sync  # noqa: E402
import server  # noqa: E402


class _Req:
    session = {"user": "tester@avantifellows.org"}


def test_thumbnail_misses_do_not_block_rpcs_or_cached_images(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "_THUMB_DIR", str(tmp_path / "thumbs"))   # turns the disk cache on
    server._thumb_disk_put("1CachedPhotoFileId", b"\xff\xd8cached")

    release = threading.Event()
    entered = []

    def slow_miss(file_id):          # stands in for a Drive download of the original
        entered.append(file_id)
        assert release.wait(10), "miss was never released"
        return b"\xff\xd8fetched"

    monkeypatch.setattr(server, "comms_thumb_bytes", slow_miss)
    n_miss = comms_thumbs.IMG_POOL._max_workers + 3   # more misses than the image pool holds

    async def main():
        misses = [asyncio.create_task(server.comms_img(f"1UncachedPhotoId{i:02d}", _Req(), w=400))
                  for i in range(n_miss)]
        for _ in range(500):
            if len(entered) >= comms_thumbs.IMG_POOL._max_workers:
                break
            await asyncio.sleep(0.01)
        assert len(entered) == comms_thumbs.IMG_POOL._max_workers   # image pool is full

        # THE ASSERTIONS. With every image worker stuck on Drive, an RPC (the default
        # pool, which run_rpc uses) and an already-cached image must still answer at once.
        assert await asyncio.wait_for(asyncio.to_thread(lambda: "rpc ok"), timeout=2) == "rpc ok"
        cached = await asyncio.wait_for(server.comms_img("1CachedPhotoFileId", _Req(), w=400), timeout=2)
        assert bytes(cached.body) == b"\xff\xd8cached"

        release.set()
        return await asyncio.wait_for(asyncio.gather(*misses), timeout=10)

    done = asyncio.run(main())
    assert all(bytes(r.body) == b"\xff\xd8fetched" for r in done)


def test_failed_fetch_is_404_and_logged(monkeypatch, capsys):
    def boom(file_id):
        raise RuntimeError("drive said no")

    monkeypatch.setattr(server, "comms_thumb_bytes", boom)
    resp = asyncio.run(server.comms_img("1MissingPhotoFileId", _Req(), w=400))
    assert resp.status_code == 404
    out = capsys.readouterr().out
    assert "1MissingPhotoFileId" in out and "drive said no" in out


def _gcs(monkeypatch, have=()):
    pushed = {}
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "test-bucket")
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    monkeypatch.setattr(gcs_sync, "list_keys",
                        lambda prefix: [f"{prefix}{i}.jpg" for i in have] + [f"{prefix}notes.txt"])
    monkeypatch.setattr(gcs_sync, "push_bytes",
                        lambda key, data, ct="": pushed.__setitem__(key, data) or True)
    monkeypatch.setattr(comms_thumbs, "resize_jpeg", lambda raw, w=400: b"small:" + raw)
    return pushed


def test_backfill_makes_only_missing_thumbnails_and_respects_the_cap(monkeypatch):
    pushed = _gcs(monkeypatch, have=["1HaveThumbAlready"])
    fetched = []
    out = comms_thumbs.backfill(
        ["1HaveThumbAlready", "1NeedThumbA", "1NeedThumbA", "1NeedThumbB", "1NeedThumbC"],
        lambda fid: fetched.append(fid) or fid.encode(), limit=2)
    assert fetched == ["1NeedThumbA", "1NeedThumbB"]          # deduped, cached one skipped, capped
    assert pushed == {"comms-thumbs/1NeedThumbA.jpg": b"small:1NeedThumbA",
                      "comms-thumbs/1NeedThumbB.jpg": b"small:1NeedThumbB"}
    assert out == {"made": 2, "errors": 0, "remaining": 1}


def test_backfill_keeps_going_past_a_bad_photo(monkeypatch, caplog):
    pushed = _gcs(monkeypatch)

    def fetch(fid):
        if fid == "1BrokenPhotoId":
            raise OSError("socket timed out")
        return b"ok"

    out = comms_thumbs.backfill(["1BrokenPhotoId", "1GoodPhotoId"], fetch, limit=10)
    assert list(pushed) == ["comms-thumbs/1GoodPhotoId.jpg"]
    assert out["errors"] == 1 and out["made"] == 1
    assert "1BrokenPhotoId" in caplog.text                     # logged, with its stack


def test_backfill_is_a_noop_where_gcs_is_read_only(monkeypatch):
    _gcs(monkeypatch)
    monkeypatch.setenv("AVANTI_ENV", "staging")
    out = comms_thumbs.backfill(["1AnyPhotoId"], lambda fid: (_ for _ in ()).throw(AssertionError("fetched")))
    assert out["made"] == 0 and "skipped" in out


def test_ingest_stores_the_thumbnail_from_bytes_in_hand(monkeypatch):
    pushed = _gcs(monkeypatch)
    comms_pull._store_thumb("1NewPostPhotoId", b"raw-discord-bytes")
    assert pushed == {"comms-thumbs/1NewPostPhotoId.jpg": b"small:raw-discord-bytes"}


def test_ingest_thumbnail_failure_never_raises(monkeypatch, capsys):
    monkeypatch.setattr(comms_thumbs, "push", lambda fid, raw: (_ for _ in ()).throw(RuntimeError("gcs down")))
    comms_pull._store_thumb("1NewPostPhotoId", b"raw")         # must not raise: the photo still counts
    assert "1NewPostPhotoId" in capsys.readouterr().err


def test_backfill_reads_ids_from_stored_posts(monkeypatch):
    seen = {}
    monkeypatch.setattr(comms_pull, "_drive", lambda: object())
    monkeypatch.setattr(comms_thumbs, "backfill", lambda ids, fetch: seen.setdefault("ids", ids))
    comms_pull._backfill_thumbs([{"photo_file_ids": '["1PhotoA", "1PhotoB"]'},
                                 {"photo_file_ids": ""}, {"photo_file_ids": "not json"}])
    assert seen["ids"] == ["1PhotoA", "1PhotoB"]


def test_each_thread_gets_its_own_drive_client(monkeypatch):
    monkeypatch.setenv("AVANTI_FAKE_DRIVE", "1")
    monkeypatch.setattr(server, "_DRIVE_LOCAL", threading.local())
    here = server._drive_svc()
    assert server._drive_svc() is here                         # reused within a thread
    other = []
    t = threading.Thread(target=lambda: other.append(server._drive_svc()))
    t.start(); t.join()
    assert other[0] is not here                                # httplib2 isn't thread-safe


def test_comms_stream_reads_the_grants_table_once(monkeypatch):
    """getCommsStream re-read the whole grants table for every post with a centre (~600 reads
    a call): ~70% of a call that ran past Cloudflare's 100s on the VM. It must read it once."""
    reads = []
    grants = [{"grant_id": "G1", "grant_name": "Grant one", "account": "Funder A",
               "cost_centre": "Centre Alpha", "archived": ""}]
    accounts = [{"account_id": "A1", "account_name": "Funder A", "archived": ""}]

    def rows(table):
        reads.append(table)
        return {"grants": grants, "accounts": accounts}.get(table, [])

    posts = [{"post_id": f"P{i}", "channel": "#field-photos", "ts": f"2026-11-0{i}",
              "author": "Field team", "text": "Centre Alpha visit", "photo_file_ids": "[]",
              "photo_urls": "[]"} for i in range(1, 6)]
    monkeypatch.setattr(server, "_rows", rows)
    monkeypatch.setattr(server, "_comms_posts", lambda: posts)
    monkeypatch.setattr(server, "_comms_tag_map", lambda: {})
    monkeypatch.setattr(server, "_centre_targets", lambda: [{"cc": "Centre Alpha"}])
    monkeypatch.setattr(server, "_match_post_centre", lambda text: "Centre Alpha")
    monkeypatch.setattr(server.webdb, "rows", lambda table: [])

    out = server.getCommsStream("tester", "Centre Alpha")
    assert reads.count("grants") == 1
    assert len(out["posts"]) == 5
    assert all(p["donors"] == ["Funder A"] and p["grants"][0]["grant_id"] == "G1" for p in out["posts"])
