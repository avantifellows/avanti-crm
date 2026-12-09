"""The promotion gate: two independent reads must agree at high confidence.

Why a gate at all — adjudicating 100 real disagreements gave model 76 / stored 16 / neither 8,
with the model's own confidence calibrated (high 84%, medium 56%, low 50%). So high confidence
is worth promoting, medium/low is a coin flip, and 84% still means one in six would be wrong —
hence a second independent read before anything touches type_section.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import donor_file_promote as P  # noqa: E402
import donor_file_classify as C  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    monkeypatch.setattr(webdb, "export_donor_files_to_parquet", lambda push=False: 0)
    webdb.ensure_schema()
    return p


def _add(fid, stored, t1, c1, t2, c2, name="f.pdf"):
    webdb.insert("donor_files", {
        "file_id": fid, "donor": "Sample Group", "acc_id": "ACC-G", "name": name,
        "mime": "application/pdf", "file_type": "PDF", "grant_id": "", "grant_source": "",
        "type_section": stored, "sub_type": "", "confidence": "", "class_note": "",
        "fy": "", "fy_source": "", "description": "d", "drive_url": "d/" + fid,
        "orig_path": "/Sample Group/" + name, "review_status": "", "tag": "", "notes": "",
        "llm_type": t1, "llm_confidence": c1, "llm_reason": "r", "llm_seen": "h",
        "llm2_type": t2, "llm2_confidence": c2, "llm2_seen": "h",
        "updated_by": "seed", "updated_at": webdb.now_iso()})


def _ids(rows):
    return {r["file_id"] for r in rows}


def test_two_agreeing_high_reads_are_promotable(db):
    _add("A", "Report / Update", "Financials", "high", "Financials", "high")
    rows, _ = P.eligible()
    assert _ids(rows) == {"A"} and rows[0]["new"] == "Financials"


def test_disagreeing_reads_are_held(db):
    _add("A", "Report / Update", "Financials", "high", "Due Diligence", "high")
    rows, why = P.eligible()
    assert not rows and why["the two reads disagree"] == 1


def test_medium_confidence_is_held_even_when_both_agree(db):
    """Medium was right 56% of the time in adjudication — a coin flip does not get to write."""
    _add("A", "Report / Update", "Financials", "medium", "Financials", "medium")
    rows, why = P.eligible()
    assert not rows and why["not high confidence in both"] == 1


def test_one_high_one_medium_is_held(db):
    _add("A", "Report / Update", "Financials", "high", "Financials", "medium")
    rows, why = P.eligible()
    assert not rows and why["not high confidence in both"] == 1


def test_a_missing_second_read_is_held(db):
    _add("A", "Report / Update", "Financials", "high", "", "")
    rows, why = P.eligible()
    assert not rows and why["second read not done"] == 1


def test_agreement_with_the_stored_type_is_not_a_change(db):
    _add("A", "Financials", "Financials", "high", "Financials", "high")
    rows, why = P.eligible()
    assert not rows and why["already correct"] == 1


def test_a_promotion_is_not_reverted_by_the_rule_classifier(db, monkeypatch):
    """Without llm-promote in the protected set, the next rule pass would undo every promotion —
    the failure that hit the Acme GIC backfill."""
    _add("A", "Report / Update", "Financials", "high", "Financials", "high",
         name="Fund Utilisation Statement.pdf")
    webdb.update_fields("donor_files", "file_id", "A", {"type_section": "Financials"})
    webdb.log("donor_files", "A", P.ACTION, "type_section: Report / Update -> Financials", "owner")
    assert "A" in C._human_edited_ids()
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "A")["type_section"] == "Financials"


def test_commit_on_agreement_alone_when_asked(db):
    """`--on-agreement` drops the high-confidence requirement: two independent reads landing on the
    same answer is real evidence even at medium. The count of non-high promotions is reported so
    the extra exposure is never invisible — adjudication put a single medium read at 56%."""
    _add("A", "Report / Update", "Financials", "medium", "Financials", "medium")
    assert not P.eligible()[0]                                   # default gate holds it
    rows, _ = P.eligible(require_high=False)
    assert {r["file_id"] for r in rows} == {"A"} and rows[0]["conf"] == "medium/medium"


def test_disagreeing_reads_are_flagged_not_written(db):
    """6.3% of the corpus gets a different answer from two identical prompts — the model's own
    instability floor. Those rows want a human, not a write."""
    _add("A", "Report / Update", "Financials", "high", "Due Diligence", "high")
    flags = P.disagreements()
    assert [f["file_id"] for f in flags] == ["A"]
    assert flags[0]["read1"] == "Financials" and flags[0]["read2"] == "Due Diligence"
    # and it is NOT promotable under either policy
    assert not P.eligible()[0] and not P.eligible(require_high=False)[0]


def test_a_flag_does_not_freeze_the_row(db):
    """Tagged, not given a review status: a review status freezes a row against every future pass,
    and a disagreement is a request to look, not a decision."""
    _add("A", "Report / Update", "Financials", "high", "Due Diligence", "high")
    webdb.update_fields("donor_files", "file_id", "A", {"tag": P.FLAG_TAG})
    r = webdb.one("donor_files", "file_id", "A")
    assert r["tag"] == P.FLAG_TAG and r["review_status"] == ""
    assert not P.disagreements(), "an already-flagged row is not re-flagged"


def test_a_human_owned_row_is_never_flagged(db):
    _add("A", "Report / Update", "Financials", "high", "Due Diligence", "high")
    webdb.update_fields("donor_files", "file_id", "A", {"review_status": "Reviewed"})
    assert not P.disagreements()


def test_a_tag_is_appended_never_overwritten(db):
    """`tag` is shared: the duplicate pass writes `dup-of:<keeper>` there, and PII sweeps write
    `pii-delete-from-drive`. Flagging used to assign the column flat, which would have cut a
    duplicate's link to the file that survives. It never did — `disagreements()` skips rows with a
    review status and every duplicate has one — but that is luck, not a guard."""
    assert P.add_tag({"tag": ""}, P.FLAG_TAG) == {"tag": P.FLAG_TAG}
    assert P.add_tag({"tag": "dup-of:KEEPER1"}, P.FLAG_TAG) == {
        "tag": "dup-of:KEEPER1; " + P.FLAG_TAG}
    assert P.add_tag({"tag": "dup-of:KEEPER1; " + P.FLAG_TAG}, P.FLAG_TAG) is None  # idempotent
    assert P.add_tag({}, P.SOFT_TAG) == {"tag": P.SOFT_TAG}


def test_an_already_flagged_row_is_not_reflagged_when_the_tag_is_compound(db):
    """The old check compared the whole column to the tag, so a row tagged
    "dup-of:X; model-disagreement" looked unflagged and was flagged again on every run."""
    _add("A", "Report / Update", "Financials", "high", "Due Diligence", "high")
    webdb.update_fields("donor_files", "file_id", "A",
                        {"tag": "dup-of:KEEPER1; " + P.FLAG_TAG})
    assert P.disagreements() == []


def test_on_agreement_reports_the_sub_high_rows_it_would_commit(db):
    """Committing on agreement alone promoted 207 near-coin-flips on 2026-08-05 and the count only
    printed after the write. eligible() must expose them so a dry run can show the exposure."""
    _add("A", "Report / Update", "Financials", "high", "Financials", "high")
    _add("B", "Report / Update", "Photos", "low", "Photos", "low")
    rows, _ = P.eligible(require_high=False)
    assert _ids(rows) == {"A", "B"}
    assert [r["file_id"] for r in rows if r["conf"] != "high/high"] == ["B"]


def test_a_disagreement_flag_is_cleared_once_the_reads_agree(db):
    """A disagreement is a question and a later read can answer it, but nothing removed the tag
    when that happened — 775 rows carried the flag while only 482 still disagreed, so 38% of what
    the queue asked a human to look at was already settled. A queue that accumulates stale entries
    stops being read."""
    _add("A", "Report / Update", "Financials", "high", "Financials", "high")   # settled
    _add("B", "Report / Update", "Financials", "high", "Due Diligence", "high")  # still split
    for fid in ("A", "B"):
        webdb.update_fields("donor_files", "file_id", fid, {"tag": P.FLAG_TAG})
    assert P.stale_flags() == ["A"]


def test_clearing_a_flag_keeps_the_other_tags(db):
    """The column also carries dup-of:<keeper> and pii-delete-from-drive — dropping the
    disagreement flag must not take them with it."""
    _add("A", "Report / Update", "Financials", "high", "Financials", "high")
    row = {"tag": f"dup-of:KEEPER1; {P.FLAG_TAG}; {P.SOFT_TAG}"}
    assert P.drop_tag(row, P.FLAG_TAG) == {"tag": f"dup-of:KEEPER1; {P.SOFT_TAG}"}
    assert P.drop_tag({"tag": P.FLAG_TAG}, P.FLAG_TAG) == {"tag": ""}
