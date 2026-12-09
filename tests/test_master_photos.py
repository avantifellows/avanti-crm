"""The comms photo master folder in the Field stream and the photo library (master_photos.py).

What these pin:
- only photos under a year folder of the master folder become albums, one per folder holding
  photos, dated from the folder names; videos, HEIC and the non-year folders are left out;
- the GCS copy is 2048px, rotated as displayed and stripped of EXIF, and goes in under the Drive
  file id with its preview; the copy is capped and survives one bad photo;
- an album lists only photos already copied, is a Field-stream post (so centre matching, tags and
  the library all see it), and is rewritten only when it changed;
- `media.width`/`height` carry the original's size, not the copy's.
"""
import io
import json
from types import SimpleNamespace

import pytest

import comms_thumbs
import gcs_sync
import master_photos
import media_library
import server
import webdb

ROOT = master_photos.ROOT
FOLDER = "application/vnd.google-apps.folder"


def _jpeg(w=40, h=20, orientation=None, gps=False) -> bytes:
    from PIL import Image
    im = Image.new("RGB", (w, h), (200, 100, 50))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    if gps:
        exif[0x010F] = "PhoneMaker"
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif.tobytes())
    return buf.getvalue()


def _f(fid, name, parent, mime="image/jpeg", **md):
    return {"id": fid, "name": name, "mimeType": mime, "parents": [parent],
            "createdTime": "2026-10-09T05:00:00Z", "imageMediaMetadata": md or None}


LISTING = [
    {"id": ROOT, "name": "Avanti Photos - Master Folder", "mimeType": FOLDER, "parents": ["drive"]},
    {"id": "y26", "name": "2026", "mimeType": FOLDER, "parents": [ROOT]},
    {"id": "m10", "name": "10. October 2026", "mimeType": FOLDER, "parents": ["y26"]},
    {"id": "ev1", "name": "7th October 2026: IIT Madras Mentorship Programme at COE JNV Puducherry",
     "mimeType": FOLDER, "parents": ["m10"]},
    {"id": "ev2", "name": "Bootcamp", "mimeType": FOLDER, "parents": ["m10"]},
    {"id": "logos", "name": "Donor Logos New AF Site", "mimeType": FOLDER, "parents": [ROOT]},
    {"id": "other", "name": "Somewhere else", "mimeType": FOLDER, "parents": ["drive"]},
    _f("p1", "b.jpg", "ev1", width=4000, height=3000, rotation=1),
    _f("p2", "a.jpg", "ev1", width=4000, height=3000),
    _f("p3", "c.heic", "ev1", mime="image/heic"),
    _f("p4", "x.jpg", "ev2", time="2026:10:21 09:00:00"),
    _f("p5", "logo.png", "logos", mime="image/png"),
    _f("p6", "stray.jpg", "other"),
    _f("p7", "loose.jpg", "m10"),
]


class _Drive:
    """files().get / list / get_media over LISTING, one page at a time."""
    def __init__(self, files=LISTING, raw=None, bad=()):
        self.list_files, self.raw, self.bad = files, raw or {}, set(bad)

    def files(self):
        return self

    def get(self, fileId, fields, supportsAllDrives):
        return SimpleNamespace(execute=lambda: {"driveId": "drive"})

    def list(self, pageToken=None, **kw):
        import re
        assert kw["driveId"] == "drive" and kw["corpora"] == "drive"
        parents = set(re.findall(r"'([^']+)' in parents", kw["q"]))
        assert len(parents) == 1
        kids = [f for f in self.list_files if set(f.get("parents") or []) & parents]
        self.calls = getattr(self, "calls", 0) + 1
        i = int(pageToken or 0)
        page = {"files": kids[i:i + 2]}
        if i + 2 < len(kids):
            page["nextPageToken"] = str(i + 2)
        return SimpleNamespace(execute=lambda num_retries=0: page)

    def get_media(self, fileId, supportsAllDrives):
        def run():
            if fileId in self.bad:
                raise OSError("drive said no")
            return self.raw.get(fileId) or _jpeg(3000, 1500)
        return SimpleNamespace(execute=run)


@pytest.fixture
def bucket(monkeypatch):
    store = {}
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "test-bucket")
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda key, data, ct="": store.__setitem__(key, data) or True)
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda key: store.get(key))
    monkeypatch.setattr(gcs_sync, "list_keys", lambda prefix: [k for k in store if k.startswith(prefix)])
    return store


@pytest.fixture
def tables():
    master_photos.ensure_tables()
    media_library.ensure_tables()
    with webdb._conn() as c:
        c.execute("DELETE FROM master_albums")
        c.execute("DELETE FROM media")
    yield
    with webdb._conn() as c:
        c.execute("DELETE FROM master_albums")
        c.execute("DELETE FROM media")


def test_albums_are_photo_folders_under_a_year_dated_from_their_names():
    drive = _Drive()
    albums, skipped = master_photos.albums(master_photos._list_drive(lambda: drive))
    by = {a["folder_id"]: a for a in albums}
    assert set(by) == {"ev1", "ev2", "m10"}                   # p6 is elsewhere on the drive
    assert skipped == {"outside_year_folders": 1, "unsupported_type": {"image/heic": 1}}
    ev1 = by["ev1"]
    assert ev1["date"] == "2026-10-07"
    assert ev1["path"] == ["2026", "10. October 2026", ev1["name"]]
    assert [p["id"] for p in ev1["photos"]] == ["p2", "p1"]   # by file name
    assert ev1["photos"][1]["px"] == [3000, 4000]             # Drive says rotated a quarter turn
    assert by["ev2"]["date"] == "2026-10-01"                  # only the month folder has a date
    assert by["m10"]["date"] == "2026-10-01"


def test_album_with_no_date_in_any_name_takes_its_photos_date_within_its_year():
    files = [{"id": "y", "name": "2024", "mimeType": FOLDER, "parents": [ROOT]},
             {"id": "f", "name": "00. Footage for a video", "mimeType": FOLDER, "parents": ["y"]},
             {"id": "g", "name": "Logos", "mimeType": FOLDER, "parents": ["y"]},
             _f("a", "a.jpg", "f", time="2024:03:04 10:00:00"), _f("b", "b.jpg", "f", time="2019:01:01 00:00:00"),
             _f("c", "c.png", "g", mime="image/png")]      # no camera date: createdTime is the re-upload
    by = {a["folder_id"]: a["date"] for a in master_photos.albums(files)[0]}
    assert by == {"f": "2024-03-04", "g": "2024-01-01"}


@pytest.mark.parametrize("names, want", [
    (["21st January 2026: Donor Visit by Acme Motors Team JNV Palghar", "01. January 2026"], "2026-01-21"),
    (["Day 2", "3rd Jan 2025 - Winter camp", "01. January 2025"], "2025-01-03"),
    (["Republic Day", "01. January 2026"], "2026-01-01"),
    (["30th February 2026: impossible", "02. February 2026"], "2026-02-01"),
    (["Video Resource Files"], ""),
])
def test_date_from_folder_names(names, want):
    assert master_photos._date_of(names) == want


def test_web_copy_is_2048_upright_and_without_exif():
    from PIL import Image
    out = Image.open(io.BytesIO(master_photos.web_copy(_jpeg(3000, 1500, orientation=6, gps=True))))
    assert out.size == (1024, 2048)                           # rotated as displayed, long side 2048
    assert not out.getexif()                                  # nothing about the phone or place


def test_listing_walks_only_the_master_folder_a_level_at_a_time():
    drive = _Drive()
    ids = {f["id"] for f in master_photos._list_drive(lambda: drive)}
    assert "p6" not in ids and "other" not in ids and "p7" in ids and "p4" in ids
    assert drive.calls == 8             # one per folder (6), plus a second page for m10 and ev1


def test_sync_copies_newest_first_capped_and_lists_only_copied_photos(tables, bucket, monkeypatch):
    monkeypatch.setattr(master_photos, "COPY_LIMIT", 2)
    out = master_photos.sync(_Drive())
    assert out["copy"] == {"copied": 2, "errors": 0, "remaining": 2}
    assert set(bucket) == {"comms-photos/p2", "comms-photos/p1", "comms-thumbs/p2.jpg", "comms-thumbs/p1.jpg"}
    posts = {p["post_id"]: p for p in master_photos.album_posts()}
    assert set(posts) == {"album:ev1"}                        # ev2 and m10 have nothing copied yet
    p = posts["album:ev1"]
    assert json.loads(p["photo_file_ids"]) == ["p2", "p1"] and p["n_photos"] == 2
    assert p["channel"] == master_photos.CHANNEL and p["ts"].startswith("2026-10-07")
    assert "COE JNV Puducherry" in p["text"] and "drive.google.com/drive/folders/ev1" in p["text"]

    out = master_photos.sync(_Drive())                        # next night: the rest
    assert out["copy"]["remaining"] == 0
    assert {p["post_id"] for p in master_photos.album_posts()} == {"album:ev1", "album:ev2", "album:m10"}


def test_one_bad_photo_does_not_stop_the_copy(tables, bucket):
    out = master_photos.sync(_Drive(bad={"p1"}))
    assert out["copy"]["errors"] == 1 and out["copy"]["copied"] == 3
    ev1 = next(p for p in master_photos.album_posts() if p["post_id"] == "album:ev1")
    assert json.loads(ev1["photo_file_ids"]) == ["p2"]        # p1 waits for tomorrow, not shown broken


def test_nothing_is_copied_where_gcs_is_read_only(tables, bucket, monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "staging")
    bucket["comms-photos/p2"] = b"copied by prod"
    out = master_photos.sync(_Drive())
    assert out["copy"] == {"skipped": "GCS not writable here", "remaining": 3}
    assert [p["post_id"] for p in master_photos.album_posts()] == ["album:ev1"]   # what prod copied


def test_a_quiet_night_writes_nothing(tables, bucket):
    master_photos.sync(_Drive())
    assert master_photos.sync(_Drive())["in_stream"] == {"albums": 3, "written": 0}


def test_albums_are_field_stream_posts(tables, bucket, monkeypatch):
    master_photos.sync(_Drive())
    monkeypatch.setattr(server, "_match_post_centre",
                        lambda text: "JNV Puducherry" if "Puducherry" in text else "")
    posts = {p["post_id"]: p for p in server.getCommsStream("system")["posts"]}
    ev1 = posts["album:ev1"]
    assert ev1["centres"] == ["JNV Puducherry"] and ev1["is_field_update"]
    assert ev1["photos"] == ["/comms-img/p2", "/comms-img/p1"]


def test_library_rows_and_original_sizes(tables, bucket, monkeypatch):
    master_photos.sync(_Drive())
    monkeypatch.setattr(server, "_match_post_centre",
                        lambda text: "JNV Puducherry" if "Puducherry" in text else "")
    media_library.upsert_rows(media_library._rows_from_stream())
    with webdb._conn() as c:
        c.execute("UPDATE media SET width=1536, height=2048 WHERE photo_id='p1'")   # what describe() saw
        rows = {r["photo_id"]: dict(r) for r in c.execute("SELECT * FROM media")}
    assert rows["p1"]["post_id"] == "album:ev1" and rows["p1"]["channel"] == master_photos.CHANNEL
    assert json.loads(rows["p1"]["centres"]) == ["JNV Puducherry"]
    assert master_photos.fix_media_sizes() == 2               # p1 corrected, p2 filled in
    with webdb._conn() as c:
        got = {r[0]: (r[1], r[2]) for r in c.execute("SELECT photo_id, width, height FROM media")}
    assert got["p1"] == (3000, 4000) and got["p2"] == (4000, 3000)
    assert master_photos.fix_media_sizes() == 0


def test_library_backfill_never_copies_a_master_photo_full_size(tables, bucket, monkeypatch):
    """The library's own Drive → GCS backfill must find nothing to do for album photos: they are
    only in the library once their 2048px copy is in GCS."""
    master_photos.sync(_Drive())
    media_library.upsert_rows(media_library._rows_from_stream())
    out = media_library.backfill_originals(drive=_Drive(raw={"p1": b"FULL SIZE"}))
    assert out["copied"] == 0
    assert bucket["comms-photos/p1"] != b"FULL SIZE"
