"""Duplicate donor FILES: the tier rules, keeper choice, metadata inheritance, marking.

The rules were agreed against the Acme GIC set, so each test names the real case it guards.
The important half of this file is the NEGATIVE tests — a flat "same name = duplicate" rule
would mark genuinely different documents (three years of grant-request letters, two states'
proposals from one template, a .docx/.pdf draft+signed pair) for deletion.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import donor_file_dupes as dfd  # noqa: E402

DONOR = "Acme Insurance Limited"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    # marking snapshots the table to parquet+GCS on success; neither belongs in a test
    monkeypatch.setattr(webdb, "export_donor_files_to_parquet", lambda push=False: 0)
    webdb.ensure_schema()
    return p


def _add(fid, name, path, **kw):
    row = {"file_id": fid, "donor": DONOR, "acc_id": "ACC-ACM", "name": name,
           "mime": "application/pdf", "file_type": "PDF", "grant_id": "", "grant_source": "",
           "type_section": "", "sub_type": "", "fy": "", "fy_source": "", "description": "",
           "drive_url": "https://drive.google.com/file/d/" + fid + "/view", "orig_path": path,
           "review_status": "", "tag": "", "notes": "", "updated_by": "seed",
           "updated_at": webdb.now_iso()}
    row.update(kw)
    webdb.insert("donor_files", row)


def _marked():
    return {r["file_id"]: (r["review_status"], r["tag"])
            for r in webdb.rows("donor_files")
            if r["review_status"] in (dfd.STATUS_DUP, dfd.STATUS_KEEP)}


# --- positive: the three tiers we do auto-mark ------------------------------------------
def test_exact_path_marks_all_but_one(db):
    """`GRANT AGREEMENT - Avanti Fellows - Acme GIC _Oct 5.docx` twice at one path."""
    _add("K", "Agreement.docx", "/ACM/Yr 1/Agreement.docx", grant_id="ACM-SCH", fy="FY 2020-21")
    _add("C", "Agreement.docx", "/ACM/Yr 1/Agreement.docx")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 1
    assert _marked() == {"K": (dfd.STATUS_KEEP, ""), "C": (dfd.STATUS_DUP, "dup-of:K")}


def test_numeric_suffix_marked_across_folders(db):
    """D5: `Annexure_CSR Grant Agreement_FY 2022 23 (1).docx` — folder-independent."""
    _add("K", "Annexure.docx", "/ACM/Year 3/Scholarship/Annexure.docx", grant_id="ACM-SCH")
    _add("C", "Annexure (1).docx", "/ACM/Year 5/Coaching/Annexure (1).docx", grant_id="ACM-SCH")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 1 and _marked()["C"] == (dfd.STATUS_DUP, "dup-of:K")


def test_copy_of_marked_only_in_same_folder(db):
    """D4: `Copy of ACME GIC Monthly meeting June 2023` beside its original."""
    _add("K", "Deck.pdf", "/ACM/Year 4/Presentation/Deck.pdf", grant_id="ACM-SCH")
    _add("C", "Copy of Deck.pdf", "/ACM/Year 4/Presentation/Copy of Deck.pdf", grant_id="ACM-SCH")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 1 and _marked()["C"][0] == dfd.STATUS_DUP


def test_copy_of_in_another_folder_is_review_not_marked(db):
    """`Copy of AF036 2023-24.pdf` is an 80G receipt filed under a second grant year —
    possibly deliberate, so it goes to the review list and is never auto-marked."""
    _add("K", "AF036.pdf", "/ACM/Year 4/Scholarship/AF036.pdf", grant_id="ACM-SCH")
    _add("C", "Copy of AF036.pdf", "/ACM/Year 5/Coaching/Copy of AF036.pdf", grant_id="ACM-SCH")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 0 and _marked() == {}
    assert [x["tier"] for x in res["needs_human_review"]] == ["copy-marked-other-folder"]


# --- negative: what must never be marked ------------------------------------------------
def test_format_pair_never_marked(db):
    """D1: a .docx draft and its signed .pdf are both wanted."""
    _add("D", "letter.docx", "/ACM/Year 3/Grant request letter/letter.docx", grant_id="ACM-SCH")
    _add("P", "letter.pdf", "/ACM/Year 3/Grant request letter/letter.pdf", grant_id="ACM-SCH")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 0 and _marked() == {}


def test_same_name_different_year_never_marked(db):
    """D2: `Grant request letter_Scholarship project.docx` exists in Year 4, 5 and 6 —
    three different years' letters that share a filename."""
    for fid, yr in (("A", "Year 4 23-24"), ("B", "Year 5 (2024-25)"), ("C", "Year 6 (2025-2026)")):
        _add(fid, "Grant request letter.docx", f"/ACM/{yr}/Scholarship/Grant request letter.docx",
             grant_id="ACM-SCH")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 0 and _marked() == {}
    assert {x["tier"] for x in res["needs_human_review"]} == {"same-name"}


def test_same_name_different_project_never_marked(db):
    """D2: one CSR proposal template filed under Maharashtra and under Nagaland."""
    _add("M", "Proposal.pptx", "/ACM/Year 6/Maharashtra - Coaching/Proposal.pptx", grant_id="ACM-MHC")
    _add("N", "Proposal.pptx", "/ACM/Year 6/Nagaland - Coaching/Proposal.pptx", grant_id="ACM-NGL")
    assert dfd.mark("u", DONOR, apply=True)["marked"] == 0


def test_images_and_junk_excluded(db):
    """D6: student photos are reported separately, .DS_Store shouldn't be indexed at all."""
    _add("P1", "Monica Kipgen.JPG", "/ACM/visit/A/Monica Kipgen.JPG", mime="image/jpeg")
    _add("P2", "Monica Kipgen.JPG", "/ACM/visit/B/Monica Kipgen.JPG", mime="image/jpeg")
    _add("J1", ".DS_Store", "/ACM/visit/A/.DS_Store")
    _add("J2", ".DS_Store", "/ACM/visit/B/.DS_Store")
    assert dfd.mark("u", DONOR, apply=True)["marked"] == 0
    assert dfd.photo_report(DONOR)["redundant"] == 1
    assert {r["file_id"] for r in dfd.junk_rows()} == {"J1", "J2"}


# --- keeper choice, inheritance, idempotency --------------------------------------------
def test_keeper_is_the_best_tagged_row_and_inherits_what_it_lacks(db):
    """D9: the copy carried the real grant (the GIC `Copy of GIC CSR Grant Agreement…`
    case) — the keeper must absorb it before the copy is marked."""
    _add("K", "Deck.pdf", "/ACM/Year 4/Deck.pdf", grant_id="ACM-SCH", fy="FY 2023-24")
    _add("C", "Deck.pdf", "/ACM/Year 4/Deck.pdf", grant_id="?NEEDS-GRANT?",
         sub_type="Deck / presentation", type_section="Research")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 1 and res["keepers_enriched"] == 1
    keeper = webdb.one("donor_files", "file_id", "K")
    assert keeper["grant_id"] == "ACM-SCH"                  # not overwritten
    assert keeper["sub_type"] == "Deck / presentation"       # filled from the copy
    assert keeper["type_section"] == "Research"


def test_keeper_keeps_its_own_review_status(db):
    _add("K", "Deck.pdf", "/ACM/x/Deck.pdf", grant_id="ACM-SCH", review_status="Reviewed")
    _add("C", "Deck.pdf", "/ACM/x/Deck.pdf")
    dfd.mark("u", DONOR, apply=True)
    assert webdb.one("donor_files", "file_id", "K")["review_status"] == "Reviewed"


def test_dry_run_writes_nothing_and_apply_is_idempotent(db):
    _add("K", "Deck.pdf", "/ACM/x/Deck.pdf", grant_id="ACM-SCH")
    _add("C", "Deck.pdf", "/ACM/x/Deck.pdf")
    dry = dfd.mark("u", DONOR, apply=False)
    assert dry["would_mark"] == 1 and _marked() == {}
    assert dfd.mark("u", DONOR, apply=True)["marked"] == 1
    assert dfd.mark("u", DONOR, apply=True)["marked"] == 0     # nothing left to do
    assert len(_marked()) == 2


def test_an_already_marked_copy_is_never_promoted_to_keeper(db):
    """A re-run after someone reclassifies rows must not crown a "Duplicate — delete" row —
    the live file would end up tagged dup-of a row that is itself slated for deletion."""
    _add("K", "Deck.pdf", "/ACM/x/Deck.pdf")                       # no tags at all
    _add("C", "Deck.pdf", "/ACM/x/Deck.pdf", grant_id="ACM-SCH",   # richer, but already marked
         fy="FY 2023-24", review_status=dfd.STATUS_DUP, tag="dup-of:K")
    res = dfd.mark("u", DONOR, apply=True)
    assert res["marked"] == 0                                       # nothing left to mark
    assert webdb.one("donor_files", "file_id", "K")["review_status"] != dfd.STATUS_DUP


def test_donor_is_required(db):
    with pytest.raises(ValueError):
        dfd.mark("u", "", apply=False)
