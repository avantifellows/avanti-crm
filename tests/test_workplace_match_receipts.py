"""Phase 2C — dual receipts for a workplace match.

One WM gift → two documents: the PRIMARY receipt to the EMPLOYER/DAF (legal payer,
stored in receipt_*), and a non-deductible acknowledgement to the EMPLOYEE (stored in
ack_*). Tests the pure prep (_receipt_context) + the receipts helpers; generateReceipt
itself files to Drive so it's exercised on staging, not here.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def db(tmp_path, monkeypatch):
    import datastore
    import webdb

    monkeypatch.setenv("AVANTI_FAKE_LLM", "1")
    monkeypatch.setenv("AVANTI_FAKE_DRIVE", "1")
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    webdb.insert("accounts", {"account_id": "ACC-EMP", "account_name": "Acme Match Foundation",
                              "type": "Foundation", "archived": ""})
    webdb.insert("accounts", {"account_id": "ACC-ASHAEX", "account_name": "Asha Example",
                              "type": "Individual", "archived": ""})
    webdb.insert("contacts", {"contact_id": "CON-ASHAEX", "full_name": "Asha Example",
                              "account": "Asha Example", "primary_email": "asha.example@example.com"})
    webdb.insert("contacts", {"contact_id": "CON-WAM", "full_name": "WAM Grants Team",
                              "account": "Acme Match Foundation", "primary_email": "grants@wam.example"})
    webdb.insert("donations", {"donation_id": "DON-WM", "account_id": "ACC-ASHAEX",
                               "tag_type": "Workplace-Match", "amount": 50000, "currency": "USD",
                               "date": "2026-05-12", "platform": "Fidelity", "entity": "AF USA",
                               "legal_entity": "Acme Match Foundation", "company": "Acme Match Foundation",
                               "employer_account_id": "ACC-EMP", "donor_name": "Acme Match Foundation"})
    return p


def test_receipt_number_wmack_series(db):
    import receipts
    n = receipts.receipt_number("wmack", 2026)
    assert n.startswith("AFU-WMACK-2026-")


def test_build_pdf_wmack_renders(db):
    import receipts
    pdf = receipts.build_pdf("wmack", {"receipt_no": "AFU-WMACK-2026-0001",
        "issue_date": "May 12, 2026", "donor_name": "Asha Example", "gift_date": "May 12, 2026",
        "method": "", "amount": 50000.0, "sponsor": "", "wm_employer": "Acme Match Foundation",
        "portal_url": ""})
    assert isinstance(pdf, (bytes, bytearray)) and pdf[:4] == b"%PDF"


def test_context_employee_ack(db):
    import server
    row, kind, data, pdf, filename, cols, to = server._receipt_context("u", "DON-WM", "employee")
    assert kind == "wmack"
    assert cols == ("ack_receipt_no", "ack_receipt_link", "ack_receipt_sent_at")
    assert data["donor_name"] == "Asha Example"          # addressed to the EMPLOYEE
    assert data["wm_employer"] == "Acme Match Foundation"
    assert to == "asha.example@example.com"
    assert filename.endswith("_match-ack.pdf")


def test_context_employer_primary(db):
    import server
    row, kind, data, pdf, filename, cols, to = server._receipt_context("u", "DON-WM", "primary")
    assert cols == ("receipt_no", "receipt_link", "receipt_sent_at")
    assert kind == "daf"                                # Fidelity → DAF acknowledgement
    assert data["donor_name"] == "Acme Match Foundation"       # addressed to the EMPLOYER
    assert to == "grants@wam.example"


def test_context_employee_requires_wm(db):
    import server
    import webdb
    webdb.insert("donations", {"donation_id": "DON-PLAIN", "account_id": "ACC-ASHAEX",
                               "tag_type": "Individual", "amount": 100, "currency": "USD",
                               "date": "2026-05-12", "platform": "Chase", "entity": "AF USA",
                               "source": "chase_csv"})
    with pytest.raises(ValueError):
        server._receipt_context("u", "DON-PLAIN", "employee")
