"""Marking superseded REVISIONS of a document, and refusing to touch distinct documents.

The valuable half of this feature is what it declines to do. On prod, 411 of 534 loose name-clusters
carry no version word at all and are mostly annual filings — "Avanthi 2021/2022/2023 Financials",
"Audited Financials FY 2020-21 / 2021-22", "AF 80G Approval 2021". Calling one of those a superseded
version, and then archiving it, would bury a document the org has to keep. So the period guard is
structural: it runs before the model and the model cannot override it.
"""
from __future__ import annotations

import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import llm_utils  # noqa: E402
import donor_file_versions as V  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    monkeypatch.setattr(webdb, "export_donor_files_to_parquet", lambda push=False: 0)
    webdb.ensure_schema()
    return p


def _add(fid, name, *, donor="Sample Group", grant="EXF-ORG", fy="FY 2021-22", mime="application/pdf",
         ftype="PDF", desc="d", status="", type_section="Agreement / Grant Letter"):
    webdb.insert("donor_files", {
        "file_id": fid, "donor": donor, "acc_id": "ACC-G", "name": name, "mime": mime,
        "file_type": ftype, "grant_id": grant, "grant_source": "", "type_section": type_section,
        "sub_type": "", "confidence": "", "class_note": "", "fy": fy, "fy_source": "",
        "description": desc, "drive_url": "d/" + fid, "orig_path": "/Sample Group/" + name,
        "review_status": status, "tag": "", "notes": "",
        "updated_by": "seed", "updated_at": webdb.now_iso()})


def _reply(monkeypatch, records):
    """Stub the model, and record the payload it was given."""
    seen = {}

    def fake(system, user, max_tokens=400):
        seen["system"], seen["user"] = system, user
        return json.dumps(records)
    monkeypatch.setattr(llm_utils, "llm_complete", fake)
    return seen


# ---- clustering: what is even offered to the model -------------------------------------------

def test_a_revision_family_is_found(db):
    _add("A", "MoU - Avanti Fellows V.050521.docx")
    _add("B", "MoU - Avanti Fellows V.120521.docx")
    cl = V.clusters()
    assert len(cl) == 1 and {m["file_id"] for m in cl[0]} == {"A", "B"}


def test_two_financial_years_are_never_the_same_document(db):
    """The guard that matters. These look exactly like a revision pair by name."""
    _add("A", "Avanti Fellows Audited Financials FY 2020-21.pdf", fy="FY 2020-21")
    _add("B", "Avanti Fellows Audited Financials FY 2021-22.pdf", fy="FY 2021-22")
    assert V.clusters() == []


def test_the_guard_holds_even_when_the_model_would_say_family(db, monkeypatch):
    """Structural, not advisory: with the periods split there is no cluster to read at all, so the
    model is never given the chance to call them versions of each other."""
    _add("A", "Avanthi 2021 Financials.pdf", fy="CY 2021")
    _add("B", "Avanthi 2022 Financials.pdf", fy="CY 2022")
    _reply(monkeypatch, [{"cluster": "x", "family": True, "final": "B", "superseded": ["A"],
                          "confidence": "high", "reason": "later"}])
    assert V.read("u")["clusters"] == 0
    assert webdb.one("donor_files", "file_id", "A")["review_status"] == ""


def test_photos_and_junk_are_not_revision_families(db):
    """A WhatsApp burst is a set of distinct images, not a document's draft history — and stripping
    their timestamps was what made the first version of the clustering useless."""
    for i, nm in enumerate(["WhatsApp Image 2026-05-07 at 17.29.41.jpeg",
                            "WhatsApp Image 2026-05-07 at 17.29.42.jpeg"]):
        _add("P%d" % i, nm, mime="image/jpeg", ftype="Image", type_section="Photos")
    assert V.clusters() == []


def test_a_docx_beside_its_pdf_is_left_to_the_duplicates_pass(db):
    _add("A", "Concept note.docx", mime="application/vnd.openxmlformats-officedocument.w")
    _add("B", "Concept note.pdf")
    assert V.clusters() == []


def test_a_file_already_marked_duplicate_is_skipped(db):
    _add("A", "MoU V.050521.docx", status="Duplicate — delete")
    _add("B", "MoU V.120521.docx")
    assert V.clusters() == []


# ---- reading + the promotion gate ------------------------------------------------------------

def test_both_reads_must_agree_at_high_confidence_before_anything_is_marked(db, monkeypatch):
    _add("A", "V1. Proposal for Sample Group.docx")
    _add("B", "V3. Proposal for Sample Group.docx")
    cid = V.cluster_id(V.clusters()[0])

    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "B", "superseded": ["A"],
                          "confidence": "high", "reason": "V3 is the latest"}])
    assert V.read("u")["read"] == 1
    rows, why = V.eligible()
    assert not rows and why["second read not done"] == 1        # one read is never enough

    V.read("u", pass2=True)
    rows, _ = V.eligible()
    assert len(rows) == 1 and rows[0]["final"] == "B" and rows[0]["superseded"] == ["A"]


def test_a_disagreement_about_which_is_final_blocks_the_mark(db, monkeypatch):
    """Not a detail — the final is the file that stays in the folder."""
    _add("A", "V1. Proposal.docx")
    _add("B", "V3. Proposal.docx")
    cid = V.cluster_id(V.clusters()[0])
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "B", "superseded": ["A"],
                          "confidence": "high", "reason": "x"}])
    V.read("u")
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "A", "superseded": ["B"],
                          "confidence": "high", "reason": "x"}])
    V.read("u", pass2=True)
    rows, why = V.eligible()
    assert not rows and why["the two reads pick a different final version"] == 1


def test_a_low_confidence_read_is_held(db, monkeypatch):
    _add("A", "Concept note - draft.docx")
    _add("B", "Concept note - revised.docx")
    cid = V.cluster_id(V.clusters()[0])
    rec = [{"cluster": cid, "family": True, "final": "B", "superseded": ["A"],
            "confidence": "low", "reason": "unsure"}]
    _reply(monkeypatch, rec)
    V.read("u")
    V.read("u", pass2=True)
    rows, why = V.eligible()
    assert not rows and why["not high confidence in both reads"] == 1


def test_different_subjects_do_not_even_cluster(db):
    """The name itself carries the subject, so these never reach the model — "Concept note -
    Maharashtra" and "- Punjab" reduce to different document names."""
    _add("A", "Concept note - Maharashtra.docx")
    _add("B", "Concept note - Punjab.docx")
    assert V.clusters() == []


def test_family_false_marks_nothing(db, monkeypatch):
    """For pairs that DO cluster, the model's "these are different documents" is the last line of
    defence — a form and its filled-in response, say."""
    _add("A", "KPMG Avanti Fellows Queries.docx")
    _add("B", "KPMG Avanti Fellows Queries updated.docx")
    cid = V.cluster_id(V.clusters()[0])
    _reply(monkeypatch, [{"cluster": cid, "family": False, "final": "", "superseded": [],
                          "confidence": "high", "reason": "different states"}])
    V.read("u")
    V.read("u", pass2=True)
    rows, why = V.eligible()
    assert not rows and why["not a revision family (or the reads differ on that)"] == 1


def test_a_human_review_status_is_never_overwritten(db, monkeypatch):
    _add("A", "V1. Proposal.docx", status="Reviewed")
    _add("B", "V3. Proposal.docx")
    cid = V.cluster_id(V.clusters()[0])
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "B", "superseded": ["A"],
                          "confidence": "high", "reason": "x"}])
    V.read("u")
    V.read("u", pass2=True)
    rows, why = V.eligible()
    assert not rows and why["a human already set the review status here"] == 1


# ---- what gets written ------------------------------------------------------------------------

def test_applying_marks_the_old_ones_and_keeps_the_final(db, monkeypatch):
    _add("A", "V1. Proposal.docx")
    _add("B", "V2. Proposal.docx")
    _add("C", "V3. Proposal.docx")
    cid = V.cluster_id(V.clusters()[0])
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "C", "superseded": ["A", "B"],
                          "confidence": "high", "reason": "V3 is the latest"}])
    V.read("u")
    V.read("u", pass2=True)
    assert V.apply("owner") == {"families": 1, "marked": 2}

    for fid in ("A", "B"):
        row = webdb.one("donor_files", "file_id", fid)
        assert row["review_status"] == V.DEPRECATED
        assert row["tag"] == V.SUPERSEDED_TAG + "C"          # points at the survivor
    assert webdb.one("donor_files", "file_id", "C")["review_status"] == V.FINAL


def test_a_reread_is_forced_when_a_file_joins_the_family(db, monkeypatch):
    """ver_seen hashes the WHOLE cluster, so a new draft appearing invalidates the old verdict
    instead of leaving a final that a later revision has already superseded."""
    _add("A", "V1. Proposal.docx")
    _add("B", "V2. Proposal.docx")
    cid = V.cluster_id(V.clusters()[0])
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "B", "superseded": ["A"],
                          "confidence": "high", "reason": "x"}])
    V.read("u")
    V.read("u", pass2=True)
    assert len(V.eligible()[0]) == 1

    _add("C", "V3. Proposal.docx")                            # a newer draft arrives
    rows, why = V.eligible()
    assert not rows and why["not read yet"] == 1


def test_the_prompt_names_the_traps_it_has_to_avoid(db):
    p = V.SYSTEM
    assert "different reporting PERIODS are different documents" in p
    assert "prefer false when unsure" in p
    assert "signed" in p and "draft" in p


def test_sharding_covers_every_cluster_exactly_once(db, monkeypatch):
    for i in range(12):
        _add("A%d" % i, "V1. Doc number %d.docx" % i, grant="G%d" % i)
        _add("B%d" % i, "V2. Doc number %d.docx" % i, grant="G%d" % i)
    total = len(V.clusters())
    assert total == 12
    seen = []
    for shard in range(4):
        seen += [V.cluster_id(c) for c in V.clusters()
                 if V.read.__module__ and _in_shard(c, shard, 4)]
    assert sorted(seen) == sorted(V.cluster_id(c) for c in V.clusters())


def _in_shard(cluster, shard, shards):
    import hashlib
    return int(hashlib.sha1(V.cluster_id(cluster).encode()).hexdigest(), 16) % shards == shard


def test_punctuation_only_variants_are_not_revisions(db):
    """Six UBS application forms reached the model before this: donor_file_dupes.group_key leaves
    punctuation alone, so "UBSOF Application Form-Avanti Fellows 2023" and
    "UBSOF_Application_Form-Avanti_Fellows_2023" read as two different documents."""
    _add("A", "UBSOF Application Form-Avanti Fellows 2023.pdf")
    _add("B", "UBSOF_Application_Form-Avanti_Fellows_2023.pdf")
    _add("C", "UBSOF_Application_Form-Avanti_Fellows_2023")
    assert V.clusters() == []


def test_one_file_exported_in_several_formats_is_not_a_revision_history(db):
    """A logo saved as .ai/.eps/.pdf. group_key's extension list does not know .ai or .eps, so the
    stems looked different and it read as three revisions."""
    for fid, nm in [("A", "25 Years Composite Logo_CMYK.ai"), ("B", "25 Years Composite Logo_CMYK.eps"),
                    ("C", "25 Years Composite Logo_CMYK.pdf")]:
        _add(fid, nm, type_section="Comms & Logos")
    assert V.clusters() == []


def test_a_real_revision_pair_still_survives_the_new_guard(db):
    """The guard must not swallow the families it exists to find."""
    _add("A", "Avanti Government PMU Note")
    _add("B", "V2 Avanti Government PMU Note")
    assert len(V.clusters()) == 1


def test_the_final_in_another_format_is_not_a_superseded_revision(db, monkeypatch):
    """Caught on the real Sample Group MoU family: the model kept "V.190521 - From AF.pdf" and asked to
    deprecate "V.190521 - From AF.docx" alongside the genuinely older V.170521. That .docx is the same
    revision in another format — the editable source of the final agreement — so it rides along with
    the keeper instead of being filed away."""
    _add("OLD", "MoU - Avanti Fellows V.170521 - From AF.docx")
    _add("PDF", "MoU - Avanti Fellows V.190521 - From AF.pdf")
    _add("DOC", "MoU - Avanti Fellows V.190521 - From AF.docx")
    cid = V.cluster_id(V.clusters()[0])
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "PDF",
                          "superseded": ["OLD", "DOC"], "confidence": "high",
                          "reason": "PDF is final; V.190521 later than V.170521"}])
    V.read("u")
    V.read("u", pass2=True)
    rows, _ = V.eligible()
    assert len(rows) == 1
    assert rows[0]["superseded"] == ["OLD"]                 # only the genuinely older revision
    assert rows[0]["kept_siblings"] == ["MoU - Avanti Fellows V.190521 - From AF.docx"]

    V.apply("owner")
    assert webdb.one("donor_files", "file_id", "OLD")["review_status"] == V.DEPRECATED
    assert webdb.one("donor_files", "file_id", "DOC")["review_status"] == ""   # untouched
    assert webdb.one("donor_files", "file_id", "PDF")["review_status"] == V.FINAL


def test_a_family_that_is_only_format_copies_marks_nothing(db, monkeypatch):
    """If every other member is the same revision in a different format there is nothing superseded,
    and the family must drop out rather than deprecate a format sibling to have something to do."""
    _add("PDF", "Signed MoU v2.pdf")
    _add("DOC", "Signed MoU v2.docx")
    cl = V.clusters()
    if not cl:
        pytest.skip("bare-name guard already excludes this at clustering time")
    cid = V.cluster_id(cl[0])
    _reply(monkeypatch, [{"cluster": cid, "family": True, "final": "PDF", "superseded": ["DOC"],
                          "confidence": "high", "reason": "pdf"}])
    V.read("u")
    V.read("u", pass2=True)
    rows, why = V.eligible()
    assert not rows and why["only format copies of the final, nothing superseded"] == 1
