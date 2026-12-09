"""Provisional receipts for AF India giving-page gifts (india_provisional_receipt.py). Gmail faked."""
import pytest

import india_provisional_receipt as ipr
import org_config
from tests.conftest import USER
from test_fundraisers import db  # noqa: F401  (fixture)

PAY = {"id": "pay_ABC", "status": "captured", "currency": "INR", "amount": 250000, "method": "upi",
       "email": "priya@example.in", "contact": "+919000012345", "created_at": 1795900000,
       "notes": {"source": "crm-give", "name": "Priya Sharma", "pan": "ABCDE1234F",
                 "address": "12 MG Road, Pune 411001", "giving_frequency": "once", "comments": "For Asha"}}


@pytest.fixture(autouse=True)
def _sender_configured():
    """With no sender in org config the module refuses to send; every test here wants one."""
    with org_config.override(india_provisional_sender=USER):
        yield


@pytest.fixture
def sent(monkeypatch):
    import email_common
    out = []
    monkeypatch.setattr(email_common, "send_gmail", lambda sender, **k: out.append({"from": sender, **k}) or {"id": "m1"})
    return out


def test_amount_in_words_indian_system():
    assert ipr.in_words(2500) == "Rupees Two Thousand Five Hundred Only"
    assert ipr.in_words(26000000) == "Rupees Two Crore Sixty Lakh Only"
    assert ipr.in_words(115000) == "Rupees One Lakh Fifteen Thousand Only"
    assert ipr.in_words(100.5) == "Rupees One Hundred and Fifty Paise Only"


def test_receipt_carries_every_detail_and_copies_the_accountants_once(db, sent):
    # sender, CC list and office phone are private org config; fake values stand in
    with org_config.override(india_provisional_sender=USER,
                             india_provisional_cc="accounts@example.org, partnerships@avantifellows.org",
                             india_org_phone="90000 00000"):
        assert ipr.on_payment(PAY) is True
        assert ipr.on_payment(PAY) is False                  # a webhook replay sends nothing
    m = sent[0]
    assert m["from"] == USER and m["to"] == "priya@example.in"
    assert "accounts@example.org" in m["cc"] and "partnerships@avantifellows.org" in m["cc"]
    assert "90000 00000" in m["html_body"]
    body = m["html_body"]
    for bit in ("Priya Sharma", "ABCDE1234F", "12 MG Road, Pune 411001", "+919000012345", "pay_ABC", "UPI",
                "Rs. 2,500/-", "Rupees Two Thousand Five Hundred Only", "For Asha", "PROVISIONAL DONATION RECEIPT",
                "Not an 80G receipt"):
        assert bit in body, bit
    assert m["subject"] == "Provisional receipt: your gift of ₹2,500 to Avanti Fellows"


def test_only_paid_rupee_gifts_from_our_pages(db, sent):
    assert ipr.on_payment({**PAY, "notes": {**PAY["notes"], "source": "payment-page"}}) is False
    assert ipr.on_payment({**PAY, "id": "pay_R", "status": "refunded"}) is False
    assert not sent


def test_a_failed_send_is_not_marked_so_the_retry_sends_it(db, monkeypatch):
    import email_common
    monkeypatch.setattr(email_common, "send_gmail", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no token")))
    assert ipr.on_payment(PAY) is False
    ipr.ensure_table()
    assert not ipr._sent("DON-RAZORPAY-pay_ABC")


def test_gifts_from_before_the_start_get_none(db, sent):
    assert ipr.on_payment({**PAY, "id": "pay_OLD", "created_at": 1795700000}) is False   # 27 Nov 2026
    assert not sent
