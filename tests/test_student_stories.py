"""Student stories: the Drive-doc parser, the roster matcher, the manual-match guarantee, and
the page module reaching the served shell. Synthetic names only — no real student data."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import server  # noqa: E402
import student_stories as ss  # noqa: E402
import webdb  # noqa: E402

DOC = """# Read this first - Instructions
1. Post on LinkedIn

# COE Bundi**
**

#### Asha

Asha grew up in a village \\- far away.

She is going to IIT Kanpur.

\\*\\*\\*

#### Ravi Test Student

Ravi's story.

# COE Kohima (NEET)

#### Lila Sample (NEET)

Lila wants to be a doctor.
"""

ROWS = [
    {"student_id": "S1", "name": "Asha ", "school": "JNV Bundi", "centre": "", "last_year": "2025-2026"},
    {"student_id": "S2", "name": "Ravi Test Student", "school": "JNV Bundi", "centre": "", "last_year": "2025-2026"},
    {"student_id": "S3", "name": "Ravi Sample", "school": "JNV Karauli", "centre": "", "last_year": "2020-2021"},
    {"student_id": "S4", "name": "Rahul", "school": "JNV Bundi", "centre": "", "last_year": "2025-2026"},
    {"student_id": "S5", "name": "Rahul Test", "school": "JNV Bundi", "centre": "", "last_year": "2024-2025"},
    {"student_id": "S6", "name": "Tshering Sample", "school": "JNV Kohima", "centre": "", "last_year": "2025-2026"},
    {"student_id": "S7", "name": "Noor Devi", "school": "JNV Banswara II", "centre": "JNV Bundi", "last_year": "2025-2026"},
    {"student_id": "12345", "name": "Meera Sample", "school": "JNV Kottayam", "centre": "", "last_year": "2025-2026"},
]
ROSTER = ss.index_roster([dict(r) for r in ROWS])


def _table():
    import pyarrow as pa
    import pyarrow.compute as pc
    t = pa.Table.from_pylist(ROWS)
    t = t.append_column("_lname", pc.utf8_lower(t["name"]))
    return t.append_column("_lplace", pc.utf8_lower(pc.binary_join_element_wise(t["school"], t["centre"], " ")))


def _editor(monkeypatch):
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    monkeypatch.setattr(webdb, "log_change", lambda *a, **k: None)
    monkeypatch.setattr(ss, "roster_table", _table)
    ss.ensure_tables()
    with webdb._conn() as c:
        c.execute("DELETE FROM student_stories")


def test_doc_parser_splits_by_centre_and_student():
    got = ss.parse_story_doc(DOC)
    assert [(s["centre"], s["student_name"]) for s in got] == [
        ("JNV Bundi", "Asha"), ("JNV Bundi", "Ravi Test Student"), ("JNV Kohima", "Lila Sample")]
    assert "IIT Kanpur" in got[0]["story_text"] and "Ravi" not in got[0]["story_text"]
    assert "village - far away" in got[0]["story_text"]


def test_unique_name_at_centre_is_matched():
    assert ss.match_one("Asha", "CoE Bundi", ROSTER)[:2] == ("S1", "matched")
    assert ss.match_one("Ravi Test Student", "JNV Bundi", ROSTER)[:2] == ("S2", "matched")


def test_near_spelling_matches():
    assert ss.match_one("Tsering Sample", "JNV Kohima", ROSTER)[:2] == ("S6", "matched")


def test_centre_matches_the_roster_centre_not_just_the_school():
    assert ss.match_one("Noor", "CoE Bundi", ROSTER)[:2] == ("S7", "matched")


def test_two_candidates_go_to_review_with_both_listed():
    sid, status, cands = ss.match_one("Rahul", "JNV Bundi", ROSTER)
    assert (sid, status) == ("", "review")
    assert {c["student_id"] for c in cands} == {"S4", "S5"}


def test_name_elsewhere_is_review_never_auto():
    sid, status, cands = ss.match_one("Ravi Sample", "JNV Kota", ROSTER)
    assert (sid, status) == ("", "review") and {c["student_id"] for c in cands} >= {"S3"}


def test_unknown_is_unmatched():
    assert ss.match_one("Nobody Here", "JNV Bundi", ROSTER)[:2] == ("", "unmatched")


def test_match_story_on_the_arrow_roster_agrees_with_the_full_index():
    for name, centre in [("Asha", "CoE Bundi"), ("Rahul", "JNV Bundi"), ("Ravi Sample", "JNV Kota"),
                         ("Tsering Sample", "JNV Kohima"), ("Nobody Here", "JNV Bundi")]:
        assert ss.match_story(name, centre, _table()) == ss.match_one(name, centre, ROSTER)


def test_manual_match_survives_rematch(monkeypatch):
    _editor(monkeypatch)
    with webdb._conn() as c:
        ss._upsert(c, {"story_id": "t:1", "source": "discord", "student_name": "Rahul", "centre": "JNV Bundi"})
    assert ss.rematch() == {"review": 1}
    ss.setStoryStudent("a@x", "t:1", "S5", "Rahul Test")
    assert ss.rematch() == {"manual": 1}
    with webdb._conn() as c:
        ss._upsert(c, {"story_id": "t:1", "source": "discord", "student_name": "Rahul", "centre": "JNV Bundi"})
        row = dict(c.execute("SELECT student_id, match_status FROM student_stories").fetchone())
    assert row == {"student_id": "S5", "match_status": "manual"}


def test_page_module_is_inlined_into_the_shell():
    server._INDEX_CACHE["mtime"] = None
    html, _ = server._index_html()
    assert "/* stories.js */" in html
    assert html.index("/* stories.js */") < html.rindex("</body>")


def test_unnamed_students_and_honorifics(monkeypatch):
    import llm_utils
    monkeypatch.setattr(llm_utils, "_llm_cached", lambda *a, **k: '{"students":[{"name":"an AIIMS student"},'
                        '{"name":"Ms. Chaitra"},{"name":"Asha","centre":"JNV Bundi"}]}')
    assert [s["name"] for s in ss._extract({"post_id": "p", "text": "x"})] == ["Chaitra", "Asha"]


def test_edit_rematches_and_survives_a_resync(monkeypatch):
    _editor(monkeypatch)
    with webdb._conn() as c:
        ss._upsert(c, {"story_id": "d:1", "source": "drive", "student_name": "Asha", "centre": ""})
    row = ss.editStory("a@x", "d:1", "Asha", "JNV Bundi", "IIT Kanpur")
    assert (row["student_id"], row["match_status"]) == ("S1", "matched")
    with webdb._conn() as c:   # the nightly re-parse brings the doc's old version back
        ss._upsert(c, {"story_id": "d:1", "source": "drive", "student_name": "Asha", "centre": ""})
        got = dict(c.execute("SELECT centre, outcome, student_id FROM student_stories").fetchone())
    assert got == {"centre": "JNV Bundi", "outcome": "IIT Kanpur", "student_id": "S1"}


def test_tag_a_post_with_a_student(monkeypatch):
    _editor(monkeypatch)
    monkeypatch.setattr(server, "_comms_posts", lambda: [{"post_id": "P1", "text": "Meera's win", "ts": "2026-09-01", "author": "x"}])
    ss.tagPostStudent("a@x", "P1", "12345")
    assert ss.tagPostStudent("a@x", "P1", "12345") == {"ok": True, "already": True}
    assert ss.listPostStudents("a@x") == {"P1": [{"story_id": "tag:P1:12345", "student_name": "Meera Sample",
                                                  "student_id": "12345", "match_status": "manual"}]}
    ss.removeStory("a@x", "tag:P1:12345")
    assert ss.listPostStudents("a@x") == {}


def test_drive_stories_cannot_be_removed(monkeypatch):
    import pytest
    _editor(monkeypatch)
    with webdb._conn() as c:
        ss._upsert(c, {"story_id": "d:2", "source": "drive", "student_name": "Asha"})
    with pytest.raises(ValueError):
        ss.removeStory("a@x", "d:2")


def test_search_by_name_and_id(monkeypatch):
    _editor(monkeypatch)
    names = [s["name"] for s in ss.searchStudents("a@x", "rahul", "JNV Bundi")["students"]]
    assert set(names) == {"Rahul", "Rahul Test"}
    assert [s["student_id"] for s in ss.searchStudents("a@x", "12345")["students"]] == ["12345"]


def test_story_photos_takes_student_photos_and_skips_consent_forms(monkeypatch):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("t.html", '<p>1. Name: Asha</p><p>6. Photo:</p><img src="images/a.jpg">'
                             '<p>7. Consent Form:</p><img src="images/b.jpg">'
                             '<a href="https://www.google.com/url?q=https://drive.google.com/file/d/CONSENTxxxxxxxxxxxxxxxxxxx/view">Consent form</a>'
                             '<a href="https://www.google.com/url?q=https://drive.google.com/file/d/PHOTOxxxxxxxxxxxxxxxxxxxxx/view">Photo 1</a>'
                             '<a href="https://www.google.com/url?q=https://drive.google.com/file/d/PDFxxxxxxxxxxxxxxxxxxxxxxx/view">Asha.pdf</a>')
        z.writestr("images/a.jpg", b"A")
        z.writestr("images/b.jpg", b"B")
    mimes = {"DOCxxxxxxxxxxxxxxxxxxxxxxx": "application/vnd.google-apps.document",
             "PHOTOxxxxxxxxxxxxxxxxxxxxx": "image/jpeg", "PDFxxxxxxxxxxxxxxxxxxxxxxx": "application/pdf",
             "CONSENTxxxxxxxxxxxxxxxxxxx": "image/jpeg"}

    class Req:
        def __init__(self, v): self.v = v
        def execute(self): return self.v

    class Files:
        def get(self, fileId, **k): return Req({"mimeType": mimes[fileId]})
        def export(self, fileId, mimeType): return Req(buf.getvalue())

    class Svc:
        def files(self): return Files()

    stored = []
    monkeypatch.setattr(server, "store_comms_thumb", lambda fid, raw: stored.append((fid, raw)))
    ids, problems = ss.story_photos(Svc(), "[Asha - Student Testimonials](https://docs.google.com/document/d/DOCxxxxxxxxxxxxxxxxxxxxxxx/edit)")
    assert problems == []
    assert ids == ["PHOTOxxxxxxxxxxxxxxxxxxxxx", "sdocimg-DOCxxxxxxxxxxxxxxxxxxxxxxx-0"]
    assert stored == [("sdocimg-DOCxxxxxxxxxxxxxxxxxxxxxxx-0", b"A")]


def test_photos_live_in_their_own_table(monkeypatch):
    _editor(monkeypatch)
    monkeypatch.setattr(server, "_comms_posts", lambda: [{"post_id": "P9", "text": "t", "photo_file_ids": '["F1","F2"]'}])
    monkeypatch.setattr(server, "_rows", lambda t: [])
    with webdb._conn() as c:
        c.execute("DELETE FROM student_story_photos")
        ss._upsert(c, {"story_id": "discord:P9:0", "source": "discord", "post_id": "P9", "student_name": "Asha"})
        ss._upsert(c, {"story_id": "d:9", "source": "drive", "student_name": "Ravi"})
        c.execute("INSERT INTO student_story_photos (story_id, photo_id, source) VALUES ('d:9','sdocimg-DOC-0','doc_pasted')")
    assert ss.sync_post_photos() == 2
    assert ss.sync_post_photos() == 0          # idempotent
    got = {r["story_id"]: r["photos"] for r in ss.listStudentStories("a@x")["rows"]}
    assert got == {"discord:P9:0": ["/comms-img/F1", "/comms-img/F2"], "d:9": ["/comms-img/sdocimg-DOC-0"]}
    ss.removeStoryPhoto("a@x", "discord:P9:0", "F1")
    assert ss.sync_post_photos() == 0          # a removed photo is not brought back
    got = {r["story_id"]: r["photos"] for r in ss.listStudentStories("a@x")["rows"]}
    assert got["discord:P9:0"] == ["/comms-img/F2"]
    ss.removeStory("a@x", "discord:P9:0")
    with webdb._conn() as c:
        assert c.execute("SELECT COUNT(*) FROM student_story_photos WHERE story_id='discord:P9:0'").fetchone()[0] == 0


def test_story_photos_follows_a_photo_folder_but_not_the_consent_folder(monkeypatch):
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("t.html", '<a href="https://drive.google.com/drive/folders/PHOTOSxxxxxxxxxxxxxxxxxxxx">Photos</a>'
                             '<a href="https://drive.google.com/drive/folders/FORMSxxxxxxxxxxxxxxxxxxxxx">Forms</a>')
    names = {"PHOTOSxxxxxxxxxxxxxxxxxxxx": "Asha photos", "FORMSxxxxxxxxxxxxxxxxxxxxx": "18. Consent Forms"}
    listing = {"PHOTOSxxxxxxxxxxxxxxxxxxxx": [{"id": "IMG1", "name": "a.jpg"}, {"id": "IMG2", "name": "consent scan.jpg"}],
               "FORMSxxxxxxxxxxxxxxxxxxxxx": [{"id": "FORM1", "name": "form.jpg"}]}

    class Req:
        def __init__(self, v): self.v = v
        def execute(self): return self.v

    class Files:
        def get(self, fileId, fields, **k):
            return Req({"mimeType": "application/vnd.google-apps.document"} if fields == "mimeType" else {"name": names[fileId]})
        def export(self, fileId, mimeType): return Req(buf.getvalue())
        def list(self, q, **k): return Req({"files": listing[q.split("'")[1]]})

    class Svc:
        def files(self): return Files()

    ids, problems = ss.story_photos(Svc(), "https://docs.google.com/document/d/DOCxxxxxxxxxxxxxxxxxxxxxxx/edit")
    assert (ids, problems) == (["IMG1"], [])
