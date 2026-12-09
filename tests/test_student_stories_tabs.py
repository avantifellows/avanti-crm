"""Student stories from a comms doc that keeps each centre in its own Google Docs tab.
Synthetic names only — no real student data.

Since late Oct 2026 Drive's markdown export of a tabbed doc runs the tabs together and drops
their titles, so the '# COE Bundi' heading the parser used to see is gone. The story id
includes the centre, so every story got a second, centre-less row (26 Oct 2026). The fix reads
the tab titles from the Docs API and folds each centre-less twin into its centred row.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import server  # noqa: E402
import student_stories as ss  # noqa: E402
import webdb  # noqa: E402

DOC_ID = "DOCtabbedxxxxxxxxxxxxxxxxx"

# What Drive's markdown export gives for a tabbed doc today: the instructions tab, then each
# centre tab's stories, with no '# <centre>' line anywhere.
TABBED_MD = """**Instructions for posting your students' stories**

1. A second tap on your school lists the student stories under it

#### Asha

Asha grew up in a village \\- far away.

#### Ravi  Test Student

Ravi's story.

#### Lila Mog (NEET)

Lila wants to be a doctor.

#### Asha

Another Asha, at another centre.
"""

TABS = [("Read this first - Instructions", []),
        ("COE Bundi", ["Asha", "Ravi  Test Student"]),
        ("COE Kohima (NEET)", ["Lila Mog (NEET)", "Asha"])]


def test_tabbed_doc_takes_each_centre_from_its_tab():
    got = ss.parse_story_doc(TABBED_MD, TABS)
    assert [(s["centre"], s["student_name"]) for s in got] == [
        ("JNV Bundi", "Asha"), ("JNV Bundi", "Ravi  Test Student"),
        ("JNV Kohima", "Lila Mog"), ("JNV Kohima", "Asha")]
    assert "village - far away" in got[0]["story_text"]


def test_tabbed_doc_without_tabs_has_no_centre():
    # The 26 Oct failure, pinned: this is what the export alone yields.
    assert {s["centre"] for s in ss.parse_story_doc(TABBED_MD)} == {""}


def test_old_heading_doc_still_wins_when_tabs_carry_no_centre():
    md = "# COE Bundi**\n\n#### Asha\n\nHer story.\n"
    got = ss.parse_story_doc(md, [("Tab 1", ["Asha"])])
    assert [(s["centre"], s["student_name"]) for s in got] == [("JNV Bundi", "Asha")]


class _Req:
    def __init__(self, v): self.v = v
    def execute(self): return self.v


def _para(style, text):
    return {"paragraph": {"paragraphStyle": {"namedStyleType": style},
                          "elements": [{"textRun": {"content": text + "\n"}}]}}


def _tab(title, *heads, children=()):
    return {"tabProperties": {"title": title},
            "documentTab": {"body": {"content": [_para("NORMAL_TEXT", "intro")] +
                                     [_para("HEADING_4", h) for h in heads]}},
            "childTabs": list(children)}


class _Docs:
    def __init__(self, doc=None, fail=False): self.doc, self.fail = doc, fail
    def documents(self): return self

    def get(self, documentId, includeTabsContent):
        if self.fail:
            raise RuntimeError("Docs API: 403")
        assert includeTabsContent is True
        return _Req(self.doc)


def test_doc_tabs_lists_headings_per_tab_and_child_tabs_inherit(monkeypatch):
    doc = {"tabs": [_tab("Read this first"),
                    _tab("COE Bundi", "Asha", children=[_tab("Asha's photos", "Ravi")]),
                    _tab("COE Kohima (NEET)", "Lila Mog")]}
    monkeypatch.setattr(ss, "_docs_svc", lambda svc: _Docs(doc))
    assert ss.doc_tabs(object(), DOC_ID) == [
        ("Read this first", []), ("COE Bundi", ["Asha"]), ("COE Bundi", ["Ravi"]),
        ("COE Kohima (NEET)", ["Lila Mog"])]


class _Files:
    def export(self, fileId, mimeType):
        return _Req(TABBED_MD.encode())


class _Drive:
    def files(self): return _Files()


@pytest.fixture
def drive(monkeypatch):
    monkeypatch.setattr(ss, "STORY_DOCS", [(DOC_ID, "Test stories doc")])
    monkeypatch.setattr(server, "_drive_svc", lambda: _Drive())
    monkeypatch.setattr(webdb, "log_change", lambda *a, **k: None)
    ss.ensure_tables()
    with webdb._conn() as c:
        c.execute("DELETE FROM student_stories")
        c.execute("DELETE FROM student_story_photos")


def _seed_doubled():
    """The prod state after 26 Oct: the centred row (manual match, one photo) and its
    centre-less twin (auto match, the same photo hidden plus one more)."""
    with webdb._conn() as c:
        for sid, centre, sid_, status in [
                (f"drive:{DOC_ID}:jnv-kohima-lila-mog", "JNV Kohima", "S1", "manual"),
                (f"drive:{DOC_ID}:lila-mog", "", "", "review")]:
            c.execute("INSERT INTO student_stories (story_id, source, student_name, centre, student_id, "
                      "match_status, match_candidates) VALUES (?,?,?,?,?,?,?)",
                      (sid, "drive", "Lila Mog", centre, sid_, status, "[]"))
        c.executemany("INSERT INTO student_story_photos (story_id, photo_id, source, hidden) VALUES (?,?,?,?)",
                      [(f"drive:{DOC_ID}:jnv-kohima-lila-mog", "P1", "doc_link", ""),
                       (f"drive:{DOC_ID}:lila-mog", "P1", "doc_link", "1"),
                       (f"drive:{DOC_ID}:lila-mog", "P2", "doc_link", "")])


def _drive_rows():
    with webdb._conn() as c:
        return {r["story_id"]: dict(r) for r in c.execute("SELECT * FROM student_stories WHERE source='drive'")}


def _photos(sid):
    with webdb._conn() as c:
        return {r["photo_id"]: r["hidden"] or "" for r in
                c.execute("SELECT photo_id, hidden FROM student_story_photos WHERE story_id=?", (sid,))}


def test_sync_drive_folds_the_centreless_twin_and_keeps_the_manual_match(drive, monkeypatch):
    monkeypatch.setattr(ss, "_docs_svc", lambda svc: _Docs({"tabs": [
        _tab("Read this first - Instructions"), _tab("COE Bundi", "Asha", "Ravi  Test Student"),
        _tab("COE Kohima (NEET)", "Lila Mog (NEET)", "Asha")]}))
    _seed_doubled()
    keep = f"drive:{DOC_ID}:jnv-kohima-lila-mog"

    out = ss.sync_drive()
    assert out["errors"] == [] and out["folded_twins"] == 1
    rows = _drive_rows()
    assert sorted(rows) == sorted([f"drive:{DOC_ID}:jnv-bundi-asha", f"drive:{DOC_ID}:jnv-bundi-ravi-test-student",
                                   keep, f"drive:{DOC_ID}:jnv-kohima-asha"])
    assert (rows[keep]["student_id"], rows[keep]["match_status"]) == ("S1", "manual")
    assert "doctor" in rows[keep]["story_text"]
    assert _photos(keep) == {"P1": "1", "P2": ""}            # the twin's hide carried over
    assert _photos(f"drive:{DOC_ID}:lila-mog") == {}

    assert ss.sync_drive()["folded_twins"] == 0               # idempotent
    assert sorted(_drive_rows()) == sorted(rows)


def test_twin_holding_the_manual_match_hands_it_over(drive):
    with webdb._conn() as c:
        c.execute("INSERT INTO student_stories (story_id, source, student_name, centre, match_status) "
                  "VALUES (?, 'drive', 'Asha', 'JNV Bundi', 'review')", (f"drive:{DOC_ID}:jnv-bundi-asha",))
        c.execute("INSERT INTO student_stories (story_id, source, student_name, centre, student_id, match_status, "
                  "match_candidates) VALUES (?, 'drive', 'Asha', '', 'S1', 'manual', '[{\"student_id\": \"S1\"}]')",
                  (f"drive:{DOC_ID}:asha",))
    pairs = ss.fold_drive_twins()                              # dry run: lists, writes nothing
    assert pairs == [{"drop": f"drive:{DOC_ID}:asha", "keep": f"drive:{DOC_ID}:jnv-bundi-asha",
                      "carry": ["match_candidates", "match_status", "student_id"], "photos": 0, "hidden": 0}]
    assert len(_drive_rows()) == 2
    ss.fold_drive_twins(apply=True)
    row = _drive_rows()[f"drive:{DOC_ID}:jnv-bundi-asha"]
    assert (row["student_id"], row["match_status"], len(_drive_rows())) == ("S1", "manual", 1)


def test_same_name_at_two_centres_is_left_alone(drive):
    with webdb._conn() as c:
        for sid, centre in [("jnv-bundi-asha", "JNV Bundi"), ("jnv-kohima-asha", "JNV Kohima"), ("asha", "")]:
            c.execute("INSERT INTO student_stories (story_id, source, student_name, centre) VALUES (?, 'drive', 'Asha', ?)",
                      (f"drive:{DOC_ID}:{sid}", centre))
    assert ss.fold_drive_twins(apply=True) == []
    assert len(_drive_rows()) == 3


def test_unreadable_tabs_skip_the_doc_instead_of_minting_twins(drive, monkeypatch):
    monkeypatch.setattr(ss, "_docs_svc", lambda svc: _Docs(fail=True))
    out = ss.sync_drive()
    assert out["stories"] == 0 and out["errors"][0]["doc_id"] == DOC_ID
    assert _drive_rows() == {}
