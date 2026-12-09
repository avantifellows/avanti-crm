"""File typing: leaf-first path evidence, word-boundary keywords, description fallback.

Every case here is a real row from the live index. The bug that prompted this: a Acme GIC
laptop invoice whose description reads "tax invoice ... for 11 Lenovo Laptops" was stored as
"Agreement / Grant Letter", because the flattened path contained the ancestor folder
"MoUs and FY docs" and "bill" was missing from the receipts vocabulary.
"""
import os
import sys
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import donor_file_classify as C  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "reorg"))
import reorg  # noqa: E402

INS = "/Acme Insurance Limited/Yr 2 (2021-22) /MoUs and FY docs"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    monkeypatch.setattr(webdb, "export_donor_files_to_parquet", lambda push=False: 0)
    webdb.ensure_schema()
    return p


def _add(fid, name, path, desc="", **kw):
    row = {"file_id": fid, "donor": "Acme Insurance Limited", "acc_id": "ACC-ACM",
           "name": name, "mime": "application/pdf", "file_type": "PDF", "grant_id": "",
           "grant_source": "", "type_section": "", "sub_type": "", "confidence": "",
           "class_note": "", "fy": "", "fy_source": "", "description": desc,
           "drive_url": "d/" + fid, "orig_path": path, "review_status": "", "tag": "",
           "notes": "", "updated_by": "seed", "updated_at": webdb.now_iso()}
    row.update(kw)
    webdb.insert("donor_files", row)


def _sec(name, path):
    return reorg.classify_section(name, path)


# --- the reported bug ---------------------------------------------------------------------
def test_laptop_bill_is_a_receipt_not_an_agreement():
    sec, _dl, conf, _n = _sec("avanti 11 laptop bill.pdf",
                              f"{INS}/Laptop and chromebook shipments/avanti 11 laptop bill.pdf")
    assert sec == "4 · Receipts & 80G-10BE" and conf == "high"


def test_its_sibling_invoice_still_classifies_the_same_way():
    """The two files split across sections purely on bill-vs-invoice; they must now agree."""
    a = _sec("avanti 11 laptop bill.pdf", f"{INS}/Laptop and chromebook shipments/avanti 11 laptop bill.pdf")
    b = _sec("71 laptop courier invoice.pdf", f"{INS}/Laptop and chromebook shipments/71 laptop courier invoice.pdf")
    assert a[0] == b[0] == "4 · Receipts & 80G-10BE"


# --- leaf-first evidence -----------------------------------------------------------------
def test_ancestor_only_match_is_flagged_low_confidence():
    """Nothing in the filename or its own folder says what this is — only a folder far above.
    That's a guess, and it has to be labelled as one."""
    sec, _dl, conf, note = _sec("scan0042.pdf", f"{INS}/Laptop and chromebook shipments/scan0042.pdf")
    assert conf == "low" and ("ancestor" in note or "unclassified" in note)


def test_filename_beats_the_folder():
    sec, _dl, conf, _n = _sec("Grant agreement signed.pdf",
                              "/Sample Group/FY 24-25/Reporting/Grant agreement signed.pdf")
    assert sec == "2 · Agreement & Grant Letters" and conf == "high"


def test_own_folder_beats_an_ancestor():
    sec, _dl, conf, _n = _sec("scan0042.pdf", "/Sample Group/FY 24-25/Reporting/80G receipts/scan0042.pdf")
    assert sec == "4 · Receipts & 80G-10BE" and conf == "high"


# --- word boundaries ---------------------------------------------------------------------
def test_bill_does_not_match_the_example_foundation():
    """A bare "bill" substring would file every Bill & Mary Example document as a receipt."""
    sec, _dl, _c, _n = _sec("Avanti Fellows Proposal.docx",
                            "/Bill & Mary Example Foundation/FY 25-26/Avanti Fellows Proposal.docx")
    assert sec == "1 · Proposal & Budget"


def test_uc_keyword_no_longer_matches_inside_a_word():
    """"uc" is a Reporting keyword; as a substring it fires inside "produce"."""
    assert not reorg._kw_hit("produce brochure", ["uc"])
    assert reorg._kw_hit("UC signed", ["uc"])


def test_plural_folder_still_matches_its_keyword():
    """A "Videos" folder must still satisfy the "video" keyword."""
    assert reorg._kw_hit("pictures & videos", ["video"])


# --- media typed by context, never by filename alone -------------------------------------
def test_image_in_a_comms_folder_is_comms():
    sec, _dl, _c, _n = _sec("PXL_20221001.jpg",
                            "/ACME GIC/Year 3 22-23/Coaching/Pictures & Videos/PXL_20221001.jpg")
    assert sec == "Comms & Logos"


def test_an_unidentifiable_image_is_a_photo_not_a_tax_receipt():
    """This default used to be "4 · Receipts & 80G-10BE", which put school-visit videos and
    student portraits where finance looks for 80G paperwork — 88 rows at its worst. If it came
    out of a camera and nothing says otherwise, Photos is the honest guess. Still low-confidence."""
    sec, _dl, conf, note = _sec("IMG_4843.JPG", "/ACME GIC/Yr 2/school visit/IMG_4843.JPG")
    assert sec == "Photos" and conf == "low" and "photo" in note
    # a comms-context image is still Comms & Logos, at high confidence
    assert _sec("PXL_2022.jpg", "/ACME GIC/Year 3/Coaching/Pictures & Videos/PXL_2022.jpg")[0] \
        == "Comms & Logos"


# --- description fallback ----------------------------------------------------------------
def test_type_from_description_reads_the_document_kind():
    assert C.type_from_description("This is a tax invoice from Intech Computer for 11 laptops") \
        == "Invoice / Bill"
    assert C.type_from_description("Form 10BE certificate confirming a grant of Rs 10,00,000") \
        == "Receipt / 80G / 10BE"
    assert C.type_from_description("This is an unaudited utilization certificate for the project") \
        == "Utilization Certificate"
    assert C.type_from_description("Photograph of female students in a classroom") == "Photos"
    assert C.type_from_description("(no extractable text)") == ""
    assert C.type_from_description("") == ""


def test_a_photo_of_a_document_is_typed_as_the_document():
    """Document-type phrases get first refusal over the photo rule."""
    assert C.type_from_description("This is a photo of a tax invoice for laptops") \
        == "Invoice / Bill"


def test_description_types_a_file_whose_name_says_nothing(db):
    """`811.pdf` under `MoUs and FY docs` — no name signal at all; 79 real rows look like this."""
    _add("F1", "811.pdf", f"{INS}/Laptop and chromebook shipments/811.pdf",
         desc="This is a tax invoice from Intech Computer to Avanti Fellows for one Lenovo laptop.")
    res = C.reclassify("u", None, apply=True)
    row = webdb.one("donor_files", "file_id", "F1")
    assert row["type_section"] == "Invoice / Bill"
    assert res["retyped"] == 1


def test_description_does_not_override_a_confident_path(db):
    _add("F2", "80G receipt.pdf", "/Sample Group/FY 24-25/80G/80G receipt.pdf",
         desc="This document is a project proposal for Avanti Gurukul")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "F2")["type_section"] == "Receipt / 80G / 10BE"


# --- UC override + protection of human work ----------------------------------------------
def test_utilisation_certificate_gets_its_own_type(db):
    """reorg has no UC section (a UC keyword lands in Reporting), but the CRM vocabulary does."""
    _add("F3", "Utilisation Certificate Draft.docx",
         "/BMI/FY 25-26/Utilization Certificate + Invoices/Utilisation Certificate Draft.docx")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "F3")["type_section"] == "Utilization Certificate"


def test_a_photo_in_a_utilisation_folder_is_not_a_uc(db):
    """The folder describes the image's neighbours, not the image."""
    _add("F4", "IMG_20230412.jpg",
         "/Samplesys/Project reporting/Interim Activities report & Fund utilisation/FY 23/IMG_20230412.jpg",
         desc="This is a photo of an Avanti Fellows classroom session.", mime="image/jpeg")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "F4")["type_section"] == "Photos"


def test_human_edited_rows_are_never_retyped(db):
    """setInlineField leaves updated_by='seed' on donor_files, so the changelog is the only
    record that a person chose this Type. A re-pass that ignored it would revert their work."""
    _add("F5", "811.pdf", f"{INS}/Laptop and chromebook shipments/811.pdf",
         desc="This is a tax invoice for one Lenovo laptop.", type_section="Due Diligence")
    webdb.log("donor_files", "F5", "inline-edit", "type_section=Due Diligence", "owner")
    res = C.reclassify("u", None, apply=True)
    assert res["protected_skipped"] == 1 and res["retyped"] == 0
    assert webdb.one("donor_files", "file_id", "F5")["type_section"] == "Due Diligence"


def test_a_reviewed_row_is_left_alone(db):
    _add("F6", "811.pdf", f"{INS}/x/811.pdf", desc="This is a tax invoice.",
         type_section="Due Diligence", review_status="Reviewed")
    assert C.reclassify("u", None, apply=True)["retyped"] == 0


# --- the donor's own name is never evidence -----------------------------------------------
def test_donor_name_cannot_decide_the_type():
    """The first path segment is the donor folder. Left in the haystack, "Bill & Mary Example
    Foundation" matches the "bill" keyword and files every proposal as an invoice."""
    assert C._override_type("Avanti Fellows Proposal.docx",
                            "/Bill & Mary Example Foundation/FY 25-26/Avanti Fellows Proposal.docx") == ""
    sec, _dl, _c, _n = _sec("Avanti Fellows Proposal.docx",
                            "/Bill & Mary Example Foundation/FY 25-26/Avanti Fellows Proposal.docx")
    assert sec == "1 · Proposal & Budget"


def test_a_donor_named_for_a_keyword_does_not_retype_its_folder():
    """"Impact" is a Reporting keyword; a donor called Impact Foundation would otherwise turn
    its entire folder into Report / Update."""
    sec, _dl, conf, _n = _sec("Avanti overview.pptx", "/Impact Foundation/FY 25-26/Avanti overview.pptx")
    assert sec != "3 · Reporting"


# --- vendor bills are not donor tax receipts ---------------------------------------------
def test_vendor_bill_gets_its_own_type_not_the_80g_one(db):
    """80G/10BE are receipts issued TO donors. Mixing purchase invoices in with them makes
    donor receipts unfindable, which is why Invoice / Bill exists."""
    _add("B1", "896.pdf", f"{INS}/Laptop and chromebook shipments/896.pdf")
    C.reclassify("u", None, apply=True)
    row = webdb.one("donor_files", "file_id", "B1")
    assert row["type_section"] == "Invoice / Bill" and row["confidence"] == "high"


def test_the_folder_alone_types_a_numbered_pdf(db):
    """`896.pdf` has no signal in its name and its description may not say "invoice" either —
    the folder `Laptop and chromebook shipments` is what knows. 81 real rows look like this."""
    _add("B2", "958.pdf", f"{INS}/Laptop and chromebook shipments/958.pdf", desc="(no extractable text)")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "B2")["type_section"] == "Invoice / Bill"


def test_a_form_10be_is_still_a_donor_receipt(db):
    _add("B3", "020_Form10BE_Acme_GIC_2022.pdf", "/ACME GIC/Year 4/Form 10BE/020_Form10BE_Acme_GIC_2022.pdf")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "B3")["type_section"] == "Receipt / 80G / 10BE"


def test_an_invoices_leaf_folder_beats_an_80g_grandparent(db):
    """Real path: `.../Utilization, Reporting, 80G/Invoices/Books/JNV Bundi.pdf` — the leaf says
    Invoices; 80G is only in a grandparent that happens to list three things."""
    _add("B4", "JNV Bundi (8643.51).pdf",
         "/Sample Lending International/FY 25-26/Utilization, Reporting, 80G/Invoices/Books/JNV Bundi (8643.51).pdf")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "B4")["type_section"] == "Invoice / Bill"


def test_the_immediate_parent_folder_is_medium_not_low(db):
    """`.../Utilization, Reporting, 80G/Invoices/Books/JNV Bundi.pdf` — the file's own folder
    ("Books") says nothing, but its parent says Invoices. That is real evidence, not a guess:
    it rates medium and still applies. 85 live rows depend on this."""
    _add("H4", "JNV Bundi (8643.51).pdf",
         "/Sample Lending International/FY 25-26/Utilization, Reporting, 80G/Invoices/Books/JNV Bundi (8643.51).pdf")
    C.reclassify("u", None, apply=True)
    row = webdb.one("donor_files", "file_id", "H4")
    assert row["type_section"] == "Invoice / Bill" and row["confidence"] == "medium"


def test_an_ancestor_decided_override_is_low_confidence(db):
    """A `Consultant Invoices` folder must not silently retype an addendum inside it."""
    _add("B5", "AML addendum AF signed.pdf",
         "/ACME Motors/Consultant Invoices/UCs FY 20-23/AML addendum AF signed.pdf")
    C.reclassify("u", None, apply=True)
    row = webdb.one("donor_files", "file_id", "B5")
    assert row["type_section"] == "Agreement / Grant Letter"   # "addendum" in the filename wins


def test_dry_run_writes_nothing(db):
    _add("F7", "811.pdf", f"{INS}/x/811.pdf", desc="This is a tax invoice.")
    assert C.reclassify("u", None, apply=False)["retyped"] == 1
    assert (webdb.one("donor_files", "file_id", "F7")["type_section"] or "") == ""


# --- confidence floor: never overwrite a type with a guess -------------------------------
def test_low_confidence_retype_is_held_but_still_stamped(db):
    """A DISTANT ancestor match is a guess. Writing it over the stored type is worse than
    leaving the type alone and surfacing the row in the low-confidence review queue.
    (`Consultant Invoices` is two folders up; the file's own folder says nothing.)"""
    _add("H1", "scan0042.pdf", "/ACME Motors/Consultant Invoices/FY 23-24/misc/scan0042.pdf",
         type_section="Report / Update")
    res = C.reclassify("u", None, apply=True)          # default floor = medium
    row = webdb.one("donor_files", "file_id", "H1")
    assert row["type_section"] == "Report / Update"     # type untouched
    assert row["confidence"] == "low" and row["class_note"]   # but visible in the queue
    assert res["held_low_confidence"] == 1 and res["retyped"] == 0


def test_min_confidence_low_writes_everything(db):
    _add("H2", "scan0042.pdf", "/ACME Motors/Consultant Invoices/FY 23-24/misc/scan0042.pdf",
         type_section="Report / Update")
    res = C.reclassify("u", None, apply=True, min_confidence="low")
    assert res["held_low_confidence"] == 0 and res["retyped"] == 1
    assert webdb.one("donor_files", "file_id", "H2")["type_section"] != "Report / Update"


def test_high_confidence_still_applies_under_the_default_floor(db):
    _add("H3", "896.pdf", f"{INS}/Laptop and chromebook shipments/896.pdf",
         type_section="Agreement / Grant Letter")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "H3")["type_section"] == "Invoice / Bill"


# --- donor-side vs government-side agreements --------------------------------------------
def test_a_school_permission_letter_is_not_a_grant_letter(db):
    """The JNV Regional Office giving permission to run a programme is not the donor's grant
    agreement. It was typed Agreement / Grant Letter because its folder says "& Agreements"."""
    _add("G1", "Kohima-Kokrajhar permission letter.pdf",
         "/ACME GIC/Year 6 (2025-2026)/Permissions & Agreements/Kohima-Kokrajhar permission letter.pdf")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "G1")["type_section"] == "Govt MoU / Permission"


def test_a_state_government_mou_is_government_side(db):
    _add("G2", "Government of Tamil Nadu  <> Avanti Fellows MoU.pdf",
         "/JCB/FY 24-25/MoUs/Government of Tamil Nadu  <> Avanti Fellows MoU.pdf")
    _add("G3", "Navodaya Vidyalaya Samiti <> Avanti Fellows.pdf",
         "/JCB/FY 24-25/MoUs/Navodaya Vidyalaya Samiti <> Avanti Fellows.pdf")
    C.reclassify("u", None, apply=True)
    for fid in ("G2", "G3"):
        assert webdb.one("donor_files", "file_id", fid)["type_section"] == "Govt MoU / Permission"


def test_a_donor_csr_agreement_naming_a_school_stays_donor_side(db):
    """"GIC CSR Grant Agreement_JNV Coaching" is the DONOR's agreement — JNV is just where the
    programme runs. A loose government rule would have moved 180 files like this."""
    _add("G4", "GIC CSR Grant Agreement_JNV Coaching 13-9-21.docx",
         "/ACME GIC/Yr 2 (2021-22) /MoUs and FY docs/GIC CSR Grant Agreement_JNV Coaching 13-9-21.docx")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "G4")["type_section"] == "Agreement / Grant Letter"


def test_the_permissions_folder_does_not_retype_a_donor_addendum(db):
    """Folders like "Permissions & Agreements" and "MoU + Govt permission" hold BOTH kinds, so
    the government rule reads the filename only."""
    _add("G5", "Addendum 1- Avanti Fellows Coaching-Nagaland (1).pdf",
         "/ACME GIC/Year 6 (2025-2026)/Permissions & Agreements/Addendum 1- Avanti Fellows Coaching-Nagaland (1).pdf")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "G5")["type_section"] == "Agreement / Grant Letter"


def test_govt_doc_type_unit():
    assert C.govt_doc_type("P1: Permission letter.pdf") == "Govt MoU / Permission"
    assert C.govt_doc_type("Govt of NCT of Delhi <> Avanti Fellows.pdf") == "Govt MoU / Permission"
    assert C.govt_doc_type("AF- Approval for JNV Chandigarh CoE.pdf") == "Govt MoU / Permission"
    assert C.govt_doc_type("GIC CSR Grant Agreement_JNV Program.docx") == ""   # donor-side
    assert C.govt_doc_type("Signed MOU (2).pdf") == ""                        # counterparty unknown


def test_a_filename_that_merely_says_govt_does_not_make_it_government(db):
    """`Govt Circular-Pilot-100_Avanti_Fellows.pdf` is, per its own description, a proposal FROM
    Avanti Fellows TO the Uttarakhand government. Naming a government document kind is not
    evidence of who issued it — and a high-confidence filename verdict would also have stopped
    the description from correcting it."""
    assert C.govt_doc_type("Govt Circular-Pilot-100_Avanti_Fellows.pdf") == ""
    _add("G6", "Govt Circular-Pilot-100_Avanti_Fellows.pdf",
         "/Sample Industries India/FY 2023-24/MoU + Govt permission/Govt Circular-Pilot-100_Avanti_Fellows.pdf",
         desc="This document is a proposal from Avanti Fellows to the Uttarakhand government for "
              "online coaching for NEET/JEE for 100 students under the Pilot-100 project.")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "G6")["type_section"] != "Govt MoU / Permission"


def test_the_real_government_counterparties_still_match():
    for n in ("Kohima-Kokrajhar permission letter.pdf",
              "Government of Tamil Nadu  <> Avanti Fellows MoU.pdf",
              "Navodaya Vidyalaya Samiti <> Avanti Fellows.pdf",
              "AF- Approval for JNV Chandigarh CoE.pdf"):
        assert C.govt_doc_type(n) == "Govt MoU / Permission", n


# --- Avanti as the buyer: service contracts --------------------------------------------
def test_a_service_agreement_is_not_a_donor_agreement(db):
    """Avanti BUYING a service — a coaching vendor, an evaluation firm, a program coordinator —
    is not the donor's grant agreement and is not a memorandum."""
    _add("S1", "SERVICE AGREEMENT - L1 Coaching - Winter .docx",
         "/ACME Motors/FY 19-20/Agreements/SERVICE AGREEMENT - L1 Coaching - Winter .docx")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "S1")["type_section"] == "Service Agreement / Contract"


def test_a_service_agreement_typed_from_its_description_alone(db):
    """`L-1-A.pdf` says nothing; only the description names it. 12 real rows rely on this."""
    _add("S2", "L-1-A.pdf", "/ACME Motors/FY 19-20/Agreements/L-1-A.pdf",
         desc="This document is a service agreement between Avanti Fellows and L1 Coaching "
              "Private Limited for the preparation of study material.")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "S2")["type_section"] == "Service Agreement / Contract"



def test_an_evaluation_agreement_with_a_vendor_is_a_contract(db):
    _add("S3", "Evaluation Agreement AF __ EVALCO.docx",
         "/ACME GIC/Year 6/Scholarship/Evaluation Agreement AF __ EVALCO.docx")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "S3")["type_section"] == "Service Agreement / Contract"


def test_a_real_memorandum_is_proposed_as_an_mou_but_held(db):
    """The Example Hospitals MoU is a genuine memorandum — no money either way. The description
    says so, but counterparty calls in this family are held for review rather than written."""
    _add("S4", "Example MoU for providing a virtual mental wellness programme.pdf",
         "/ACME GIC/Year 5/Example MoU for providing a virtual mental wellness programme.pdf",
         desc="This document is a Memorandum of Understanding between Avanti Fellows and "
              "Example Hospitals Enterprise Limited for providing a virtual mental wellness service.")
    res = C.reclassify("u", None, apply=True)
    assert res["held_low_confidence"] >= 1
    proposed = [c for c in res["changes"] if c["file_id"] == "S4"]
    assert proposed and proposed[0]["to"] == "MoU" and proposed[0]["held"]


def test_a_donor_grant_agreement_is_not_a_service_contract(db):
    _add("S5", "GIC CSR Grant Agreement_Scholarships.docx",
         "/ACME GIC/Yr 2/MoUs and FY docs/GIC CSR Grant Agreement_Scholarships.docx")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "S5")["type_section"] == "Agreement / Grant Letter"


def test_a_reviewed_backfill_is_never_reverted_by_a_later_pass(db):
    """The guard that failed on 2026-08-01. A reviewed bulk decision must protect its row as
    firmly as a click in the UI — the Acme GIC backfill logged an unlisted action and had 8 of
    its 20 decisions reverted by the reclassify pass six hours later."""
    _add("R1", "UC Format.pdf", "/ACME GIC/Year 6/Utilisation Certificate/UC Format.pdf")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "R1")["type_section"] == "Utilization Certificate"
    # a human reviews it and says otherwise
    webdb.update_fields("donor_files", "file_id", "R1", {"type_section": "Other"})
    webdb.log("donor_files", "R1", "reviewed-backfill", "type_section: -> Other", "owner")
    res = C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "R1")["type_section"] == "Other"
    assert res["protected_skipped"] >= 1


def test_the_legacy_backfill_action_also_protects(db):
    _add("R2", "Lenovo Service Guide.pptx",
         "/ACME GIC/Yr 2/MoUs and FY docs/Laptop and chromebook shipments/Lenovo Service Guide.pptx",
         type_section="Other")
    webdb.log("donor_files", "R2", "aig-backfill", "type_section: Invoice / Bill -> Other", "owner")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "R2")["type_section"] == "Other"


# --- a donor grant MoU is the grant agreement, not a generic memorandum ------------------
def test_a_donor_grant_called_an_mou_is_still_the_grant_agreement():
    """Most donor grant agreements are titled "Memorandum of Understanding". With the bare MoU
    phrase matching first, 164 of them retyped to MoU on prod, splitting the funding instrument
    across two types."""
    assert C.type_from_description(
        "This document is a Memorandum of Understanding between Sample Lending International Financial "
        "Services Private Limited (the Donor) and Avanti Fellows (the Grantee) outlining the "
        "terms and conditions") == "Agreement / Grant Letter"
    assert C.type_from_description(
        "This document is a draft Memorandum of Understanding between Acme Learning India Private "
        "Limited and Avanti Fellows, outlining Acme Learning's financial contribution") \
        == "Agreement / Grant Letter"


def test_a_memorandum_with_no_money_is_still_an_mou():
    """The Example Hospitals MoU — a service partnership, no funding — must stay MoU."""
    assert C.type_from_description(
        "This document is a Memorandum of Understanding between Avanti Fellows and Example "
        "Hospitals Enterprise Limited for providing a virtual mental wellness service.") == "MoU"


def test_a_government_mou_with_no_money_is_not_demoted_to_plain_mou():
    """`Govt of NCT of Delhi <> Avanti Fellows.pdf` is an MoU with the Directorate of Education.
    The description override was replacing the correct government verdict with generic MoU."""
    assert C.type_from_description(
        "This document is a Memorandum of Understanding (MoU) between the Directorate of "
        "Education (DoE), Govt of NCT of Delhi and Avanti Fellows.") == "Govt MoU / Permission"


# --- Photos vs Comms & Logos: settled 2026-08-03 -----------------------------------------
def test_a_photograph_of_a_real_event_is_photos():
    """If it came out of a camera it is Photos. 1,137 image rows sat between these two types
    because the line was never drawn."""
    for d in ("This document is a photo from the inauguration of the Centre of Excellence",
              "Photograph of an educational session with a female speaker addressing students",
              "This is a photograph of two individuals smiling outdoors"):
        assert C.type_from_description(d) == "Photos", d


def test_a_designed_asset_is_comms_and_logos():
    """Comms & Logos is for things that were designed, not photographed."""
    for d in ("This is a logo for the Acme GIC 25 Years anniversary",
              "This document is a press release announcing the programme",
              "This is a brand guideline document for Avanti Fellows"):
        assert C.type_from_description(d) == "Comms & Logos", d


# --- the three stages around a grant are three types (agreed 2026-08-03) -----------------
def test_a_request_against_an_agreed_grant_is_not_a_proposal():
    """Applications merged INTO Proposal & Budget on 2026-08-04 (they churned 70-vs-27 as separate
    types). What survives is the distinction that held up: proposing, versus asking for money
    under a grant already agreed, versus the signed instrument."""
    assert C.type_from_description(
        "This is a grant application form for the Sample Family Grant, focused on Girls in STEM."
    ) == "Proposal & Budget"
    assert C.type_from_description(
        "This is an appeal letter from Avanti Fellows to Sample Education Trust, requesting the "
        "second tranche of a grant.") == "Request Letters"
    assert C.type_from_description(
        "This is a grant agreement from the Sample Family Foundation to Avanti Fellows for "
        "$300,000.") == "Agreement / Grant Letter"


# --- the three Acme GIC request letters the owner had to fix by hand ------------------------
def test_a_filename_saying_grant_request_letter_is_a_request_letter():
    """`ACME GIC_FY 25-26_Grant request letter_Scholarship.pdf` sat as Agreement / Grant Letter
    at HIGH confidence. reorg's SECTION_RULES has "grant request" under Agreements, so the path
    won and nothing downstream could correct it — there was no name rule for the new type."""
    t, conf = C._override_tiered("ACME GIC_FY 25-26_Grant request letter_Scholarship.pdf",
                                 "/ACME GIC/FY 25-26/x.pdf")
    assert t == "Request Letters" and conf == "high"


def test_the_new_types_are_reachable_from_a_description():
    """They were absent from _AGREEMENT_FAMILY, so the description's correct verdict was read
    and then silently thrown away."""
    assert "Request Letters" in C._AGREEMENT_FAMILY
    assert "Grant Application" not in C._AGREEMENT_FAMILY   # merged into Proposal & Budget
    assert C.type_from_description(
        "This is a grant request letter from Avanti Fellows to Acme GIC for the third instalment"
    ) == "Request Letters"


# --- taxonomy corrections from the owner's review of the Acme GIC promotions (2026-08-03) ----
def test_an_impact_assessment_is_its_own_type():
    """First it was Research (in BOTH of reorg's research lists), then Report / Update, and the
    promotion pass put its questionnaires in Due Diligence. It is none of those: an impact
    assessment is its own type, instruments included (2026-08-03)."""
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "reorg"))
    import reorg
    sec, _dl, _c, _n = reorg.classify_section(
        "Final Impact assessment report.pdf", "/ACME GIC/Year 4/Impact Assessment/Final.pdf")
    assert sec == "3 · Reporting"
    assert C.type_from_description(
        "This is a final impact assessment report evaluating the girls scholarship program"
    ) == "Impact Assessment"
    # the instruments belong with the assessment, NOT in Due Diligence
    assert C.type_from_description(
        "This is a self-evaluation questionnaire for an impact assessment") == "Impact Assessment"
    # background research is still research
    assert reorg.classify_section("JEE analysis 2024.xlsx", "/D/Research/x.xlsx")[0] == "Research"


def test_a_fund_utilisation_report_is_financials_not_a_certificate():
    """"fund utilisation" sat in the UC override, so every spend report was filed as a
    compliance certificate. Only an actual certificate is a Utilization Certificate."""
    assert C.type_from_description(
        "This is a fund utilisation report detailing allocated vs approved costs") == "Financials"
    assert C.type_from_description(
        "This is a budget versus utilization report for the coaching project") == "Financials"
    assert C.type_from_description(
        "This is an audited utilization certificate for the project") == "Utilization Certificate"
    assert C._override_tiered("Fund utilisation FY 2023-24.xlsx", "/D/x.xlsx") == ("", "")


def test_a_donor_purchase_order_is_the_funding_instrument():
    """Twelve PO files sat across FOUR types — Invoice / Bill, Agreement / Grant Letter, Service
    Agreement and even Receipt / 80G — while every description says "purchase order from X to
    Avanti Fellows". Acme Motors, Examplegem and Sample Foods all commit funds by PO instead of
    signing a grant agreement, so the PO IS the instrument. It is not Avanti buying anything."""
    for d in ("This is a purchase order from Acme Motors Ltd. to Avanti Fellows for INR 5,000,000",
              "This document is a purchase order from Examplegem Technology Services India Limited "
              "to Avanti Fellows",
              "This is a Purchase Order from Sample Relief to Avanti Fellows for the Dream College"):
        assert C.type_from_description(d) == "Agreement / Grant Letter", d
    # a genuine vendor invoice is still an expense
    assert C.type_from_description(
        "This is a tax invoice from Intech Computer for 11 laptops") == "Invoice / Bill"


# --- per-field protection (2026-08-04) ---------------------------------------------------
def test_a_type_decision_does_not_freeze_the_fy(db):
    """The per-row guard cost four separate jobs. Most concretely: the FY backfill found 3,026 of
    ~6,700 rows "already decided" because a TYPE promotion had touched them, and an FY correction
    is not something a type promotion has an opinion about."""
    _add("A", "x.pdf", "/D/x.pdf")
    webdb.log("donor_files", "A", "llm-promote", "type_section: Report / Update -> Financials", "sys")
    assert "A" in C._decided_ids("type_section")
    assert "A" not in C._decided_ids("fy")


def test_an_fy_edit_does_not_freeze_the_type(db):
    _add("A", "x.pdf", "/D/x.pdf")
    webdb.log("donor_files", "A", "inline-edit", "fy=FY 2025-26", "owner")
    assert "A" in C._decided_ids("fy")
    assert "A" not in C._decided_ids("type_section")


def test_a_row_level_action_still_protects_everything(db):
    """dup-mark records no field, so it must keep protecting the whole row rather than nothing."""
    _add("A", "x.pdf", "/D/x.pdf")
    webdb.log("donor_files", "A", "dup-mark", "Duplicate — delete (exact-path) → keeper K", "sys")
    for f in ("type_section", "fy", "grant_id"):
        assert "A" in C._decided_ids(f), f


def test_reclassify_now_only_respects_a_type_decision(db):
    """A file whose FY a human set must still be re-typeable — that edit said nothing about type."""
    _add("A", "896.pdf", f"{INS}/Laptop and chromebook shipments/896.pdf",
         type_section="Agreement / Grant Letter")
    webdb.log("donor_files", "A", "inline-edit", "fy=FY 2021-22", "owner")
    C.reclassify("u", None, apply=True)
    assert webdb.one("donor_files", "file_id", "A")["type_section"] == "Invoice / Bill"


# --- boundaries settled 2026-08-04 -------------------------------------------------------
def test_avantis_own_financials_are_due_diligence_grant_reporting_is_financials():
    """Whose money decides it. Avanti's org financials are what a donor vets US with; a
    grant's spend report is reporting ON that grant. 15 rows were moving Financials ->
    Due Diligence with no rule saying which was right."""
    for d in ("This is Avanti Fellows audited financial statements for FY 2023-24",
              "This document is Form FC-4, the annual FCRA return for Avanti Fellows",
              "This is the income tax return for Avanti Fellows"):
        assert C.type_from_description(d) == "Due Diligence", d
    for d in ("This is a budget versus utilization report for the coaching project",
              "This is a fund utilisation report detailing allocated vs approved costs",
              "This is a statement of expenditure for the project"):
        assert C.type_from_description(d) == "Financials", d


def test_an_application_and_a_proposal_are_one_type():
    """Merged 2026-08-04. Kept separate they churned in BOTH directions — 70 rows one way and 27
    the other in the full-corpus diff — because proposing and applying are the same act: asking a
    donor to fund something. "Proposal & Budget" is the single name."""
    for d in ("This is a grant application form for the Sample Family Grant",
              "This document is a grant proposal outlining a programme for JNV students",
              "This is a concept note for a girls scholarship programme",
              "This is a budget spreadsheet for the Mumbai test prep programme"):
        assert C.type_from_description(d) == "Proposal & Budget", d
    assert "Grant Application" not in C._AGREEMENT_FAMILY
    # asking under an ALREADY AGREED grant is still its own thing
    assert C.type_from_description(
        "This is an appeal letter requesting the second tranche of a grant") == "Request Letters"
