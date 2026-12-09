"""Donor receipt generation (AF USA): routing, numbering, PDF, and the generate/send
RPCs. Drive upload + real email are stubbed/guarded — never hit the network here.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import org_config  # noqa: E402
import receipts  # noqa: E402
import webdb  # noqa: E402
import email_common  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def test_variant_routing():
    v = receipts.variant_for
    assert v({"entity": "AF USA", "platform": "Stripe", "tag_type": "Individual"}) == "tax"
    assert v({"entity": "AF USA", "platform": "Benevity-USA", "tag_type": "Institution"}) == "ack"
    assert v({"entity": "AF USA", "platform": "Chase", "source": "chase_csv:x",
              "tag_type": "Institution", "bank_ref": "FEDWIRE"}) == "tax"
    assert v({"entity": "AF USA", "platform": "Chase", "tag_type": "Bank-Deposit"}) is None
    assert v({"entity": "AF India", "platform": "Razorpay", "tag_type": "Individual"}) is None
    # Fidelity is a DAF sponsor → a Fidelity platform gift is a DAF grant acknowledgement
    assert v({"entity": "AF USA", "platform": "Fidelity", "tag_type": "Individual"}) == "daf"
    # A DAF grant arriving via Chase → 'daf' acknowledgement (not a tax receipt)
    assert v({"entity": "AF USA", "platform": "Chase", "source": "chase_csv:x",
              "tag_type": "Individual", "bank_ref": "National Financial Services LLC"}) == "daf"
    # A payment processor → still nothing (they issue their own)
    assert v({"entity": "AF USA", "platform": "Chase", "source": "chase_csv:x",
              "tag_type": "Institution", "bank_ref": "PAYPAL TRANSFER"}) is None
    # A genuine named check/wire (no DAF/processor marker) → tax receipt
    assert v({"entity": "AF USA", "platform": "Chase", "source": "chase_csv:x",
              "tag_type": "Individual", "bank_ref": "REMOTE ONLINE DEPOSIT"}) == "tax"


def test_receipt_number_sequential_separate_series(db):
    assert receipts.receipt_number("tax", 2026) == "AFU-2026-0001"
    assert receipts.receipt_number("tax", 2026) == "AFU-2026-0002"
    assert receipts.receipt_number("ack", 2026) == "AFU-ACK-2026-0001"
    assert receipts.receipt_number("tax", 2027) == "AFU-2027-0001"  # per-year reset


@pytest.mark.parametrize("kind", ["tax", "ack"])
def test_build_pdf_bytes(kind):
    data = {"receipt_no": "AFU-2026-0001", "issue_date": "July 11, 2026",
            "donor_name": "Tara Eapen", "gift_date": "July 9, 2026",
            "method": "Bank wire", "amount": 5000.0}
    pdf = receipts.build_pdf(kind, data)
    assert pdf[:4] == b"%PDF" and len(pdf) > 2000


def test_send_gmail_guarded_in_tests():
    # PYTEST_CURRENT_TEST is set → must NOT attempt a real send.
    r = email_common.send_gmail("crm@avantifellowsusa.org", to="d@x.com",
                                subject="hi", html_body="<p>hi</p>")
    assert r.get("skipped")


def _stripe_gift(email="donor@example.com"):
    return {"donation_id": "DON-STRIPE-1", "platform": "Stripe", "entity": "AF USA",
            "tag_type": "Individual", "date": "2026-07-09", "amount": 5000.0,
            "donor_name": "Tara Eapen", "donor_email": email, "currency": "USD"}


def test_generate_and_send_rpcs(db, monkeypatch):
    import server
    webdb.insert("donations", _stripe_gift())
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    monkeypatch.setattr(server, "_file_receipt_pdf",
                        lambda pdf, fn, entity, existing_link="": "https://drive.google.com/file/d/FAKE/view")

    gen = server.generateReceipt("u@x", "DON-STRIPE-1")
    assert gen["kind"] == "tax" and gen["receipt_no"] == "AFU-2026-0001"
    row = webdb.one("donations", "donation_id", "DON-STRIPE-1")
    assert row["receipt_link"].startswith("https://drive.google.com")
    assert row["receipt_no"] == "AFU-2026-0001"

    # send is guarded off in tests → skipped, NOT recorded as sent (no false ✓ sent)
    # the CC list is private org config (receipts_cc); a fake one proves it flows through
    cc = "grants@avantifellowsusa.org, finance@example.org, owner@avantifellows.org"
    with org_config.override(receipts_cc=cc):
        sent = server.sendReceipt("u@x", "DON-STRIPE-1")
    assert sent["skipped"] and sent["sent"] is False
    assert sent["cc"] == cc
    row = webdb.one("donations", "donation_id", "DON-STRIPE-1")
    assert not row["receipt_sent_at"]                # skip must not stamp sent
    assert row["receipt_no"] == "AFU-2026-0001"      # number stable across gen→send


def test_email_resolves_via_account_contact(db):
    # A Benevity gift tagged only to the account (no donor_email / contact_id) must
    # still find the email off the account's contact.
    import server
    webdb.insert("accounts", {"account_id": "ACC-IND-RTEST", "account_name": "Ravi Test",
                              "type": "Individual"})
    webdb.insert("contacts", {"contact_id": "C-RTEST", "full_name": "Ravi Test",
                              "account": "Ravi Test", "primary_email": "ravi.test@example.com"})
    row = {"donation_id": "D1", "platform": "Benevity-USA", "entity": "AF USA",
           "tag_type": "Individual", "account_id": "ACC-IND-RTEST", "date": "2026-06-25",
           "amount": 439.49, "donor_name": "Ravi Test"}
    assert server._receipt_donor_email(row) == "ravi.test@example.com"


def test_email_prefers_contact_with_email(db):
    # Account has two contacts; only one has an email → pick that one.
    import server
    webdb.insert("accounts", {"account_id": "ACC-IND-X", "account_name": "Multi Donor",
                              "type": "Individual"})
    webdb.insert("contacts", {"contact_id": "C-A", "full_name": "Multi Donor", "account": "Multi Donor", "primary_email": ""})
    webdb.insert("contacts", {"contact_id": "C-B", "full_name": "Multi Donor", "account": "Multi Donor, Other Org", "primary_email": "real@x.com"})
    row = {"account_id": "ACC-IND-X", "entity": "AF USA", "platform": "Stripe", "tag_type": "Individual"}
    assert server._receipt_donor_email(row) == "real@x.com"


def test_sender_token_slug_matches_web_auth():
    # send_gmail must look for the token under the SAME slug the web /auth writes —
    # _token_slug (primary-domain-aware), NOT email_common.slug (full-email). A crm@
    # non-primary-domain mailbox is where these diverged and broke the first send.
    import server, email_common
    assert server._token_slug("crm@avantifellowsusa.org") == "crm_avantifellowsusa"
    assert email_common.slug("crm@avantifellowsusa.org") != server._token_slug("crm@avantifellowsusa.org")


def test_donor_name_prefers_check_name():
    import server
    # receipt_donor (name on the cheque) wins over the tagged transaction donor_name
    assert server._receipt_donor_name({"receipt_donor": "Example Family", "donor_name": "Dev Example"}) == "Example Family"
    # otherwise the transaction's own donor name (Benevity/Stripe)
    assert server._receipt_donor_name({"donor_name": "Ravi Test"}) == "Ravi Test"


def test_method_label_derivation():
    m = receipts._method_label
    assert m({"notes": "type=WIRE_INCOMING", "bank_ref": "National Financial Services Ll",
              "payment_method": "Wire"}, "tax").startswith("Wire — National Financial Services")
    assert m({"notes": "type=ACH_CREDIT", "bank_ref": "Paypal"}, "tax") == "ACH — Paypal"
    assert m({"notes": "type=CHECK_DEPOSIT · check=1042", "payment_method": "Remote Deposit"}, "tax") == "Check #1042"
    assert m({"notes": "type=CHECK_DEPOSIT · check=1", "payment_method": "Remote Deposit"}, "tax") == "Check"
    # stripe_fc remote-deposit description → Check
    assert m({"payment_method": "Bank (Stripe FC)", "bank_ref": "REMOTE ONLINE DEPOSIT # 1"}, "tax") == "Check"
    assert m({"receipt_method": "Wire — Vanguard Charitable", "payment_method": "Wire"}, "tax") == "Wire — Vanguard Charitable"
    assert m({"bank_ref": "x"}, "ack") == "Benevity"
    # stripe_fc book transfer: raw Chase memo → originator, city/zip/REF cruft dropped
    assert m({"payment_method": "Bank (Stripe FC)", "platform": "Chase",
              "bank_ref": "BOOK TRANSFER CREDIT B/O: M C FUND INC NEW YORK NY 10009-8925 US REF: AVANTI FEL"},
             "fdn") == "Wire — M C Fund Inc"


def test_set_receipt_method_rpc(db, monkeypatch):
    import server
    webdb.insert("donations", {"donation_id": "D9", "entity": "AF USA", "platform": "Chase",
                               "tag_type": "Institution", "bank_ref": "Paypal",
                               "notes": "type=ACH_CREDIT", "source": "chase_csv:x", "date": "2026-01-01"})
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    # override
    out = server.setReceiptMethod("u@x", "D9", "Wire — Big Donor")
    assert out["receipt_method"] == "Wire — Big Donor"
    assert webdb.one("donations", "donation_id", "D9")["receipt_method"] == "Wire — Big Donor"
    # clear → derived (ACH — Paypal)
    out = server.setReceiptMethod("u@x", "D9", "")
    assert out["receipt_method"] == "ACH — Paypal"
    assert "setReceiptMethod" in server.RPC and "setReceiptMethod" not in server._READ_OK
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        server.setReceiptMethod("v@x", "D9", "x")


def test_drive_id_from_link():
    import server
    assert server._drive_id_from_link("https://drive.google.com/file/d/1AbcDEFghIJKlmnOPqrs2/view") == "1AbcDEFghIJKlmnOPqrs2"
    assert server._drive_id_from_link("https://drive.google.com/open?id=1AbcDEFghIJKlmnOPqrs2") == "1AbcDEFghIJKlmnOPqrs2"
    assert server._drive_id_from_link("") == ""


def test_rpcs_editor_gated_and_registered(db, monkeypatch):
    import server
    for m in ("generateReceipt", "sendReceipt"):
        assert m in server.RPC and m not in server._READ_OK
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        server.generateReceipt("viewer@x", "DON-STRIPE-1")
    with pytest.raises(PermissionError):
        server.sendReceipt("viewer@x", "DON-STRIPE-1")


def test_send_requires_email(db, monkeypatch):
    import server
    webdb.insert("donations", _stripe_gift(email=""))
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    monkeypatch.setattr(server, "_file_receipt_pdf", lambda pdf, fn, entity, existing_link="": "https://x/y")
    with pytest.raises(ValueError):
        server.sendReceipt("u@x", "DON-STRIPE-1")
