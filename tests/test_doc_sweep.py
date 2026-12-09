"""doc_sweep: emailed paperwork → Drive (gather), and classified files → grant fields (link).

The Gmail and Drive calls are I/O. What needs locking down is the judgement either side of the
existing donor-files classifier: what gather is willing to upload, and what link is willing to
write onto a real grant from a type the classifier assigned.

Deliberately NOT tested here, because it is deliberately not ours: reading the document, describing
it, and typing it. That is refresh_live.py + donor_file_llm_type.py, covered by their own paths.
"""
import json

import pytest

import doc_sweep
import webdb


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db)
    webdb.ensure_schema()
    yield db


def _acc_id(name):
    """Same account id for the same donor name, so a test can rename the account and still
    describe one account."""
    return "ACC-" + "".join(ch for ch in name.upper() if ch.isalnum())[:12]


def _grant(**kw):
    g = {"grant_id": "G1", "account": "Donor A", "grant_name": "Grant One", "status": "Signed",
         "entity": "AF India", "archived": ""}
    g.update(kw)
    webdb.insert("grants", g)
    if not webdb.one("accounts", "account_id", _acc_id(g["account"])):
        webdb.insert("accounts", {"account_id": _acc_id(g["account"]),
                                  "account_name": g["account"]})
    return g


def _file(**kw):
    f = {"file_id": kw.pop("file_id", "F1"), "donor": "Donor A", "acc_id": _acc_id("Donor A"),
         "name": "doc.pdf", "llm_type": "", "drive_url": "https://drive/f", "fy": "",
         "description": ""}
    f.update(kw)
    webdb.insert("donor_files", f)
    return f


def _hit(filename, **kw):
    h = {"mailbox": "meera", "msg_id": "m1", "attachment_id": "a1", "size": 1000,
         "mime": "application/pdf", "filename": filename, "accounts": ["Donor A"],
         "matched_via": "domain", "date": "Mon, 5 May 2025 10:00:00 +0530",
         "subject": "", "from": "someone@donor.test"}
    h.update(kw)
    return h


# ---- gather: a loose net, and nothing more --------------------------------------------
def test_gather_takes_any_document_without_judging_what_it_is():
    """The whole point of the rewrite: gather must NOT decide a document's type. A file whose
    name says nothing ("scan0012.pdf") is still gathered — the classifier reads it later."""
    _grant()
    gaps = doc_sweep.gap_map()
    for name in ("scan0012.pdf", "Draft MoU.docx", "budget.xlsx", "final report.pdf",
                 "Untitled document.pdf"):
        todo, _ = doc_sweep.gather_plan([_hit(name)], gaps)
        assert len(todo) == 1, name
        assert "field" not in todo[0] and "llm_type" not in todo[0]


def test_gather_ignores_non_documents():
    _grant()
    gaps = doc_sweep.gap_map()
    for name in ("image001.png", "logo.jpg", "invite.ics", "smime.p7s", "photos.zip"):
        todo, _ = doc_sweep.gather_plan([_hit(name)], gaps)
        assert todo == [], name


def test_gather_skips_what_is_already_in_drive_ignoring_copy_suffixes():
    _grant()
    _file(name="Avanti Fellows MoU signed (1).pdf")
    todo, skipped = doc_sweep.gather_plan([_hit("Avanti Fellows MoU signed.pdf")],
                                          doc_sweep.gap_map())
    assert todo == [] and skipped[0]["skip"] == "already in Drive"


def test_the_same_attachment_from_two_mailboxes_is_filed_once_preferring_the_pdf():
    _grant()
    hits = [_hit("Report.docx", mailbox="rohan"), _hit("Report.pdf", mailbox="asha")]
    todo, skipped = doc_sweep.gather_plan(hits, doc_sweep.gap_map())
    assert len(todo) == 1 and todo[0]["filename"] == "Report.pdf"
    assert skipped[0]["skip"] == "same document from another mailbox"


def test_oversized_attachments_are_left_alone():
    _grant()
    todo, skipped = doc_sweep.gather_plan([_hit("huge.pdf", size=doc_sweep.MAX_BYTES + 1)],
                                          doc_sweep.gap_map())
    assert todo == [] and "too large" in skipped[0]["skip"]


def test_a_thread_naming_two_donors_files_under_each():
    """Drive is per-donor, so a joint thread's attachment belongs in both folders."""
    _grant(grant_id="A1", account="Donor A")
    _grant(grant_id="B1", account="Donor B")
    todo, _ = doc_sweep.gather_plan([_hit("MoU.pdf", accounts=["Donor A", "Donor B"])],
                                    doc_sweep.gap_map())
    assert sorted(r["account"] for r in todo) == ["Donor A", "Donor B"]


def test_lookback_window_is_a_day_count():
    import datetime
    assert doc_sweep._after(0) == datetime.date.today().strftime("%Y/%m/%d")
    assert doc_sweep._after(365) < doc_sweep._after(3)      # further back sorts earlier


# ---- link: from the classifier's type, never from the filename ------------------------
@pytest.mark.parametrize("llm_type,field", [
    ("Agreement / Grant Letter", "mou_link"),
    ("MoU", "mou_link"),
    ("Proposal & Budget", "proposal_link"),
    ("Report / Update", "reports_link"),
    ("Impact Assessment", "reports_link"),
    ("Utilization Certificate", "reports_link"),
])
def test_field_comes_from_the_type(llm_type, field):
    assert doc_sweep.field_for({"llm_type": llm_type, "name": "x.pdf"}) == field


def test_a_spreadsheet_typed_proposal_and_budget_is_the_budget():
    """The classifier merged proposals and budgets into one type because they are the same act;
    the file's own shape is what separates them."""
    assert doc_sweep.field_for({"llm_type": "Proposal & Budget", "name": "Budget.xlsx"}) == "budget_link"
    assert doc_sweep.field_for({"llm_type": "Proposal & Budget", "name": "Proposal.pdf"}) == "proposal_link"


@pytest.mark.parametrize("llm_type", [
    "Govt MoU / Permission",      # signed by government, not the donor
    "Service Agreement / Contract",   # Avanti buying a service
    "Receipt / 80G / 10BE", "Invoice / Bill", "Due Diligence", "Photos", "Other", "",
])
def test_types_that_fill_nothing(llm_type):
    assert doc_sweep.field_for({"llm_type": llm_type, "name": "x.pdf"}) == ""


def test_link_ignores_unclassified_files():
    """A file gather just uploaded has no type yet — linking from it would be guessing again."""
    _grant()
    _file(name="Signed MoU.pdf", llm_type="")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert todo == []


def test_link_fills_from_a_classified_file():
    _grant(grant_id="ONLY", start_date="2026-04-01", end_date="2027-03-31")
    _file(name="whatever FY 2026-27.pdf", llm_type="Agreement / Grant Letter")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert len(todo) == 1
    assert todo[0]["grant_id"] == "ONLY" and todo[0]["field"] == "mou_link"
    assert todo[0]["why"] == "only gapped grant on this donor"


def test_two_gapped_grants_need_the_document_to_say_which():
    _grant(grant_id="COACH", grant_name="Assam Coaching",
           start_date="2026-04-01", end_date="2027-03-31")
    _grant(grant_id="SCHOL", grant_name="Girls Scholarship",
           start_date="2026-04-01", end_date="2027-03-31")
    gaps = doc_sweep.gap_map()
    _file(file_id="F1", name="Scholarship agreement FY 2026-27.pdf",
          llm_type="Agreement / Grant Letter")
    todo, _ = doc_sweep.link_plan(gaps)
    assert [r["grant_id"] for r in todo] == ["SCHOL"]


def test_it_declines_when_nothing_disambiguates():
    _grant(grant_id="COACH", grant_name="Assam Coaching")
    _grant(grant_id="SCHOL", grant_name="Girls Scholarship")
    _file(name="agreement.pdf", llm_type="Agreement / Grant Letter")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert todo == []

def test_the_newest_classified_file_ranks_first():
    """Ranking ORDERS the candidates; judge() chooses between them. The runners-up are kept so a
    refused document can hand the field to the next one instead of losing it."""
    _grant(grant_id="G1")
    _file(file_id="OLD", name="Report FY24-25.pdf", llm_type="Report / Update", fy="FY 2024-25")
    _file(file_id="NEW", name="Report FY25-26.pdf", llm_type="Report / Update", fy="FY 2025-26")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert len(todo) == 1 and todo[0]["file"]["file_id"] == "NEW"
    assert [c["file"]["file_id"] for c in todo[0]["_runners_up"]] == ["OLD"]


def test_rejected_and_duplicate_files_are_not_linked():
    _grant(grant_id="G1")
    _file(file_id="D1", name="MoU.pdf", llm_type="MoU", review_status="duplicate")
    _file(file_id="R1", name="MoU2.pdf", llm_type="MoU", review_status="rejected")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert todo == []


# ---- judge: read the document, don't trust its name ------------------------------------
def _judged(monkeypatch, pick=None, capture=None):
    """Stub the model. `pick` is the filename it chooses for a field; None means it refuses all."""
    def fake(item, cap=6):
        cands = doc_sweep._candidates(item)
        if capture is not None:
            capture.append(item)
        for i, c in enumerate(cands):
            if c["file"]["name"] == pick:
                return {"choice": str(i), "reason": "stub"}
        return {"choice": None, "reason": "stub"}
    monkeypatch.setattr(doc_sweep, "_judge_field", fake)


def test_the_judge_sees_content_folder_and_name(monkeypatch, tmp_path):
    """A name is one parameter of three. The other two are what the document says and where a
    person put it."""
    monkeypatch.setattr(doc_sweep, "JUDGE_CACHE", str(tmp_path / "j.json"))
    _grant(grant_id="G1", start_date="2026-04-01", end_date="2027-03-31")
    _file(name="Signed MoU.pdf", llm_type="MoU", description="An executed agreement for FY26-27.",
          orig_path="/Donor A/FY 26-27/Signed MoU.pdf")
    seen = []
    _judged(monkeypatch, pick="Signed MoU.pdf", capture=seen)
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    doc_sweep.judge(todo, skip)
    sent = seen[0]["file"]
    assert sent["description"] == "An executed agreement for FY26-27."
    assert sent["orig_path"] == "/Donor A/FY 26-27/Signed MoU.pdf"
    assert seen[0]["start_date"] == "2026-04-01" and seen[0]["end_date"] == "2027-03-31"


@pytest.mark.parametrize("path,filed_by", [
    ("/Donor A/FY 26-27/MoU.pdf", "person"),
    ("/Donor A/_From email/2026/MoU.pdf", "tool"),
    ("/Donor A/_from email/2026/MoU.pdf", "tool"),
])
def test_a_folder_a_person_chose_outranks_one_the_tool_wrote(path, filed_by):
    """`/Sample Motors Limited/FY 26-27/` is a filing decision; `_From email/2026/` is an arrival
    date. The judge is told which it is looking at."""
    assert (doc_sweep._TOOL_FILED.search(path) is not None) == (filed_by == "tool")


def test_every_candidate_for_a_field_is_judged_together(monkeypatch, tmp_path):
    """Judged one at a time, the model refused `9. CB Ext. v3` for sitting in "Draft reports by
    CSR Box" and then approved `CB Ext. v2` out of that same folder. Shown both at once and asked
    to pick one, it cannot contradict itself that way."""
    monkeypatch.setattr(doc_sweep, "JUDGE_CACHE", str(tmp_path / "j.json"))
    _grant(grant_id="G1")
    _file(file_id="V3", name="v3 IA Report.pdf", llm_type="Impact Assessment", fy="FY 2026-27",
          orig_path="/Donor A/Draft reports by CSR Box/v3 IA Report.pdf")
    _file(file_id="V2", name="v2 IA Report.pdf", llm_type="Impact Assessment", fy="FY 2025-26",
          orig_path="/Donor A/Draft reports by CSR Box/v2 IA Report.pdf")
    seen = []
    _judged(monkeypatch, pick=None, capture=seen)
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    assert doc_sweep.judge(todo, skip) == []
    assert len(seen) == 1                                   # ONE call, both documents in it
    assert sorted(c["file"]["file_id"] for c in doc_sweep._candidates(seen[0])) == ["V2", "V3"]
    assert sorted(s["file"]["file_id"] for s in skip) == ["V2", "V3"]


def test_a_reporting_folder_beats_the_importers_inbox():
    """`reports_link` stores the chosen document's PARENT FOLDER, so the folder IS the value —
    and `_From email/<year>/` is where an importer drops arrivals, not where a grant's reports
    live. Deterministic, because it is a fact about what gets written."""
    _grant(grant_id="G1")
    _file(file_id="INBOX", name="Monthly update May.docx", llm_type="Report / Update",
          fy="FY 2026-27", orig_path="/Donor A/_From email/2026/Monthly update May.docx")
    _file(file_id="FILED", name="Monthly update Apr.docx", llm_type="Report / Update",
          fy="FY 2025-26", orig_path="/Donor A/FY 26-27/Reporting/Monthly update Apr.docx")
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    assert [c["file"]["file_id"] for c in doc_sweep._candidates(todo[0])] == ["FILED"]
    assert skip[0]["file"]["file_id"] == "INBOX"


def test_the_inbox_is_used_when_there_is_nothing_else():
    """Only a preference — a document in the inbox is better than an empty field."""
    _grant(grant_id="G1")
    _file(file_id="INBOX", name="Report.pdf", llm_type="Report / Update",
          orig_path="/Donor A/_From email/2026/Report.pdf")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert [c["file"]["file_id"] for c in doc_sweep._candidates(todo[0])] == ["INBOX"]


def test_the_inbox_rule_is_for_the_folder_field_only():
    """mou_link stores the FILE, so where it sits does not change what gets written."""
    _grant(grant_id="G1")
    _file(file_id="INBOX", name="Signed MoU.pdf", llm_type="MoU",
          orig_path="/Donor A/_From email/2026/Signed MoU.pdf")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert [c["file"]["file_id"] for c in doc_sweep._candidates(todo[0])] == ["INBOX"]


def test_the_judge_may_pick_the_runner_up(monkeypatch, tmp_path):
    """Refusing after ranking would cost the grant the real document sitting behind the draft —
    which is how BCG's blank UC form beat its certified one."""
    monkeypatch.setattr(doc_sweep, "JUDGE_CACHE", str(tmp_path / "j.json"))
    _grant(grant_id="G1")
    _file(file_id="TPL", name="UC format.pdf", llm_type="Utilization Certificate",
          fy="FY 2025-26", description="A blank template for a utilization certificate.")
    _file(file_id="REAL", name="Certified UC.pdf", llm_type="Utilization Certificate",
          fy="FY 2024-25", description="A certified utilization certificate for Rs 50,00,000.")
    _judged(monkeypatch, pick="Certified UC.pdf")
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    out = doc_sweep.judge(todo, skip)
    assert [r["file"]["file_id"] for r in out] == ["REAL"]
    assert [s["file"]["file_id"] for s in skip] == ["TPL"]


def test_a_refused_field_names_the_reason(monkeypatch, tmp_path):
    monkeypatch.setattr(doc_sweep, "JUDGE_CACHE", str(tmp_path / "j.json"))
    _grant(grant_id="G1")
    _file(name="ACM MOU Draft FY26-27.docx", llm_type="MoU",
          description="This document is a draft Memorandum of Understanding.")
    _judged(monkeypatch, pick=None)
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    assert doc_sweep.judge(todo, skip) == []
    assert skip[-1]["skip"] == "read and refused: stub"


def test_a_failed_call_does_not_refuse_the_candidates(monkeypatch, tmp_path):
    """An error is a miss, not a decision — refusing on it would look like a judgement."""
    monkeypatch.setattr(doc_sweep, "JUDGE_CACHE", str(tmp_path / "j.json"))
    _grant(grant_id="G1")
    _file(name="MoU.pdf", llm_type="MoU")

    def boom(item, cap=6):
        raise RuntimeError("model down")
    monkeypatch.setattr(doc_sweep, "_judge_field", boom)
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    assert doc_sweep.judge(todo, skip) == []
    assert skip[-1]["skip"] == "no verdict yet (retried next run)"
    assert all("read and refused" not in s["skip"] for s in skip)


def test_the_verdict_is_cached_on_the_whole_candidate_set(monkeypatch, tmp_path):
    """Add a document to the folder and the choice is a different one, so the key covers the set."""
    cache = tmp_path / "j.json"
    monkeypatch.setattr(doc_sweep, "JUDGE_CACHE", str(cache))
    _grant(grant_id="G1")
    _file(file_id="F9", name="MoU.pdf", llm_type="MoU")
    calls = []
    _judged(monkeypatch, pick="MoU.pdf", capture=calls)
    todo, skip = doc_sweep.link_plan(doc_sweep.gap_map())
    doc_sweep.judge(todo, skip)
    assert len(calls) == 1
    todo2, skip2 = doc_sweep.link_plan(doc_sweep.gap_map())
    assert len(doc_sweep.judge(todo2, skip2)) == 1
    assert len(calls) == 1                                  # served from cache
    assert "G1|mou_link|F9" in json.loads(cache.read_text())

    _file(file_id="F10", name="Another MoU.pdf", llm_type="MoU")
    todo3, skip3 = doc_sweep.link_plan(doc_sweep.gap_map())
    doc_sweep.judge(todo3, skip3)
    assert len(calls) == 2                                  # new candidate → judged again


def test_a_held_grant_field_is_never_filled(monkeypatch):
    """`--link` runs nightly, so a decision taken at the prompt is undecided again by tomorrow.
    A held grant is held because its FY26-27 renewal is unsigned and its term covers the FY25-26 MoU,
    so no staleness rule reaches it."""
    monkeypatch.setitem(doc_sweep.NEVER_LINK, ("HELD", "mou_link"), "under negotiation")
    _grant(grant_id="HELD")
    _file(name="Signed MoU FY25-26.pdf", llm_type="MoU")
    todo, skipped = doc_sweep.link_plan(doc_sweep.gap_map())
    assert todo == []
    assert skipped[0]["skip"] == "held: under negotiation"


def test_the_hold_is_per_field_not_per_grant(monkeypatch):
    """Holding a MoU must not stop the same grant getting a report."""
    import org_config
    monkeypatch.setattr(org_config, "_overrides",
                        {"doc_sweep_never_link": [["EXF-PMU", "mou_link", "held: under negotiation"]]})
    _grant(grant_id="EXF-PMU")
    _file(name="Q1 report 2026.pdf", llm_type="Report / Update")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert [r["field"] for r in todo] == ["reports_link"]


def test_a_filled_field_is_never_overwritten():
    _grant(grant_id="G1", mou_link="https://drive/already-there")
    _file(name="another MoU.pdf", llm_type="MoU")
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert todo == []


def test_reports_link_gets_the_folder_and_everything_else_the_file():
    """45 of the 49 grants with a reports link point at a folder: a grant accumulates reports for
    years, so a link to one quarter's file is wrong by the next."""
    row = {"drive_url": "https://drive.google.com/file/d/FILEID/view"}
    folder = "https://drive.google.com/drive/folders/FOLDERID"
    assert doc_sweep.link_url("reports_link", row, folder) == folder
    for field in ("mou_link", "proposal_link", "budget_link"):
        assert doc_sweep.link_url(field, row, folder) == row["drive_url"]


# ---- the screen: what must never reach a donor's Drive folder --------------------------
@pytest.mark.parametrize("name", [
    "Asha_payslip_June2024.pdf", "ravi test increment letter-2024.pdf",
    "Salary Annexure.pdf", "Offer Letter - Analyst.pdf", "Form 16 FY24-25.pdf",
    "Aadhaar card.pdf", "PAN card.pdf", "Bank statement Mar 2026.pdf",
    "PARENT CONSENT FORM V3.pdf",
    "Avanti Fellows USA Financial Statements.pdf", "2024 Amendment Filed Tax Return.pdf",
    "AF USA Board Meeting agenda March 2026.pdf", "Conflict of Interest Certificate.pdf",
])
def test_risky_names_never_upload(name):
    """Deterministic on purpose: an LLM misfire on staff pay or identity documents is not
    recoverable once the file is in a folder shared per-donor."""
    assert doc_sweep.RISKY_NAME.search(name), name


@pytest.mark.parametrize("name", [
    "Avanti Fellows MoU signed.pdf", "Q2 Progress Report.pdf", "Pune Proposal FY26-27.pdf",
    "Utilisation Certificate 2025.pdf", "Approved Budget FY26-27.xlsx",
])
def test_real_paperwork_passes_the_name_gate(name):
    assert not doc_sweep.RISKY_NAME.search(name), name


def test_a_payslip_named_innocuously_is_caught_by_its_text():
    """The real gather planned to upload '10026_Avanti.pdf' — the name says nothing, the content
    says payslip."""
    assert doc_sweep.RISKY_TEXT.search("Employee: A Sample\nBasic Salary 45,000\nNet Pay 41,230")
    assert doc_sweep.RISKY_TEXT.search("MINUTES OF THE MEETING OF THE BOARD of directors")
    assert not doc_sweep.RISKY_TEXT.search(
        "MEMORANDUM OF UNDERSTANDING between Avanti Fellows and the donor, grant of INR 50,00,000")


def test_only_donor_paperwork_types_are_kept():
    assert "Agreement / Grant Letter" in doc_sweep.KEEP_TYPES
    assert "Report / Update" in doc_sweep.KEEP_TYPES
    for t in ("Photos", "Invoice / Bill", "Receipt / 80G / 10BE", "Due Diligence",
              "Beneficiary & School Records", "Other"):
        assert t not in doc_sweep.KEEP_TYPES, t


def test_no_regex_contains_a_literal_control_character():
    """A shell heredoc turned `\\b` into a literal BACKSPACE (0x08) while this module was being
    written, so `\\bpan card\\b` compiled to a pattern that could never match — a PII gate that
    silently passed everything. Compiled patterns are checked for control characters directly."""
    import re as _re
    for name in dir(doc_sweep):
        obj = getattr(doc_sweep, name)
        if isinstance(obj, _re.Pattern):
            bad = [c for c in obj.pattern if ord(c) < 32 and c not in "\n\t"]
            assert not bad, f"{name} contains control char(s) {[hex(ord(c)) for c in bad]}"


# ---- dedupe across drafts of one document ----------------------------------------------
def test_drafts_of_one_document_share_a_family():
    """Ten near-identical 'AOF Full Progress Report' variants survived the first screened run
    because their normalised NAMES differ. Underscore is not a word boundary, so `_Grantee_`
    and `Fellowsv2` need an explicit non-alphanumeric boundary to strip."""
    fam = doc_sweep._family("AOF Full Progress Report_2026_Avanti Fellows.docx.pdf")
    for n in ("AOF Full Progress Report_2026_Avanti Fellows.docx",
              "AOF Full Progress Report_2026_Grantee_Avanti Fellowsv2.docx",
              "AOF Full Progress Report_2026_Grantee_Avanti Fellows.docx.pdf",
              "Copy of AOF Full Progress Report_2026_Avanti Fellows.pdf"):
        assert doc_sweep._family(n) == fam, n


def test_different_documents_keep_different_families():
    a = doc_sweep._family("AOF Full Progress Report_2026_Avanti Fellows.pdf")
    for n in ("AOF Full Progress Report _2025_Avanti Fellows.pdf",   # different year
              "AOF Interim Report_Q4 2025.pdf",                      # different document
              "Avanti Fellows_ACM MoU Fy 25-26.pdf"):                # different donor entirely
        assert doc_sweep._family(n) != a, n


def test_the_pdf_beats_its_word_original():
    pdf = {"filename": "Report 2026.pdf", "date": "Mon, 5 May 2026 10:00:00 +0530"}
    doc = {"filename": "Report 2026.docx", "date": "Mon, 5 May 2026 10:00:00 +0530"}
    assert doc_sweep._variant_rank(pdf) > doc_sweep._variant_rank(doc)


@pytest.mark.parametrize("name,is_template", [
    ("AOF Full Progress Report Template_2026_Grantee.docx", True),
    ("NGO Name_CSR Project Proposal_FY2025_26_Blank.pptx", True),
    ("AOF Interim Report_Q4 2025.pdf", False),
    ("Grant document.pdf", False),
])
def test_blank_templates_are_not_paperwork(name, is_template):
    """A template types as whatever it is a template OF — a report template really is shaped like
    a report — so it has to be named out after the classifier, not before it."""
    assert bool(doc_sweep.TEMPLATE.search(name)) is is_template


# ---- drafts, and our own strategy material ---------------------------------------------
@pytest.mark.parametrize("name,is_draft", [
    ("s7057 - Avanti F USA Subaward - DRAFT 05-18-2026.pdf", True),
    ("FY26-27 Draft MoU.pdf", True),
    ("MoU redline.docx", True),
    ("Agreement for review.pdf", True),
    ("s7057 - Avanti F USA Subaward - Executable Version.pdf", False),
    ("Avanti Fellows_ACM MoU Fy 25-26.pdf", False),
])
def test_drafts_are_refused(name, is_draft):
    """The classifier is right that a draft agreement is still an agreement — that is a question
    about TYPE. We file the executed version, and the draft's executable twin is usually in the
    same batch."""
    assert bool(doc_sweep.DRAFTY.search(name)) is is_draft


@pytest.mark.parametrize("name", [
    "AVanti Fellows 5 Year Strategic Roadmap.pdf",
    "Strategy Note for the Board .pdf",
    "Avanti Fellows USA - 2026 Executive Search Plan.pdf",
    "AF USA Budgets 2026.xlsx",
    "Avanti fellows_Org Overview and Impact_2026.pdf",
])
def test_our_own_strategy_material_is_recognised(name):
    assert doc_sweep.INTERNAL.search(name), name


@pytest.mark.parametrize("name", [
    "Avanti Fellows_FY 2026-29_Mohali CoE budget.xlsx",   # a grant budget, not the org's
    "AOF Full Progress Report_2026_Avanti Fellows.pdf",
    "Grant document.pdf",
])
def test_donor_paperwork_is_not_mistaken_for_internal(name):
    assert not doc_sweep.INTERNAL.search(name), name


def test_internal_material_is_routed_away_from_the_donor_folder(monkeypatch):
    """Board and strategy documents arrive on funder threads but are ours. They go to their own
    folder — which also keeps them out of donor_files, so nothing can later link one to a grant."""
    calls = []

    def fake_folder(svc, parent, name):
        calls.append((parent, name))
        return f"{parent}/{name}"

    monkeypatch.setattr(doc_sweep, "_folder", fake_folder)
    monkeypatch.setattr(doc_sweep.drive_config, "FUNDRAISING", "FRDRIVE")
    import org_config
    monkeypatch.setattr(org_config, "_overrides", {"donor_drive_roots": {"ACC-A": "DONORROOT"}})
    row = {"acc_id": "ACC-A", "filename": "Strategy Note for the Board .pdf",
           "date": "Mon, 5 May 2026 10:00:00 +0530", "_internal": True}
    folder, staging = doc_sweep.target_folder(None, row)
    assert "DONORROOT" not in folder and "Strategy & Board" in staging
    row.pop("_internal")
    folder2, staging2 = doc_sweep.target_folder(None, row)
    assert folder2.startswith("DONORROOT")


# ---- donor_files join: on the account id, never the name ------------------------------
def test_renaming_an_account_does_not_orphan_its_files():
    """Merging two donor accounts (2026-08-11) rewrote `acc_id` on all 176 rows and left
    `donor` reading the old name. Joined on the name, the donor silently stopped producing any link
    candidate at all — a rename is not supposed to be a data migration."""
    _grant(grant_id="G1")
    webdb.update_fields("accounts", "account_id", _acc_id("Donor A"),
                        {"account_name": "Donor A (merged · renamed)"})
    webdb.update_fields("grants", "grant_id", "G1", {"account": "Donor A (merged · renamed)"})
    _file(name="Report.pdf", llm_type="Report / Update", donor="Donor A")   # stale name
    todo, _ = doc_sweep.link_plan(doc_sweep.gap_map())
    assert [r["grant_id"] for r in todo] == ["G1"]


def test_gather_recognises_its_own_uploads_after_a_rename():
    """The already-in-Drive check is keyed the same way, or a rename makes gather re-upload
    everything it has already filed."""
    _grant(grant_id="G1")
    webdb.update_fields("accounts", "account_id", _acc_id("Donor A"),
                        {"account_name": "Donor A (renamed)"})
    webdb.update_fields("grants", "grant_id", "G1", {"account": "Donor A (renamed)"})
    _file(name="MoU.pdf", donor="Donor A")                                  # stale name
    todo, skipped = doc_sweep.gather_plan([_hit("MoU.pdf", accounts=["Donor A (renamed)"])],
                                          doc_sweep.gap_map())
    assert todo == [] and skipped[0]["skip"] == "already in Drive"


def test_a_row_without_an_acc_id_still_joins_on_its_name():
    assert doc_sweep._acc_of({"acc_id": "", "donor": "Donor A"}) == "Donor A"
    assert doc_sweep._acc_of({"acc_id": "ACC-X", "donor": "Donor A"}) == "ACC-X"


def test_an_account_may_have_more_than_one_drive_root():
    """Merging two accounts does not merge their two Drive folders. A root left out of both maps
    resolves to an account that no longer exists, and every new file under it is orphaned."""
    import drive_config
    import org_config
    with org_config.override(donor_drive_roots={"ACC-A": "ROOT-A", "ACC-B": "ROOT-B"},
                             donor_drive_extra_roots={"ROOT-A2": "ACC-A"}):
        assert drive_config.root_to_account() == {"ROOT-A": "ACC-A", "ROOT-B": "ACC-B",
                                                  "ROOT-A2": "ACC-A"}


# ---- the nightly task: three ways it would silently do nothing -------------------------
def _task_body():
    import pathlib
    return (pathlib.Path(__file__).parent.parent / "vm/cron/tasks/doc_sweep.sh").read_text()


def _executed_lines():
    return [ln for ln in _task_body().splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def test_the_nightly_task_rescans():
    """The mailbox scan is cached per mailbox in ~/doc_sweep_state.json with no notion of when it
    ran. Without --rescan the nightly replays the FIRST night's hits forever and quietly stops
    finding new mail — no error, just a gather that never grows."""
    gather = [ln for ln in _executed_lines() if "--gather" in ln]
    assert gather and all("--rescan" in ln for ln in gather)


def test_the_nightly_task_points_at_the_canonical_db():
    """Bare, webdb reads data/tables/crm.sqlite — a stale mirror whose grants all have a blank
    status — so gap_map() returns nothing and the run prints a confident '0 open field(s)'."""
    assert any("AVANTI_SQLITE_PATH=/data/crm.sqlite" in ln for ln in _executed_lines())


def test_link_runs_before_gather():
    """A gathered file has no description until the hourly classifier reads it, so gathering
    first and linking second would link nothing on the night it matters."""
    body = _task_body()
    assert body.index("--link") < body.index("--gather")


def test_the_gather_is_bounded():
    """~970MB box, and the web app holds most of it; the backfill that built this corpus was run
    on a laptop for that reason."""
    assert any("--limit" in ln for ln in _executed_lines() if "--gather" in ln)
    assert any("--since-days 3" in ln for ln in _executed_lines())


def test_the_task_is_in_the_nightly_chain():
    import pathlib
    chain = (pathlib.Path(__file__).parent.parent / "vm/cron/chains/nightly.sh").read_text()
    steps = chain[chain.index("for step in"):].split("; do", 1)[0]
    assert "doc_sweep" in steps.split()


def test_the_task_keeps_its_exec_bit():
    """A cron task without +x dies silently — it killed the nightly pipeline for four days in
    June 2026, and deploy.sh preserves the git mode."""
    import pathlib
    import subprocess
    repo = pathlib.Path(__file__).parent.parent
    out = subprocess.run(["git", "ls-files", "-s", "vm/cron/tasks/doc_sweep.sh"],
                         cwd=repo, capture_output=True, text=True).stdout
    assert out.startswith("100755"), f"expected mode 100755, got: {out.strip()!r}"
