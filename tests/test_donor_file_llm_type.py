"""Reading donor files with the model: verdicts stay off type_section, and the pass resumes.

Rules hit their ceiling on the agreement family (see donor_file_llm_type's docstring), so the
model reads instead. The properties that matter are containment and resumability — a bad model
run must not be able to damage the stored classification, and a long run must be cheap to
repeat.
"""
import json
import os
import re
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import llm_utils  # noqa: E402
import donor_file_llm_type as L  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return p


def _add(fid, name, desc, type_section="Agreement / Grant Letter", **kw):
    row = {"file_id": fid, "donor": "Sample Group", "acc_id": "ACC-G", "name": name,
           "mime": "application/pdf", "file_type": "PDF", "grant_id": "", "grant_source": "",
           "type_section": type_section, "sub_type": "", "confidence": "", "class_note": "",
           "fy": "", "fy_source": "", "description": desc, "drive_url": "d/" + fid,
           "orig_path": "/Sample Group/FY 24-25/" + name, "review_status": "", "tag": "", "notes": "",
           "llm_type": "", "llm_confidence": "", "llm_reason": "", "llm_seen": "",
           "updated_by": "seed", "updated_at": webdb.now_iso()}
    row.update(kw)
    webdb.insert("donor_files", row)


def _reply(monkeypatch, verdicts):
    """Stub the model with a fixed reply, and record what it was asked."""
    seen = {}

    def fake(system, user, max_tokens=400):
        seen["system"], seen["user"] = system, user
        return json.dumps(verdicts)
    monkeypatch.setattr(llm_utils, "llm_complete", fake)
    return seen


def test_a_verdict_never_touches_the_stored_type(db, monkeypatch):
    """The whole containment property: a bad run must not be able to damage type_section."""
    _add("A", "MoU.pdf", "A Memorandum of Understanding with a donor.")
    _reply(monkeypatch, [{"id": "A", "type": "Photos", "confidence": "high", "reason": "nonsense"}])
    L.run("u")
    row = webdb.one("donor_files", "file_id", "A")
    assert row["type_section"] == "Agreement / Grant Letter"   # untouched
    assert row["llm_type"] == "Photos" and row["llm_confidence"] == "high"


def test_a_second_run_costs_nothing(db, monkeypatch):
    _add("A", "MoU.pdf", "A Memorandum of Understanding with a donor.")
    _reply(monkeypatch, [{"id": "A", "type": "MoU", "confidence": "high", "reason": "x"}])
    assert L.run("u")["read"] == 1
    calls = []
    monkeypatch.setattr(llm_utils, "llm_complete",
                        lambda s, u, max_tokens=400: calls.append(1) or "[]")
    assert L.run("u")["candidates"] == 0 and not calls


def test_a_changed_description_is_re_read(db, monkeypatch):
    _add("A", "MoU.pdf", "first description")
    _reply(monkeypatch, [{"id": "A", "type": "MoU", "confidence": "high", "reason": "x"}])
    L.run("u")
    webdb.update_fields("donor_files", "file_id", "A", {"description": "a completely new read"})
    _reply(monkeypatch, [{"id": "A", "type": "Photos", "confidence": "high", "reason": "y"}])
    assert L.run("u")["read"] == 1
    assert webdb.one("donor_files", "file_id", "A")["llm_type"] == "Photos"


def test_files_with_no_description_are_now_READ(db, monkeypatch):
    """They used to be skipped, which is exactly why they were the last rows still typed by
    keyword fallbacks. The model is the only classifier now, so it must answer for them from the
    name, path and mime — and the payload carries an empty description rather than the
    "(no extractable text)" placeholder, which is noise to a reader."""
    _add("A", "scan.pdf", "")
    _add("B", "clip.mp4", "(no extractable text)")
    seen = _reply(monkeypatch, [{"id": "A", "type": "Other", "confidence": "low", "reason": "x"},
                                {"id": "B", "type": "Photos", "confidence": "low", "reason": "y"}])
    res = L.run("u")
    assert res["candidates"] == 2 and res["read"] == 2
    assert "(no extractable" not in seen["user"]
    assert webdb.one("donor_files", "file_id", "B")["llm_type"] == "Photos"


def test_the_payload_carries_the_full_path_mime_and_donor(db, monkeypatch):
    """The keyword layers used all of these; with them retired, the prompt needs them."""
    _add("A", "896.pdf", "", orig_path="/ACME GIC/Yr 2 (2021-22) /MoUs and FY docs/"
                                      "Laptop and chromebook shipments/896.pdf")
    seen = _reply(monkeypatch, [{"id": "A", "type": "Invoice / Bill", "confidence": "high", "reason": "x"}])
    L.run("u")
    assert "Laptop and chromebook shipments" in seen["user"]
    assert "MoUs and FY docs" in seen["user"], "the FULL path, not just the leaf folder"
    assert "application/pdf" in seen["user"]
    assert "Sample Group" in seen["user"]


def test_a_rename_or_refile_forces_a_re_read(db, monkeypatch):
    """The verdict now comes from name + path + description, so hashing the description alone
    would leave a renamed or re-filed file carrying a verdict about its old identity."""
    _add("A", "x.pdf", "a description", orig_path="/D/old/x.pdf")
    _reply(monkeypatch, [{"id": "A", "type": "Other", "confidence": "low", "reason": "x"}])
    L.run("u")
    assert L.run("u")["candidates"] == 0
    webdb.update_fields("donor_files", "file_id", "A", {"orig_path": "/D/Invoices/x.pdf"})
    assert L.run("u")["candidates"] == 1


def test_a_type_outside_the_vocabulary_is_ignored(db, monkeypatch):
    _add("A", "MoU.pdf", "A memorandum.")
    _reply(monkeypatch, [{"id": "A", "type": "Invented Type", "confidence": "high", "reason": "x"}])
    assert L.run("u")["read"] == 0
    assert webdb.one("donor_files", "file_id", "A")["llm_type"] == ""


def test_a_failed_batch_does_not_sink_the_run(db, monkeypatch):
    _add("A", "MoU.pdf", "A memorandum.")

    def boom(system, user, max_tokens=400):
        raise RuntimeError("model unavailable")
    monkeypatch.setattr(llm_utils, "llm_complete", boom)
    res = L.run("u")
    assert res["failed"] == 1 and res["read"] == 0
    assert webdb.one("donor_files", "file_id", "A")["llm_seen"] == ""   # retried next time


def test_a_fenced_json_reply_is_parsed(db, monkeypatch):
    _add("A", "MoU.pdf", "A memorandum.")
    monkeypatch.setattr(llm_utils, "llm_complete", lambda s, u, max_tokens=400:
                        '```json\n[{"id":"A","type":"MoU","confidence":"high","reason":"x"}]\n```')
    assert L.run("u")["read"] == 1
    assert webdb.one("donor_files", "file_id", "A")["llm_type"] == "MoU"


def test_the_prompt_teaches_the_traps_that_broke_the_rules(db, monkeypatch):
    _add("A", "MoU.pdf", "A memorandum.")
    seen = _reply(monkeypatch, [{"id": "A", "type": "MoU", "confidence": "low", "reason": "x"}])
    L.run("u")
    sys_prompt = seen["system"].lower()
    assert "titled" in sys_prompt and "memorandum of understanding" in sys_prompt
    assert "signed or issued" in sys_prompt          # counterparty, not who is mentioned
    assert "issued to the donor" in sys_prompt       # 80G vs vendor invoice


def test_report_counts_disagreements(db, monkeypatch):
    _add("A", "a.pdf", "desc a", type_section="Agreement / Grant Letter")
    _add("B", "b.pdf", "desc b", type_section="Photos")
    _reply(monkeypatch, [{"id": "A", "type": "Photos", "confidence": "medium", "reason": "x"},
                         {"id": "B", "type": "Photos", "confidence": "high", "reason": "y"}])
    res = L.run("u")
    assert res["agrees_with_stored"] == 1 and res["disagrees"] == 1
    assert L.report()["disagree"] == 1


def test_dry_run_stores_nothing(db, monkeypatch):
    _add("A", "MoU.pdf", "A memorandum.")
    _reply(monkeypatch, [{"id": "A", "type": "MoU", "confidence": "high", "reason": "x"}])
    L.run("u", apply=False)
    assert webdb.one("donor_files", "file_id", "A")["llm_type"] == ""


def test_the_prompt_defines_the_boundary_the_model_got_wrong(db, monkeypatch):
    """Calibration on 437 real rows: 14 draft MoUs and request letters were typed
    "Proposal & Budget" at HIGH confidence, because the prompt never said what that type is.
    Draft-ness is not proposal-ness, and asking the donor for money is part of the funding
    instrument."""
    _add("A", "MoU.pdf", "A memorandum.")
    seen = _reply(monkeypatch, [{"id": "A", "type": "MoU", "confidence": "low", "reason": "x"}])
    L.run("u")
    p = seen["system"].lower()
    assert "draft or unsigned agreement is still an agreement" in p
    assert "not a request for payment" in p
    assert "appeal letter" in p


def test_shards_split_the_work_without_overlap(db, monkeypatch):
    """A full re-read is 270 sequential batches; sharding is what makes it a fleet. Every file
    must be claimed by exactly one shard — a gap leaves rows unread, an overlap pays twice."""
    for i in range(10):
        _add(f"F{i}", f"f{i}.pdf", f"description {i}")
    seen = {}

    def fake(system, user, max_tokens=400):
        import json as j
        ids = [x["id"] for x in j.loads(user)]
        seen.setdefault("ids", []).extend(ids)
        return j.dumps([{"id": i, "type": "Other", "confidence": "low", "reason": "x"} for i in ids])
    monkeypatch.setattr(llm_utils, "llm_complete", fake)

    total = 0
    for sh in range(3):
        total += L.run("u", shard=sh, shards=3)["read"]
    assert total == 10, "every file read exactly once across the shards"
    assert len(seen["ids"]) == len(set(seen["ids"])), "no file read by two shards"


def test_the_prompt_no_longer_offers_grant_application(db, monkeypatch):
    """It was merged into Proposal & Budget; leaving it in the vocabulary would let the model keep
    choosing a type the CRM no longer has."""
    assert "Grant Application" not in L.TYPES
    assert "Grant Application" not in L.SYSTEM


def test_the_prompt_settles_the_letter_family(db, monkeypatch):
    """Two misses from the fleet logs: a thank-you letter typed as "Request Letters" (it asks for
    nothing), and two CSR declarations landing in different types."""
    # collapse whitespace: the prompt is hard-wrapped, so phrases straddle line breaks
    p = re.sub(r"\s+", " ", L.SYSTEM.lower())
    assert "thank-you" in p and "asks for nothing" in p
    assert "csr declaration" in p and "due diligence" in p


def test_a_retired_type_is_mapped_not_discarded(db, monkeypatch):
    """The model still emits "Grant Application" when a description says the words. Rejecting the
    verdict left the row's OLD value in place — 17 rows carried a dead type through a full re-read,
    and the promote gate would have written it. The merge means it maps cleanly."""
    _add("A", "app.pdf", "This is a grant application form for the Sample Family Grant")
    _reply(monkeypatch, [{"id": "A", "type": "Grant Application", "confidence": "high", "reason": "x"}])
    assert L.run("u")["read"] == 1
    assert webdb.one("donor_files", "file_id", "A")["llm_type"] == "Proposal & Budget"


def test_a_genuinely_unknown_type_leaves_the_row_for_retry(db, monkeypatch):
    _add("A", "x.pdf", "a description")
    _reply(monkeypatch, [{"id": "A", "type": "Invented Thing", "confidence": "high", "reason": "x"}])
    assert L.run("u")["read"] == 0
    assert webdb.one("donor_files", "file_id", "A")["llm_seen"] == ""   # retried, not stamped


def test_one_malformed_record_does_not_cost_the_whole_batch(db, monkeypatch):
    """An unescaped quote inside `reason` ends the string early and makes the WHOLE array
    unparseable, so a batch of 25 files got no verdict — 11 batches, about 275 files, in the full
    pass of 2026-08-05. It does not self-heal: the same description yields the same bad reply every
    run, so those rows would never acquire a verdict. B survives; only A is lost."""
    _add("A", "a.pdf", "desc a")
    _add("B", "b.pdf", "desc b")

    def fake(system, user, max_tokens=400):
        return ('[{"id": "A", "type": "MoU", "confidence": "high", "reason": "a "signed" MoU"}, '
                '{"id": "B", "type": "Photos", "confidence": "high", "reason": "photos"}]')
    monkeypatch.setattr(llm_utils, "llm_complete", fake)

    assert L.run("u")["read"] == 1
    assert webdb.one("donor_files", "file_id", "B")["llm_type"] == "Photos"
    # A keeps no verdict AND no llm_seen, so it is retried rather than silently written off.
    assert webdb.one("donor_files", "file_id", "A")["llm_seen"] == ""


def test_an_entirely_unparseable_reply_still_fails_loudly(db, monkeypatch):
    """Salvage must not become a way to swallow a genuinely broken reply."""
    _add("A", "a.pdf", "desc a")
    monkeypatch.setattr(llm_utils, "llm_complete", lambda s, u, max_tokens=400: "[garbage, garbage]")
    assert L.run("u")["failed"] == 1
    assert webdb.one("donor_files", "file_id", "A")["llm_seen"] == ""


def test_the_prompt_forbids_other_as_a_dustbin(db, monkeypatch):
    """Committing on agreement exposed this: 178 files with perfectly clear descriptions were
    being dumped in "Other" — a "detailed timeline and status update", a document that "outlines a
    student-teacher mentorship program". At low confidence two reads agree on the dustbin easily,
    so the instruction has to be explicit."""
    p = re.sub(r"\s+", " ", L.SYSTEM)
    assert "LAST RESORT, NOT A DUSTBIN" in p
    assert "Never choose it for a document whose description says what it is" in p
