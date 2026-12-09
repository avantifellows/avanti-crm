"""contact_profile: link stored LinkedIn files to a contact, fill education / roles from the PDF, serve
the files only to a signed-in user."""
import pytest

import contact_profile as cp

from tests.conftest import USER  # noqa: E402


@pytest.fixture
def bucket(monkeypatch):
    import gcs_sync
    store = {}
    monkeypatch.setattr(gcs_sync, "pull_bytes", lambda key: store.get(key))
    monkeypatch.setattr(cp, "pdf_text", lambda data: "Education IIT Bombay ... Experience Sample Capital ...")
    monkeypatch.setattr(cp, "parse_profile", lambda text, name="": {
        "education": "IIT Bombay (BTech, CS)", "work_history": "Quant, Sample Capital (2021-)"})
    return store


def _row(cid):
    import webdb
    with webdb._conn() as c:
        return dict(c.execute("SELECT * FROM contacts WHERE contact_id=?", (cid,)).fetchone())


def test_ingest_links_files_and_fills_blanks(crm_full, bucket):
    bucket["contact-assets/C-1/photo.jpg"] = b"jpg"
    bucket["contact-assets/C-1/linkedin.pdf"] = b"%PDF"
    r = cp.ingestContactProfile(USER, "C-1")
    row = _row("C-1")
    assert row["photo"].startswith("/contact-asset/C-1/photo.jpg?v=")
    assert row["profile_pdf"].startswith("/contact-asset/C-1/linkedin.pdf?v=")
    assert row["education"] == "IIT Bombay (BTech, CS)" and sorted(r["filled"]) == ["education", "work_history"]


def test_ingest_never_overwrites_typed_fields(crm_full, bucket):
    import webdb
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET education='Typed by hand' WHERE contact_id='C-1'")
    bucket["contact-assets/C-1/linkedin.pdf"] = b"%PDF"
    r = cp.ingestContactProfile(USER, "C-1")
    assert _row("C-1")["education"] == "Typed by hand" and r["filled"] == ["work_history"]


def test_ingest_with_nothing_stored_changes_nothing(crm_full, bucket):
    assert cp.ingestContactProfile(USER, "C-1") == {"contact_id": "C-1", "photo": "", "profile_pdf": "", "filled": []}


@pytest.mark.parametrize("cid,name", [("../etc", "photo.jpg"), ("C-1", "secrets.txt")])
def test_bad_ids_and_names_are_refused(cid, name):
    with pytest.raises(ValueError):
        cp._check(cid, name)


def test_route_needs_a_login(crm_full, bucket, monkeypatch):
    import server
    from fastapi.testclient import TestClient
    bucket["contact-assets/C-1/photo.jpg"] = b"jpg-bytes"
    monkeypatch.setattr(server, "_user", lambda req: "")
    assert TestClient(server.app).get("/contact-asset/C-1/photo.jpg").status_code in (302, 303, 307, 401, 403)
    monkeypatch.setattr(server, "_user", lambda req: USER)
    r = TestClient(server.app).get("/contact-asset/C-1/photo.jpg")
    assert r.status_code == 200 and r.content == b"jpg-bytes"


def test_ingest_is_editor_only_and_fields_are_on_the_form():
    import server
    assert "ingestContactProfile" in server.RPC and "ingestContactProfile" not in server._READ_OK
    names = [f["name"] for f in server.SCHEMA["Contacts"]["fields"]]
    assert "education" in names and "work_history" in names


# ---- 15 Oct 2026 display bug: the model answered with objects, and str() of them was stored
def test_object_items_become_plain_lines(monkeypatch):
    import llm_utils
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: (
        '{"education": [{"Institution": "IIT Bombay", "degree": "Dual degree", "years": "2006 - 2011"}],'
        ' "work_history": [{"Title": "Engineer", "Organisation": "Sample Capital", "start-end": "April 2026 - Present"}],'
        ' "summary": "An engineer at Sample Capital.  IIT Bombay."}'))
    out = cp.parse_profile("text", "Jane Doe")
    assert out["education"] == "IIT Bombay (Dual degree, 2006 - 2011)"
    assert out["work_history"] == "Engineer, Sample Capital (April 2026 - Present)"
    assert out["summary"] == "An engineer at Sample Capital. IIT Bombay."


@pytest.mark.parametrize("raw,want", [
    ("Engineer — Sample Capital · Full-time — Apr 2026 - Present · 6 mos — New York City Metropolitan Area · On-site", "Engineer"),
    ("Sample Capital — Full-time · 6 yrs — New York, United States · On-site — Head of EqVol QD", "Head of EqVol QD"),
    ("Sample Capital Securities — 9 yrs 9 mos — FPGA Engineer — Aug 2025 - Present · 1 yr 2 mos", "FPGA Engineer"),
    ("HOC Inc. — Full-time · 7 yrs 3 mos — Mumbai, Maharashtra, India — Associate Manager", "Associate Manager"),
    ("Risk Manager, Fixed Income & Macro — Sample Capital · Full-time — Nov 2019 - Present · 6 yrs 11 mos — New York, NY",
     "Risk Manager, Fixed Income & Macro"),
    ("Founder", "Founder"),                       # an ordinary title is left alone
    ("Partner — Strategy", "Partner — Strategy"),  # no '·', not a LinkedIn line
])
def test_clean_title(raw, want):
    assert cp.clean_title(raw) == want


def test_repair_fixes_stored_rows_and_is_idempotent(crm_full):
    import webdb
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET job_title=?, work_history=? WHERE contact_id='C-1'",
                  ("Engineer — Sample Capital · Full-time — Apr 2026 - Present · 6 mos",
                   "{'Title': 'Engineer', 'Organisation': 'Sample Capital', 'start-end': 'April 2026 - Present'}\nPlain, Elsewhere (2019)"))
    assert len(cp.repair(apply=False)) == 2 and _row("C-1")["job_title"].startswith("Engineer —")   # dry run writes nothing
    cp.repair()
    r = _row("C-1")
    assert r["job_title"] == "Engineer"
    assert r["work_history"] == "Engineer, Sample Capital (April 2026 - Present)\nPlain, Elsewhere (2019)"
    assert cp.repair() == []


def test_ingest_drafts_a_summary_only_when_blank(crm_full, bucket, monkeypatch):
    monkeypatch.setattr(cp, "parse_profile", lambda text, name="": {"summary": "Drafted from the PDF."})
    bucket["contact-assets/C-1/linkedin.pdf"] = b"%PDF"
    assert cp.ingestContactProfile(USER, "C-1")["filled"] == ["profile_summary"]
    assert _row("C-1")["profile_summary"] == "Drafted from the PDF."


def test_summary_prompt_asks_for_the_name_not_pronouns(monkeypatch):
    """A profile does not say which pronouns someone uses; the drafted summary must not guess."""
    import llm_utils
    seen = {}
    monkeypatch.setattr(llm_utils, "llm_complete", lambda system, prompt, **k: seen.setdefault("p", prompt) and "{}")
    cp.parse_profile("text", "Asha Guest")
    assert "first name only" in seen["p"] and "no he, she" in seen["p"]


# ---- 15 Oct 2026: education dropped for long profiles. LinkedIn's export puts Education after
# every role, and the prompt cut the text at 12,000 chars, so the model never saw it.
def _long_profile():
    roles = "".join(f"Role {i}\nExample Corp {i}\nJanuary 2000 - December 2001 (2 years)\n"
                    + "Built and ran things for a long while. " * 20 + "\n" for i in range(40))
    return ("Contact\nJane Example\nSummary\nTop Skills\nA builder of things.\nExperience\n" + roles
            + "Education\nExample Institute of Technology\nMS, Computer Science · (1981 - 1983)\n"
            + "Example State College\nBA, Economics\nPage 9 of 9")


def test_long_profile_keeps_its_education_section(monkeypatch):
    import llm_utils
    text = _long_profile()
    assert len(text) > 30000 and text.index("Education\n") > 12000
    seen = {}
    monkeypatch.setattr(llm_utils, "llm_complete", lambda system, prompt, **k: (
        seen.setdefault("prompt", prompt) and
        '{"education": ["Example Institute of Technology (MS, Computer Science, 1981 - 1983)"],'
        ' "work_history": ["Role 0, Example Corp 0"], "summary": "x"}'))
    out = cp.parse_profile(text, "Jane Example")
    p = seen["prompt"]
    assert "Example Institute of Technology" in p and "Example State College" in p
    assert "Role 0\nExample Corp 0" in p                       # newest roles still there
    assert out["education"].startswith("Example Institute of Technology")


def test_clip_leaves_short_text_and_textless_education_alone():
    assert cp._clip("Experience\nRole\nEducation\nX") == "Experience\nRole\nEducation\nX"
    long = "Experience\n" + "y" * 50000
    assert cp._clip(long) == long[:cp._MAX_CHARS]
    clipped = cp._clip(_long_profile())
    assert len(clipped) <= cp._MAX_CHARS and clipped.endswith("Page 9 of 9")


def test_clean_title_skips_a_work_mode():
    assert cp.clean_title("Sample Capital — Full-time · 6 yrs 11 mos — On-site — Site Reliability Engineer") == "Site Reliability Engineer"
