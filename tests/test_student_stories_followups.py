"""Student stories follow-ups (Dec 2026). Synthetic names only — no real student data.

1. A #student-stories post with no photo is a story too: comms_pull keeps it (that channel only),
   the story sync reads it, and the Field stream — a photo stream — still doesn't show it.
2. A testimonial doc's photos are read once; rereadStoryPhotos forgets them (hidden ones too) and
   reads the doc again, for when Comms re-files a folder or a photo is newly shared with the CRM.
3. The roster is read over BigQuery's REST API page by page, and a short read is refused.
"""
import asyncio
import os
import tempfile
from datetime import datetime, timezone

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")  # comms_pull requires it at import

import pandas as pd  # noqa: E402
import pytest  # noqa: E402

import comms_pull  # noqa: E402
import datastore  # noqa: E402
import server  # noqa: E402
import student_stories as ss  # noqa: E402
import webdb  # noqa: E402

STORY = "Asha from JNV Bundi cleared JEE Advanced and joins IIT Kanpur for Civil Engineering."


class _Author:
    display_name = "Staff Member"


class _Msg:
    def __init__(self, content, mid=111):
        self.id, self.content, self.attachments = mid, content, []
        self.created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.author = _Author()


def _mirror(content, channel):
    return asyncio.run(comms_pull._mirror_post(_Msg(content), channel))


# ---------------------------------------------------------------- 1. text-only story posts

def test_text_only_post_kept_from_student_stories_and_its_threads():
    row = _mirror(STORY, "#student-stories")
    assert row["text"] == STORY and row["n_photos"] == 0 and row["photo_file_ids"] == "[]"
    assert _mirror(STORY, "#student-stories›Results 2026")["channel"] == "#student-stories›Results 2026"


def test_text_only_post_dropped_everywhere_else_and_short_replies_dropped():
    assert _mirror(STORY, "#field-photos") is None
    assert _mirror(STORY, "#celebrations") is None
    assert _mirror("Congrats Asha!", "#student-stories") is None


def _posts(monkeypatch, rows):
    df = pd.DataFrame(rows, columns=comms_pull._COLS)
    monkeypatch.setattr(datastore, "exists", lambda name: name == "comms_posts")
    monkeypatch.setattr(datastore, "read", lambda name: df.copy())
    import master_photos
    monkeypatch.setattr(master_photos, "album_posts", lambda: [])


TEXT_POST = {"post_id": "T1", "channel": "#student-stories", "ts": "2026-12-01", "author": "x",
             "text": STORY, "photo_urls": "[]", "photo_file_ids": "[]", "n_photos": 0}
PHOTO_POST = {"post_id": "P1", "channel": "#field-photos", "ts": "2026-12-01", "author": "x",
              "text": "Visit", "photo_urls": "[]", "photo_file_ids": '["dc-1"]', "n_photos": 1}


def test_field_stream_shows_photo_posts_only_but_story_sync_reads_text_posts(monkeypatch):
    _posts(monkeypatch, [TEXT_POST, PHOTO_POST])
    assert [p["post_id"] for p in server._comms_posts()] == ["P1"]
    assert sorted(p["post_id"] for p in ss._story_posts()) == ["P1", "T1"]

    seen = []
    monkeypatch.setattr(ss, "_extract", lambda p: seen.append(p["post_id"]) or
                        [{"name": "Asha", "centre": "JNV Bundi", "outcome": "IIT Kanpur"}])
    monkeypatch.setattr(ss, "match_story", lambda name, centre, table=None: ("", "unmatched", []))
    monkeypatch.setattr(ss, "roster_table", lambda: None)
    with webdb._conn() as c:
        ss.ensure_tables()
        c.execute("DELETE FROM student_story_scan WHERE post_id='T1'")
    ss.sync_discord()
    assert seen == ["T1"]          # the photo post is a short #field-photos post: not a story candidate
    with webdb._conn() as c:
        assert c.execute("SELECT student_name FROM student_stories WHERE post_id='T1'").fetchone()[0] == "Asha"


# ---------------------------------------------------------------- 2. re-read a doc story's photos

def _drive_story(sid="drive:DOC:jnv-bundi-asha"):
    ss.ensure_tables()
    with webdb._conn() as c:
        c.execute("DELETE FROM student_story_photos WHERE story_id=?", (sid,))
        ss._upsert(c, {"story_id": sid, "source": "drive", "student_name": "Asha",
                       "story_text": "[Photo](https://drive.google.com/drive/folders/X)"})
        c.executemany("INSERT INTO student_story_photos (story_id, photo_id, source, hidden) VALUES (?,?,?,?)",
                      [(sid, "WRONG1", "doc_link", ""), (sid, "WRONG2", "doc_link", "1")])
    return sid


def test_reread_replaces_a_doc_storys_photos_hidden_ones_too(monkeypatch):
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    monkeypatch.setattr(server, "_drive_svc", lambda: object())
    monkeypatch.setattr(ss, "story_photos", lambda svc, text: (["RIGHT1", "sdocimg-DOC-0"], ["photo Z (Photo 1): HttpError"]))
    sid = _drive_story()
    out = ss.rereadStoryPhotos("a@x", sid)
    assert out["photos"] == ["/comms-img/RIGHT1", "/comms-img/sdocimg-DOC-0"]
    assert out["problems"] == [f"{sid}: photo Z (Photo 1): HttpError"]
    with webdb._conn() as c:
        got = sorted(tuple(r) for r in c.execute(
            "SELECT photo_id, source, IFNULL(hidden,'') FROM student_story_photos WHERE story_id=?", (sid,)))
    assert got == [("RIGHT1", "doc_link", ""), ("sdocimg-DOC-0", "doc_pasted", "")]


def test_reread_is_for_editors_and_doc_stories_only(monkeypatch):
    sid = _drive_story()
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        ss.rereadStoryPhotos("viewer@x", sid)
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    with webdb._conn() as c:
        ss._upsert(c, {"story_id": "discord:9:0", "source": "discord", "post_id": "9", "student_name": "Ravi"})
    with pytest.raises(ValueError):
        ss.rereadStoryPhotos("a@x", "discord:9:0")
    with pytest.raises(ValueError):
        ss.rereadStoryPhotos("a@x", "drive:nope")


def test_reread_is_registered_and_kept_off_the_connector():
    assert server.RPC["rereadStoryPhotos"] is ss.rereadStoryPhotos
    import agent_permissions
    assert agent_permissions.GROUP_OF["rereadStoryPhotos"] == "ai_jobs"


# ---------------------------------------------------------------- 3. roster over BigQuery REST

class _Resp:
    def __init__(self, body, status=200):
        self.status_code, self._body, self.text = status, body, str(body)

    def json(self):
        return self._body


class _BQ:
    """Fake BigQuery: the job isn't done on the first answer, then two pages."""
    FIELDS = {"fields": [{"name": "student_id"}, {"name": "name"}, {"name": "school"},
                         {"name": "centre"}, {"name": "last_year"}]}

    def __init__(self, total=3):
        self.total, self.gets = total, []

    def post(self, url, json=None, timeout=None):
        return _Resp({"jobReference": {"jobId": "J1", "location": "asia-south1"}, "jobComplete": False})

    def get(self, url, params=None, timeout=None):
        self.gets.append(dict(params))
        row = lambda i: {"f": [{"v": f"S{i}"}, {"v": f"Student {i}"}, {"v": "JNV Bundi"}, {"v": None}, {"v": "2025-2026"}]}
        if "pageToken" not in params:
            return _Resp({"jobComplete": True, "schema": self.FIELDS, "totalRows": str(self.total),
                          "rows": [row(1), row(2)], "pageToken": "p2"})
        return _Resp({"jobComplete": True, "schema": self.FIELDS, "totalRows": str(self.total), "rows": [row(3)]})


def test_roster_reads_every_page():
    bq = _BQ()
    names, rows = ss.fetch_roster(bq)
    assert names == ["student_id", "name", "school", "centre", "last_year"]
    assert [r[0] for r in rows] == ["S1", "S2", "S3"] and rows[0][3] == ""
    assert bq.gets[-1]["pageToken"] == "p2" and bq.gets[-1]["location"] == "asia-south1"


def test_a_short_roster_read_is_refused():
    with pytest.raises(RuntimeError, match="reports 5"):
        ss.fetch_roster(_BQ(total=5))
