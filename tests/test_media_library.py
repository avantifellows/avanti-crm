"""The field-photo media library (media_library.py, Nov 2026).

What these pin:
- a new photo's original and preview go to GCS at ingest, under an id Discord never changes,
  and nothing goes to Drive;
- `/comms-img/<id>` (w=0) serves that original, or Drive's copy for a photo posted before;
- the nightly sync writes one `media` row per photo with the centres, donors and field flag the
  Field stream page shows, refreshes them only when they change, and never deletes a row;
- the original backfill and the Gemini describe step are capped, survive one bad photo, and
  describe only field photos;
- Gemini's answer is held to the column contract.
"""
import asyncio
import io
import json
import os
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")  # comms_pull requires it at import

import comms_pull  # noqa: E402
import comms_thumbs  # noqa: E402
import gcs_sync  # noqa: E402
import llm_utils  # noqa: E402
import media_library  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


def _jpeg(w=40, h=20, orientation=None) -> bytes:
    from PIL import Image
    im = Image.new("RGB", (w, h), (200, 100, 50))
    buf = io.BytesIO()
    if orientation:
        exif = Image.Exif()
        exif[0x0112] = orientation
        im.save(buf, "JPEG", exif=exif.tobytes())
    else:
        im.save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def bucket(monkeypatch):
    """An in-memory GCS bucket behind gcs_sync."""
    store = {}
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "test-bucket")
    monkeypatch.delenv("AVANTI_ENV", raising=False)
    monkeypatch.setattr(gcs_sync, "push_bytes", lambda key, data, ct="": store.__setitem__(key, data) or True)
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda key: store.get(key))
    monkeypatch.setattr(gcs_sync, "list_keys", lambda prefix: [k for k in store if k.startswith(prefix)])
    return store


@pytest.fixture
def media():
    media_library.ensure_tables()
    with webdb._conn() as c:
        c.execute("DELETE FROM media")
    yield
    with webdb._conn() as c:
        c.execute("DELETE FROM media")


def _media_rows():
    with webdb._conn() as c:
        return {r["photo_id"]: dict(r) for r in c.execute("SELECT * FROM media")}


def _row(pid, ts="2026-11-12T10:00:00", field="1", **kw):
    r = {"photo_id": pid, "post_id": "P1", "channel": "#field-photos", "ts": ts, "author": "Field team",
         "post_text": "Chemistry practical", "centres": '["JNV Bundi"]',
         "donor_account_ids": '["ACC-ACMEF"]', "field_update": field}
    r.update(kw)
    return r


# ---------------------------------------------------------------- ingest

class _Att:
    def __init__(self, att_id, data, filename="photo.jpg", content_type="image/jpeg"):
        self.id, self._data, self.filename, self.content_type = att_id, data, filename, content_type

    async def read(self):
        return self._data


def _msg(*atts):
    return SimpleNamespace(id=111, attachments=list(atts), created_at=datetime(2026, 11, 12, tzinfo=timezone.utc),
                           author=SimpleNamespace(display_name="Field team"), content="Chemistry practical")


def test_ingest_keeps_original_and_preview_in_gcs_under_the_discord_id(bucket, monkeypatch):
    monkeypatch.setattr(comms_thumbs, "resize_jpeg", lambda raw, w=400: b"small:" + raw)
    raw = _jpeg()
    row = asyncio.run(comms_pull._mirror_post(_msg(_Att(987654321, raw)), "#field-photos"))
    assert json.loads(row["photo_file_ids"]) == ["dc-987654321"]
    assert bucket["comms-photos/dc-987654321"] == raw                  # the original, untouched
    assert bucket["comms-thumbs/dc-987654321.jpg"] == b"small:" + raw
    assert row["n_photos"] == 1 and row["photo_urls"] == "[]"


def test_ingest_leaves_out_a_photo_it_could_not_store(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "staging")                        # GCS read-only here
    monkeypatch.setenv("AVANTI_GCS_BUCKET", "test-bucket")
    row = asyncio.run(comms_pull._mirror_post(_msg(_Att(5, _jpeg())), "#field-photos"))
    assert row is None    # not marked read, so the next run's rewind tries it again


# ---------------------------------------------------------------- originals

def test_original_comes_from_gcs_then_drive_for_older_photos(bucket):
    bucket["comms-photos/dc-1"] = b"gcs-original"
    assert media_library.original_bytes("dc-1") == b"gcs-original"

    class _Drive:
        def files(self):
            return self

        def get_media(self, fileId, supportsAllDrives):
            return SimpleNamespace(execute=lambda: b"drive:" + fileId.encode())

    assert media_library.original_bytes("1OldDriveFileId", _Drive()) == b"drive:1OldDriveFileId"
    with pytest.raises(FileNotFoundError):
        media_library.original_bytes("dc-2", _Drive())                 # no Drive copy to fall back to


def test_comms_img_w0_serves_the_original_with_its_type(bucket):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buf, "PNG")
    bucket["comms-photos/dc-4242424242"] = buf.getvalue()

    class _Req:
        session = {"user": "tester@example.org"}

    resp = asyncio.run(server.comms_img("dc-4242424242", _Req(), w=0))
    assert bytes(resp.body) == buf.getvalue() and resp.media_type == "image/png"


# ---------------------------------------------------------------- rows

def test_rows_carry_what_the_field_stream_shows(monkeypatch):
    posts = [{"post_id": "P1", "channel": "#jnv-bundi-fr-acmef", "ts": "2026-11-12", "author": "Field team",
              "text": "Chemistry practical", "photo_file_ids": '["dc-1", "dc-2"]'},
             {"post_id": "P2", "channel": "#memes", "ts": "2026-11-13", "author": "Someone",
              "text": "", "photo_file_ids": '["dc-3"]'}]
    stream = {"posts": [{"post_id": "P1", "centres": ["JNV Bundi"], "account_ids": ["ACC-TAGGED"],
                         "donors": ["ACMEF", "Tagged Donor"], "is_field_update": True},
                        {"post_id": "P2", "centres": [], "account_ids": [], "donors": [],
                         "is_field_update": False}]}
    monkeypatch.setattr(server, "getCommsStream", lambda user, limit=0: stream)
    monkeypatch.setattr(server, "_comms_posts", lambda: posts)
    monkeypatch.setattr(server, "_rows", lambda t: [{"account_id": "ACC-ACMEF", "account_name": "ACMEF"},
                                                   {"account_id": "ACC-TAGGED", "account_name": "Tagged Donor"}])
    rows = {r["photo_id"]: r for r in media_library._rows_from_stream()}
    assert set(rows) == {"dc-1", "dc-2", "dc-3"}
    assert json.loads(rows["dc-1"]["donor_account_ids"]) == ["ACC-ACMEF", "ACC-TAGGED"]
    assert json.loads(rows["dc-1"]["centres"]) == ["JNV Bundi"] and rows["dc-1"]["field_update"] == "1"
    assert rows["dc-3"]["field_update"] == "" and rows["dc-3"]["donor_account_ids"] == "[]"


def test_upsert_refreshes_post_columns_keeps_descriptions_and_never_deletes(media):
    media_library.upsert_rows([_row("dc-1"), _row("dc-2")])
    with webdb._conn() as c:
        c.execute("UPDATE media SET caption='A titration', described_at='2026-11-13' WHERE photo_id='dc-1'")
    # Unchanged rows are not rewritten.
    assert media_library.upsert_rows([_row("dc-1"), _row("dc-2")])["written"] == 0
    # A retag reaches the row; the description stays; dc-2, gone from comms_posts, stays.
    out = media_library.upsert_rows([_row("dc-1", centres='["JNV Kota"]')])
    got = _media_rows()
    assert out["written"] == 1
    assert got["dc-1"]["centres"] == '["JNV Kota"]' and got["dc-1"]["caption"] == "A titration"
    assert "dc-2" in got


# ---------------------------------------------------------------- backfill

def test_backfill_records_copies_skips_and_caps(media, bucket):
    bucket["comms-photos/1AlreadyThere"] = b"x"
    media_library.upsert_rows([_row("1AlreadyThere", ts="2026-11-01"), _row("1Newest", ts="2026-11-10"),
                               _row("1Older", ts="2026-11-05"), _row("1Broken", ts="2026-11-09"),
                               _row("dc-9", ts="2026-11-11")])
    fetched = []

    class _Drive:
        def files(self):
            return self

        def get_media(self, fileId, supportsAllDrives):
            def run():
                fetched.append(fileId)
                if fileId == "1Broken":
                    raise OSError("socket timed out")
                return b"orig:" + fileId.encode()
            return SimpleNamespace(execute=run)

    out = media_library.backfill_originals(limit=2, drive=_Drive())
    assert fetched == ["1Newest", "1Broken"]          # newest first; dc- has no Drive copy
    assert out == {"copied": 1, "errors": 1, "remaining": 2}
    got = _media_rows()
    assert got["1AlreadyThere"]["original_key"] == "comms-photos/1AlreadyThere"
    assert got["1Newest"]["original_key"] == "comms-photos/1Newest"
    assert not got["1Older"]["original_key"] and not got["1Broken"]["original_key"]


def test_backfill_copies_nothing_where_gcs_is_read_only(media, bucket, monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "staging")
    media_library.upsert_rows([_row("1NeedsCopy")])
    out = media_library.backfill_originals(drive=object())
    assert out["copied"] == 0 and "skipped" in out


# ---------------------------------------------------------------- describe

def test_describe_reads_size_as_displayed_and_cleans_the_answer(monkeypatch):
    seen = {}

    def fake(img, prompt, max_tokens=400, stub=""):
        seen["img"] = img
        return '```json\n{"caption":"Four students at a lab bench","activity":"lab","setting":"spaceship",' \
               '"people_count":"5","subject":"Chemistry","minors_identifiable":true,"donor_report_ok":"yes"}\n```'

    monkeypatch.setattr(llm_utils, "gemini_read_image", fake)
    d = media_library.describe(_jpeg(40, 20, orientation=6))     # stored landscape, shown portrait
    assert (d["width"], d["height"]) == (20, 40)
    assert d["activity"] == "lab" and d["setting"] == "other"     # unknown enum falls back
    assert d["people_count"] == 5 and d["subject"] == "Chemistry"
    assert d["minors_identifiable"] == "1" and d["donor_report_ok"] == ""   # only a real true counts
    assert seen["img"][:2] == b"\xff\xd8"


def test_describe_pending_sends_only_field_photos_with_an_original(media, bucket, monkeypatch):
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    bucket["comms-photos/dc-field"] = _jpeg()
    bucket["comms-photos/dc-meme"] = _jpeg()
    bucket["comms-photos/dc-bad"] = b"not an image"
    media_library.upsert_rows([_row("dc-field"), _row("dc-meme", field=""), _row("dc-bad"),
                               _row("dc-noorig")])
    media_library.backfill_originals(drive=object())             # records the three originals
    calls = []
    monkeypatch.setattr(llm_utils, "gemini_read_image",
                        lambda img, p, max_tokens=400, stub="": calls.append(1) or
                        '{"caption":"A class","activity":"class","setting":"classroom","people_count":12,'
                        '"subject":"","minors_identifiable":false,"donor_report_ok":true}')
    out = media_library.describe_pending(limit=10)
    got = _media_rows()
    assert out == {"described": 1, "errors": 1}                   # dc-bad fails, the rest go on
    assert got["dc-field"]["caption"] == "A class" and got["dc-field"]["donor_report_ok"] == "1"
    assert got["dc-field"]["width"] == 40 and got["dc-field"]["described_at"]
    assert not got["dc-meme"]["described_at"] and not got["dc-noorig"]["described_at"]
    assert len(calls) == 1


# ---------------------------------------------------------------- the connector's photo fetch

def _noisy_jpeg(w, h) -> bytes:
    """A photo-like image that does not compress to nothing (flat colour would)."""
    from PIL import Image
    im = Image.frombytes("RGB", (w, h), os.urandom(w * h * 3))
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=95)
    return buf.getvalue()


def test_photo_fetch_only_serves_library_photos(media):
    from apierrors import UserError
    with pytest.raises(UserError):
        media_library.getFieldPhoto("tester@example.org", "1AnyOtherDriveFileId")


def test_photo_fetch_fits_a_tool_result(media, bucket):
    media_library.upsert_rows([_row("dc-77", field="1")])
    bucket["comms-photos/dc-77"] = _noisy_jpeg(1600, 1200)
    out = media_library.getFieldPhoto("tester@example.org", "dc-77", "large")
    assert out["data_uri"].startswith("data:image/jpeg;base64,")
    assert len(out["data_uri"]) <= media_library._URI_BUDGET       # stepped down to fit
    assert max(out["shown_px"]) <= 640 and out["full_size_in_crm"] == "/comms-img/dc-77"


# ---------------------------------------------------------------- descriptions v2 (Nov 2026)
# "A grey-haired man talking to students" found nothing: captions said "a male visitor" and a
# school visit's photos never said which school. v2 asks for adults' apparent age and look and
# gives Gemini the post text, and re-describes v1 rows after every never-described photo.

_ANSWER = ('{"caption":"An older man with grey hair talks to a class of girls at JNV Solan",'
           '"activity":"class","setting":"classroom","people_count":20,"subject":"",'
           '"minors_identifiable":false,"donor_report_ok":true}')


def test_describe_pending_redoes_old_descriptions_after_new_ones(media, bucket, monkeypatch):
    monkeypatch.setattr(llm_utils, "gemini_available", lambda: True)
    for pid in ("dc-new", "dc-v1", "dc-v2"):
        bucket[f"comms-photos/{pid}"] = _jpeg()
    media_library.upsert_rows([_row("dc-new", ts="2026-09-01"), _row("dc-v1", ts="2026-11-01"),
                               _row("dc-v2", ts="2026-11-02")])
    media_library.backfill_originals(drive=object())
    with webdb._conn() as c:
        c.execute("UPDATE media SET caption='A male visitor', described_at='2026-11-17 10:00' WHERE photo_id='dc-v1'")
        c.execute("UPDATE media SET caption='current', described_at='2026-11-18 10:00', "
                  "describe_version=? WHERE photo_id='dc-v2'", (media_library.DESCRIBE_VERSION,))
    order = []
    monkeypatch.setattr(media_library, "describe",
                        lambda raw, context="": order.append(context) or {"caption": "redone"})
    out = media_library.describe_pending(limit=1)
    assert out["described"] == 1 and _media_rows()["dc-new"]["caption"] == "redone"   # never-described first
    media_library.describe_pending(limit=10)
    got = _media_rows()
    assert got["dc-v1"]["caption"] == "redone"                       # the v1 caption is redone
    assert got["dc-v1"]["describe_version"] == media_library.DESCRIBE_VERSION
    assert got["dc-v2"]["caption"] == "current" and len(order) == 2  # current version left alone


def test_describe_gives_gemini_the_post_but_asks_for_no_names(monkeypatch):
    seen = {}
    monkeypatch.setattr(llm_utils, "gemini_read_image",
                        lambda img, prompt, max_tokens=400, stub="": seen.setdefault("p", prompt) and _ANSWER)
    ctx = media_library._context("Visit to JNV Solan with  our CFO\nas part of #ChaloSchoolChalein",
                                 '["JNV Solan"]', "#chalo-school-chalein")
    d = media_library.describe(_jpeg(), ctx)
    assert "Post text: Visit to JNV Solan with our CFO as part of #ChaloSchoolChalein" in seen["p"]
    assert "Filed under centre(s): JNV Solan" in seen["p"] and "#chalo-school-chalein" in seen["p"]
    assert "apparent age" in seen["p"] and "NEVER name a person" in seen["p"]
    assert d["caption"].startswith("An older man with grey hair")


def test_old_media_table_gains_the_version_column(media):
    with webdb._conn() as c:                                          # prod's table predates v2
        c.execute("ALTER TABLE media DROP COLUMN describe_version")
    media_library.ensure_tables()
    media_library.ensure_tables()                                     # idempotent
    with webdb._conn() as c:
        assert "describe_version" in {r[1] for r in c.execute("PRAGMA table_info(media)")}
