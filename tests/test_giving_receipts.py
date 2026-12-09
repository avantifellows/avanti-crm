"""Automatic receipts for AF USA giving-page gifts (giving_receipts.py): the tax receipt for a
card gift, a provisional receipt while a bank transfer clears and the tax receipt once it lands,
each sent once. Gmail and Drive are faked; Stripe is the FakeStripe from test_giving."""
from datetime import datetime, timezone

import pytest

import giving
import giving_receipts as gr
import server
import stripe_api_import
import webdb
from test_giving import FakeStripe, _charge, db  # noqa: F401  (db is a fixture)

WHEN = int(datetime(2026, 12, 9, 15, tzinfo=timezone.utc).timestamp())   # a Wednesday, after STARTED
CUS = {"id": "cus_1", "email": "meera@example.com", "metadata": {"giving_frequency": "once"}}


@pytest.fixture
def mail(monkeypatch):
    import email_common
    out = []
    monkeypatch.setattr(email_common, "send_gmail", lambda sender, **k: out.append({"from": sender, **k}) or {"id": "m1"})
    monkeypatch.setattr(server, "_file_receipt_pdf", lambda *a, **k: "https://drive.google.com/file/d/FAKE/view")
    return out


def _land(monkeypatch, ch: dict) -> str:
    """Record one charge the way the webhook does; return its donation id."""
    monkeypatch.setattr(giving, "_stripe", FakeStripe({("GET", f"/charges/{ch['id']}"): ch}))
    giving.handle_event({"type": "charge.succeeded", "data": {"object": {"id": ch["id"]}}})
    return f"DON-STRIPE-{ch['id']}"


def _card(**kw):
    return dict(_charge(cus=CUS, method="card"), created=WHEN, **kw)


def test_card_gift_gets_its_tax_receipt_once(db, mail, monkeypatch):
    did = _land(monkeypatch, _card())
    assert gr.on_gifts([did]) == {"provisional": 0, "receipt": 1, "errors": 0}
    assert gr.on_gifts([did])["receipt"] == 0                    # a replay or the money chain: nothing
    (m,) = mail
    assert m["to"] == "meera@example.com" and m["subject"].startswith("Your donation receipt")
    assert m["attachments"][0][0].endswith(".pdf")
    row = webdb.one("donations", "donation_id", did)
    assert row["receipt_sent_at"] and row["receipt_no"].startswith("AFU-2026-")


def test_bank_transfer_gets_a_provisional_receipt_then_the_tax_receipt(db, mail, monkeypatch):
    ch = dict(_card(), paid=False, status="pending", payment_method_details={"type": "us_bank_account"})
    did = _land(monkeypatch, ch)
    assert webdb.one("donations", "donation_id", did)["source"] == stripe_api_import.PENDING_SOURCE
    assert gr.on_gifts([did])["provisional"] == 1
    assert gr.on_gifts([did])["provisional"] == 0
    (m,) = mail
    assert m["subject"] == "Provisional receipt: your gift of $100.00 to Avanti Fellows USA"
    body = m["html_body"]
    for bit in ("Dear Meera", "Bank transfer (ACH)", "not your tax receipt", "December 15, 2026", "ch_1"):
        assert bit in body, bit
    assert not m.get("attachments") and not m.get("cc")
    _land(monkeypatch, dict(ch, paid=True, status="succeeded"))   # the transfer clears
    assert gr.on_gifts([did])["receipt"] == 1
    assert mail[1]["subject"].startswith("Your donation receipt")


@pytest.mark.parametrize("change", [
    {"notes": ""},                                    # not from our giving pages
    {"date": "2026-12-07"},                           # before STARTED
    {"account_id": ""},                               # no donor account (a staff address)
    {"tag_type": "Reimbursement"},                    # refunded
    {"receipt_sent_at": "2026-12-09 10:00"},          # already sent from the queue
    {"receipt_skipped": "1"},                         # someone chose not to send it
])
def test_gifts_that_get_nothing(db, mail, monkeypatch, change):
    did = _land(monkeypatch, _card())
    webdb.update_fields("donations", "donation_id", did, change)
    assert gr.due(webdb.one("donations", "donation_id", did)) is None
    assert gr.on_gifts([did])["receipt"] == 0 and not mail


def test_a_failed_send_is_logged_and_retried(db, mail, monkeypatch):
    import receipt_queue
    did = _land(monkeypatch, _card())
    real = receipt_queue.send
    monkeypatch.setattr(receipt_queue, "send", lambda *a: (_ for _ in ()).throw(RuntimeError("gmail down")))
    assert gr.on_gifts([did])["errors"] == 1
    with webdb._conn() as c:
        assert c.execute("SELECT COUNT(*) FROM giving_auto_receipts").fetchone()[0] == 0   # claim released
    monkeypatch.setattr(receipt_queue, "send", real)
    assert gr.on_gifts([did])["receipt"] == 1


def test_nothing_is_recorded_when_gmail_does_not_send(db, monkeypatch):
    """Off prod send_gmail skips: no claim is kept, so prod would still send it."""
    monkeypatch.setattr(server, "_file_receipt_pdf", lambda *a, **k: "https://drive.google.com/file/d/FAKE/view")
    did = _land(monkeypatch, _card())
    assert gr.on_gifts([did]) == {"provisional": 0, "receipt": 0, "errors": 0}
    assert not webdb.one("donations", "donation_id", did)["receipt_sent_at"]
    with webdb._conn() as c:
        assert c.execute("SELECT COUNT(*) FROM giving_auto_receipts").fetchone()[0] == 0


def test_webhook_hands_its_rows_over_and_only_prod_sends(db, monkeypatch):
    seen, real_later = [], gr.later
    monkeypatch.setattr(gr, "later", lambda ids: seen.extend(ids))
    _land(monkeypatch, _card())
    assert seen == ["DON-STRIPE-ch_1"]
    monkeypatch.setattr(gr, "later", real_later)
    started = []
    monkeypatch.setattr(gr.threading, "Thread", lambda **k: started.append(k))
    gr.later(["DON-STRIPE-ch_1"])
    assert not started                                           # tests are not prod
    assert gr.run() == {"skipped": "not prod"}
    monkeypatch.setattr(server, "_is_prod", lambda: True)
    monkeypatch.setattr(gr.threading, "Thread", lambda **k: started.append(k) or type("T", (), {"start": lambda s: None})())
    gr.later(["DON-STRIPE-ch_1"])
    assert started and started[0]["args"] == (["DON-STRIPE-ch_1"],)


def test_send_rpc_still_editor_only(db, monkeypatch):
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        server.sendReceipt("x@y", "DON-STRIPE-ch_1")
