"""Donor thank-yous greet by goes_by / first name and copy the donor's CRM partner (thank_you.py),
and the AF USA receipt email (server.sendReceipt) does both."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import receipts  # noqa: E402
import thank_you  # noqa: E402
import webdb  # noqa: E402

GRANTS_CC = receipts.CC_EMAIL


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _couple(goes_by="", partner_email="jai@example.com", partner_archived=""):
    webdb.insert("accounts", {"account_id": "ACC-IND-MIRA", "account_name": "Mira Gill",
                              "type": "Individual"})
    webdb.insert("contacts", {"contact_id": "C-MIRA", "full_name": "Mira Gill",
                              "account": "Mira Gill", "primary_email": "mira@example.com",
                              "goes_by": goes_by, "partner_id": "C-JAI", "partner": "Jai"})
    webdb.insert("contacts", {"contact_id": "C-JAI", "full_name": "Jai Nair",
                              "primary_email": partner_email, "partner_id": "C-MIRA",
                              "archived": partner_archived})


# ---- greeting ---------------------------------------------------------------------------------

def test_greets_by_goes_by_when_set():
    c = {"full_name": "Bina Example", "goes_by": "Bee"}
    assert thank_you.greeting_name("Bina Example", c) == "Bee"


def test_falls_back_to_the_first_name():
    assert thank_you.greeting_name("Tara Example", {"full_name": "Tara Example", "goes_by": ""}) == "Tara"


def test_name_in_any_word_order_is_still_the_contact():
    # Benevity sends surname-first ("Test Ravi"); still Ravi.
    assert thank_you.greeting_name("Test Ravi", {"full_name": "Ravi Test"}) == "Ravi"


@pytest.mark.parametrize("addressee", ["Example Family", "Example Foundation",
                                       "Dev S & C Sample"])
def test_anyone_but_the_contact_keeps_the_full_name(addressee):
    c = {"full_name": "Dev Example", "goes_by": "Dev"}
    assert thank_you.greeting_name(addressee, c) == addressee


def test_a_joint_record_is_never_reduced_to_one_first_name():
    joint = {"full_name": "Dev S & C Sample"}
    assert thank_you.greeting_name("Dev S & C Sample", joint) == \
        "Dev S & C Sample"


def test_no_contact_keeps_the_name():
    assert thank_you.greeting_name("Tara Example", None) == "Tara Example"


# ---- partner cc -------------------------------------------------------------------------------

def test_partner_is_copied(db):
    _couple()
    c = webdb.one("contacts", "contact_id", "C-MIRA")
    assert thank_you.partner_cc(c, "mira@example.com") == "jai@example.com"


def test_no_cc_when_the_partner_has_no_email_or_is_archived(db):
    _couple(partner_email="")
    assert thank_you.partner_cc(webdb.one("contacts", "contact_id", "C-MIRA")) == ""


def test_archived_partner_is_not_copied(db):
    _couple(partner_archived="1")
    assert thank_you.partner_cc(webdb.one("contacts", "contact_id", "C-MIRA")) == ""


def test_shared_address_is_not_copied_twice(db):
    _couple(partner_email="couple@example.com")
    c = webdb.one("contacts", "contact_id", "C-MIRA")
    assert thank_you.partner_cc(c, "Couple@example.com") == ""


def test_free_text_partner_without_an_id_is_never_addressed(db):
    # contacts.partner is a name only (Sam for Bee, not yet in the CRM) — no one to copy.
    assert thank_you.partner_cc({"contact_id": "C-1", "partner": "Sam", "partner_id": ""}) == ""


def test_join_cc_dedupes_and_keeps_order():
    assert thank_you.join_cc("a@x.org, b@x.org", "", "A@x.org, r@x.com") == "a@x.org, b@x.org, r@x.com"


# ---- the receipt email ------------------------------------------------------------------------

def _send(monkeypatch, gift):
    import server
    import email_common
    webdb.insert("donations", gift)
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    monkeypatch.setattr(server, "_file_receipt_pdf",
                        lambda pdf, fn, entity, existing_link="": "https://drive.google.com/file/d/FAKE/view")
    seen = {}
    real = email_common.send_gmail

    def spy(sender, **kw):
        seen.update(kw)
        return real(sender, **kw)          # still guarded off under pytest → {skipped}
    monkeypatch.setattr(email_common, "send_gmail", spy)
    return server.sendReceipt("u@x", gift["donation_id"]), seen


def _stripe(**kw):
    return dict({"donation_id": "DON-S-1", "platform": "Stripe", "entity": "AF USA",
                 "tag_type": "Individual", "date": "2026-10-20", "amount": 500.0,
                 "account_id": "ACC-IND-MIRA", "donor_name": "Mira Gill",
                 "donor_email": "mira@example.com", "currency": "USD"}, **kw)


def test_receipt_email_greets_by_goes_by_and_copies_the_partner(db, monkeypatch):
    _couple(goes_by="Mimi")
    res, mail = _send(monkeypatch, _stripe())
    assert mail["to"] == "mira@example.com"
    assert mail["cc"] == GRANTS_CC + ", jai@example.com" == res["cc"]
    assert "<p>Dear Mimi,</p>" in mail["html_body"]


def test_receipt_email_without_goes_by_uses_the_first_name(db, monkeypatch):
    _couple()
    _, mail = _send(monkeypatch, _stripe())
    assert "<p>Dear Mira,</p>" in mail["html_body"]


def test_the_pdf_keeps_the_full_legal_name(db, monkeypatch):
    _couple(goes_by="Mimi")
    seen = {}
    real = receipts.build_pdf
    monkeypatch.setattr(receipts, "build_pdf", lambda kind, data: (seen.update(data), real(kind, data))[1])
    _send(monkeypatch, _stripe())
    assert seen["donor_name"] == "Mira Gill"


def test_receipt_to_someone_without_a_partner_is_unchanged_cc(db, monkeypatch):
    webdb.insert("contacts", {"contact_id": "C-R", "full_name": "Tara Example",
                              "primary_email": "rahul@example.com"})
    res, mail = _send(monkeypatch, _stripe(account_id="", contact_id="C-R",
                                           donor_name="Tara Example", donor_email="rahul@example.com"))
    assert mail["cc"] == GRANTS_CC == res["cc"]
    assert "<p>Dear Tara,</p>" in mail["html_body"]


def test_a_family_fund_addressee_is_not_greeted_by_first_name_nor_partner_copied(db, monkeypatch):
    _couple(goes_by="Mimi")
    res, mail = _send(monkeypatch, _stripe(receipt_donor="Gill Family"))
    assert "<p>Dear Gill Family,</p>" in mail["html_body"]
    assert mail["cc"] == GRANTS_CC
