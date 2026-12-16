"""The public /give/india page: Razorpay payment links (one-time) and subscriptions
(monthly / annual) for Indian citizens, and the signed webhook that writes each paid gift
into donations. Razorpay is faked — `_rzp` answers from canned responses."""
import hashlib
import hmac
import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import server  # noqa: E402
import giving_india as gi  # noqa: E402
import razorpay_api_import  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

SECRET = "rzp_whsec"
DONOR = {"name": "Priya Sharma", "email": "priya@example.in", "phone": "+91 90000 12345",
         "pan": "abcde1234f", "address": "12 MG Road, Pune", "citizen": "yes"}


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    server._DONOR_HITS.clear()
    return p


class FakeRzp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, path, body=None):
        self.calls.append((method, path, body))
        for (m, prefix), resp in self.routes.items():
            if m == method and path.startswith(prefix):
                return resp
        raise AssertionError(f"unexpected Razorpay call {method} {path}")


def _payment(pid="pay_1", notes=None):
    return {"id": pid, "status": "captured", "amount": 250000, "fee": 5000, "tax": 900,
            "amount_refunded": 0, "created_at": 1761264000, "currency": "INR",
            "email": "priya@example.in", "contact": "+919000012345", "method": "upi",
            "description": "Gift to Avanti Fellows", "notes": notes if notes is not None else []}


def _signed(body: dict, secret=SECRET):
    raw = json.dumps(body).encode()
    return raw, {"X-Razorpay-Signature": hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(),
                 "Content-Type": "application/json"}


# ------------------------------------------------------------------ pure pieces
def test_amount_bounds_per_frequency():
    assert gi.parse_amount("2,500", "once") == 250000
    assert gi.parse_amount("99", "once") is None
    assert gi.parse_amount("500000", "once") == 50000000
    assert gi.parse_amount("150000", "month") is None          # recurring capped at ₹1,00,000


def test_inr_grouping():
    assert gi._inr(1000) == "₹1,000" and gi._inr(100000) == "₹1,00,000"
    assert gi._inr(2500000) == "₹25,00,000" and gi._inr(500) == "₹500"


def test_validate():
    d, err = gi.validate(DONOR)
    assert not err and d["pan"] == "ABCDE1234F" and d["phone"] == "+919000012345"
    assert "Indian citizens only" in gi.validate({**DONOR, "citizen": ""})[1]
    assert "PAN" in gi.validate({**DONOR, "pan": "12345"})[1]
    assert "address" in gi.validate({**DONOR, "address": ""})[1]
    assert "PAN" in gi.validate({**DONOR, "pan": ""})[1]                # PAN is required
    assert "email" in gi.validate({**DONOR, "email": "nope"})[1]


def test_signatures():
    raw, h = _signed({"a": 1})
    assert gi.verify_webhook(raw, h["X-Razorpay-Signature"], SECRET)
    assert not gi.verify_webhook(raw, h["X-Razorpay-Signature"], "other")
    assert not gi.verify_webhook(raw, "", SECRET)
    q = {"razorpay_payment_link_id": "plink_1", "razorpay_payment_link_reference_id": "give-x",
         "razorpay_payment_link_status": "paid", "razorpay_payment_id": "pay_1"}
    q["razorpay_signature"] = hmac.new(b"ksec", b"plink_1|give-x|paid|pay_1", hashlib.sha256).hexdigest()
    assert gi.verify_callback(q, "ksec") and not gi.verify_callback(q, "other")


def test_notes_text_keeps_pan_out_of_the_crm():
    n = {"source": "crm-give", "giving_frequency": "month", "name": "Priya",
         "pan": "ABCDE1234F", "address": "Pune", "subscription": "sub_7"}
    assert razorpay_api_import._notes_text(n) == "giving page: monthly · sub_7"
    n = {"source": "crm-give", "giving_frequency": "once", "name": "Priya", "gift_for": "Asha  Example"}
    assert razorpay_api_import._notes_text(n) == "giving page: one-time · given for Asha Example"
    assert razorpay_api_import._notes_text({"x": "1"}) == '{"x": "1"}'   # other payments unchanged
    assert razorpay_api_import._notes_text([]) == ""


def test_live_key_refused_off_prod(monkeypatch):
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_live_x")
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "s")
    monkeypatch.setenv("AVANTI_ENV", "staging")
    with pytest.raises(RuntimeError, match="TEST key"):
        gi._keys()
    monkeypatch.setenv("RAZORPAY_KEY_ID", "rzp_test_x")
    assert gi._keys() == ("rzp_test_x", "s")


# ------------------------------------------------------------------ checkout
def test_page_is_public_and_rupee_branded(db, monkeypatch):
    monkeypatch.setattr(gi, "RECURRING", True)
    r = TestClient(server.app).get("/give/india?f=year")
    assert r.status_code == 200 and "₹10,000" in r.text and 'value="year" checked' in r.text
    assert "Indian citizen" in r.text and "80G" in r.text and 'href="https://avantifellowsusa.org/donate"' in r.text
    header = r.text.split('<div class="top">')[1].split("<h1>")[0]
    assert ">Avanti Fellows<" in header and "USA" not in header


def test_one_time_makes_a_payment_link(db, monkeypatch):
    fake = FakeRzp({("POST", "/payment_links"): {"short_url": "https://rzp.io/l/abc"}})
    monkeypatch.setattr(gi, "_rzp", fake)
    r = TestClient(server.app).post("/give/india/checkout", data={
        "frequency": "once", "preset": "2500", "amount": "", **DONOR}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://rzp.io/l/abc"
    body = fake.calls[0][2]
    assert body["amount"] == 250000 and body["currency"] == "INR"
    assert body["notes"] == {"source": "crm-give", "giving_frequency": "once", "name": "Priya Sharma",
                             "indian_citizen": "yes", "pan": "ABCDE1234F", "address": "12 MG Road, Pune"}
    assert body["callback_url"].endswith("/give/india/thanks")
    assert body["options"]["checkout"]["method"]["wallet"] == "0"


def test_monthly_makes_plan_once_then_subscription(db, monkeypatch):
    monkeypatch.setattr(gi, "RECURRING", True)
    fake = FakeRzp({("POST", "/plans"): {"id": "plan_1"},
                    ("POST", "/subscriptions"): {"short_url": "https://rzp.io/i/sub"}})
    monkeypatch.setattr(gi, "_rzp", fake)
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_x", "s"))
    c = TestClient(server.app)
    for _ in range(2):
        r = c.post("/give/india/checkout", data={"frequency": "month", "amount": "1500", **DONOR},
                   follow_redirects=False)
        assert r.headers["location"] == "https://rzp.io/i/sub"
    paths = [p for _, p, _ in fake.calls]
    assert paths == ["/plans", "/subscriptions", "/subscriptions"]     # plan reused
    plan = fake.calls[0][2]
    assert plan["period"] == "monthly" and plan["item"]["amount"] == 150000
    sub = fake.calls[1][2]
    assert sub["plan_id"] == "plan_1" and sub["total_count"] == 120
    assert sub["notes"]["giving_frequency"] == "month"
    # cached per key mode: a live plan id copied into staging's DB is never reused under a test key
    assert webdb.config_get("razorpay_give_plan_test_month_150000") == "plan_1"
    assert webdb.config_get("razorpay_give_plan_live_month_150000") is None


def test_checkout_errors_rerender_with_the_donors_input(db, monkeypatch):
    c = TestClient(server.app)
    r = c.post("/give/india/checkout", data={"frequency": "once", "amount": "2500",
                                             **{**DONOR, "citizen": ""}})
    assert r.status_code == 400 and "Indian citizens only" in r.text and "Priya Sharma" in r.text
    r = c.post("/give/india/checkout", data={"frequency": "once", "amount": "50", **DONOR})
    assert r.status_code == 400 and "between ₹100" in r.text


def test_thanks_checks_the_callback_signature(db, monkeypatch):
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_x", "ksec"))
    q = {"razorpay_payment_link_id": "plink_1", "razorpay_payment_link_reference_id": "give-x",
         "razorpay_payment_link_status": "paid", "razorpay_payment_id": "pay_1"}
    good = hmac.new(b"ksec", b"plink_1|give-x|paid|pay_1", hashlib.sha256).hexdigest()
    c = TestClient(server.app)
    assert "has been" in c.get("/give/india/thanks", params={**q, "razorpay_signature": good}).text
    assert "didn't go through" in c.get("/give/india/thanks", params={**q, "razorpay_signature": "x"}).text


# ------------------------------------------------------------------ webhook → donations
def test_webhook_needs_secret_and_signature(db, monkeypatch):
    c = TestClient(server.app)
    monkeypatch.delenv("RAZORPAY_WEBHOOK_SECRET", raising=False)
    raw, h = _signed({"event": "payment_link.paid"})
    assert c.post("/give/india/webhook", content=raw, headers=h).status_code == 503
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", SECRET)
    raw, h = _signed({"event": "payment_link.paid"}, secret="wrong")
    assert c.post("/give/india/webhook", content=raw, headers=h).status_code == 400


def test_subscription_debit_lands_with_the_donors_name(db, monkeypatch):
    """A subscription's later debits carry no notes; the name comes from the subscription."""
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("GET", "/payments/pay_1"): _payment()}))
    ev = {"event": "subscription.charged", "payload": {
        "subscription": {"entity": {"entity": "subscription", "id": "sub_7", "notes": {
            "source": "crm-give", "giving_frequency": "month", "name": "Priya Sharma",
            "pan": "ABCDE1234F", "address": "12 MG Road, Pune"}}},
        "payment": {"entity": {"id": "pay_1"}}}}
    raw, h = _signed(ev)
    r = TestClient(server.app).post("/give/india/webhook", content=raw, headers=h)
    assert r.status_code == 200 and r.json()["inserted"] == 1
    d = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1")
    assert d["entity"] == "AF India" and d["amount"] == 2500.0 and d["net_amount"] == 2441.0
    assert d["donor_name"] == "Priya Sharma" and d["account_id"]
    assert d["notes"] == "giving page: monthly · sub_7"
    assert "ABCDE1234F" not in json.dumps(d)
    # a replay of the same signed delivery is a 2xx no-op (test_webhook_replay.py has the rest)
    r = TestClient(server.app).post("/give/india/webhook", content=raw, headers=h)
    assert r.status_code == 200 and r.json() == {"ok": True, "replay": True}


def test_payment_link_notes_win_over_its_internal_order(db, monkeypatch):
    """payment_link.paid also carries the link's order; the link holds the donor's notes."""
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("GET", "/payments/pay_1"): _payment()}))
    gi.handle_event({"event": "payment_link.paid", "payload": {
        "order": {"entity": {"entity": "order", "id": "order_1", "notes": []}},
        "payment_link": {"entity": {"entity": "payment_link", "id": "plink_1", "notes": {
            "source": "crm-give", "giving_frequency": "once", "name": "Priya Sharma",
            "pan": "ABCDE1234F", "address": "12 MG Road, Pune"}}},
        "payment": {"entity": {"id": "pay_1"}}}})
    d = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1")
    assert d["donor_name"] == "Priya Sharma" and d["notes"] == "giving page: one-time"


def test_subscription_id_lands_on_a_row_already_tagged(db, monkeypatch):
    """An earlier write without the subscription id (order.paid, the backstop pull) gets the
    row tagged, and upsert then keeps tagged rows' notes; the id must still land."""
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("GET", "/payments/pay_1"): _payment()}))
    notes = {"source": "crm-give", "giving_frequency": "month", "name": "Priya Sharma",
             "pan": "ABCDE1234F", "address": "12 MG Road, Pune"}
    gi.handle_event({"event": "order.paid", "payload": {
        "order": {"entity": {"entity": "order", "id": "order_1", "notes": notes}},
        "payment": {"entity": {"id": "pay_1"}}}})
    d = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1")
    assert d["account_id"] and d["notes"] == "giving page: monthly"
    gi.handle_event({"event": "subscription.charged", "payload": {
        "subscription": {"entity": {"entity": "subscription", "id": "sub_7", "notes": notes}},
        "payment": {"entity": {"id": "pay_1"}}}})
    d = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1")
    assert d["notes"] == "giving page: monthly · sub_7"


def test_unhandled_events_are_ignored(monkeypatch):
    monkeypatch.setattr(gi, "_rzp", FakeRzp({}))
    assert gi.handle_event({"event": "payment.failed", "payload": {
        "payment": {"entity": {"id": "pay_x"}}}}) == {"ignored": "payment.failed"}


# ------------------------------------------------------------------ PAN store
def test_pan_is_stored_admin_only(db, monkeypatch):
    import donation_pan
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("GET", "/payments/pay_1"): _payment()}))
    ev = {"event": "payment_link.paid", "payload": {
        "payment_link": {"entity": {"entity": "payment_link", "id": "plink_1", "notes": {
            "source": "crm-give", "giving_frequency": "once", "name": "Priya Sharma",
            "pan": "ABCDE1234F", "address": "12 MG Road, Pune"}}},
        "payment": {"entity": {"id": "pay_1"}}}}
    raw, h = _signed(ev)
    assert TestClient(server.app).post("/give/india/webhook", content=raw, headers=h).status_code == 200
    monkeypatch.setattr(server, "_is_admin", lambda u: True)
    got = donation_pan.getDonationPan("admin@x", "DON-RAZORPAY-pay_1")
    assert got["pan"] == "ABCDE1234F" and got["address"] == "12 MG Road, Pune"
    rows = donation_pan.listDonationPans("admin@x", since="2025-01-01")
    assert rows[0]["donor_name"] == "Priya Sharma" and rows[0]["amount"] == 2500.0
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    with pytest.raises(PermissionError):
        donation_pan.getDonationPan("someone@x", "DON-RAZORPAY-pay_1")
    with pytest.raises(PermissionError):
        donation_pan.listDonationPans("someone@x")
    # the PAN is in neither the donation row nor the change log
    assert "ABCDE1234F" not in json.dumps(webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1"))
    with webdb._conn() as c:
        assert not any("ABCDE1234F" in json.dumps(dict(r)) for r in c.execute("SELECT * FROM changelog"))


# ------------------------------------------------------------------ in-page Razorpay Checkout
def _sig(msg, key=b"ksec"):
    return hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()


def test_inline_one_time_makes_an_order(db, monkeypatch):
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_key", "ksec"))
    fake = FakeRzp({("POST", "/orders"): {"id": "order_1"}})
    monkeypatch.setattr(gi, "_rzp", fake)
    r = TestClient(server.app).post("/give/india/checkout/session",
                                    json={"frequency": "once", "preset": "2500", **DONOR})
    assert r.status_code == 200
    o = r.json()
    assert o["key"] == "rzp_test_key" and o["order_id"] == "order_1" and o["amount"] == 250000
    assert o["prefill"]["email"] == "priya@example.in" and o["notes"]["pan"] == "ABCDE1234F"
    assert fake.calls[0][2]["notes"]["giving_frequency"] == "once"


def test_inline_monthly_opens_a_subscription(db, monkeypatch):
    monkeypatch.setattr(gi, "RECURRING", True)
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_key", "ksec"))
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("POST", "/plans"): {"id": "plan_1"},
                                             ("POST", "/subscriptions"): {"id": "sub_9", "short_url": "x"}}))
    o = TestClient(server.app).post("/give/india/checkout/session",
                                    json={"frequency": "month", "amount": "1000", **DONOR}).json()
    assert o["subscription_id"] == "sub_9" and "order_id" not in o


def test_inline_validation_errors_are_json(db):
    r = TestClient(server.app).post("/give/india/checkout/session",
                                    json={"frequency": "once", "amount": "2500", **{**DONOR, "pan": ""}})
    assert r.status_code == 400 and "PAN" in r.json()["error"]


def test_verify_payment_signatures(db, monkeypatch):
    assert gi.verify_payment({"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1",
                              "razorpay_signature": _sig("order_1|pay_1")}, "ksec")
    assert gi.verify_payment({"razorpay_subscription_id": "sub_9", "razorpay_payment_id": "pay_1",
                              "razorpay_signature": _sig("pay_1|sub_9")}, "ksec")
    assert not gi.verify_payment({"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1",
                                  "razorpay_signature": "x"}, "ksec")
    monkeypatch.setattr(gi, "_keys", lambda: ("rzp_test_key", "ksec"))
    c = TestClient(server.app)
    good = {"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1",
            "razorpay_signature": _sig("order_1|pay_1")}
    assert c.post("/give/india/verify", json=good).json() == {"ok": True}
    assert c.post("/give/india/verify", json={**good, "razorpay_signature": "x"}).status_code == 400


def test_order_paid_webhook_takes_notes_from_the_order(db, monkeypatch):
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", SECRET)
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("GET", "/payments/pay_1"): _payment()}))
    ev = {"event": "order.paid", "payload": {
        "order": {"entity": {"entity": "order", "id": "order_1", "notes": {
            "source": "crm-give", "giving_frequency": "once", "name": "Priya Sharma",
            "pan": "ABCDE1234F", "address": "12 MG Road, Pune"}}},
        "payment": {"entity": {"id": "pay_1"}}}}
    raw, h = _signed(ev)
    assert TestClient(server.app).post("/give/india/webhook", content=raw, headers=h).status_code == 200
    d = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1")
    assert d["donor_name"] == "Priya Sharma" and d["notes"] == "giving page: one-time"


def test_unconfirmed_thanks_never_says_nothing_was_charged(db):
    t = TestClient(server.app).get("/give/india/thanks?paid=0").text
    assert "couldn't confirm" in t and "Nothing was charged" not in t
    assert "has been" in TestClient(server.app).get("/give/india/thanks?paid=1").text


def test_pan_is_required_and_mobile_is_optional():
    base = {"name": "Priya", "email": "p@example.in", "address": "12 MG Road, Pune 411001", "citizen": "yes"}
    assert "PAN" in gi.validate(base)[1]
    assert "PAN" in gi.validate({**base, "no_80g": "yes"})[1]       # no way round it
    d, err = gi.validate({**base, "pan": "abcde1234f"})
    assert err == "" and d["pan"] == "ABCDE1234F" and d["phone"] == ""


def test_missing_name_pan_or_address_explains_why_we_ask():
    base = {"name": "Priya", "email": "p@example.in", "pan": "ABCDE1234F",
            "address": "12 MG Road, Pune 411001", "citizen": "yes"}
    for field in ("name", "pan", "address"):
        err = gi.validate({**base, field: ""})[1]
        assert err.endswith(gi.WHY_WE_ASK) and "Why we ask" in err, field
    assert "Why we ask" not in gi.validate({**base, "email": "nope"})[1]


def test_without_razorpay_subscriptions_the_page_is_one_time_only(db, monkeypatch):
    """Dec 2026: Subscriptions is off on our Razorpay account, so monthly/annual are hidden and
    refused — a stale page posting "month" gets an error, never a Razorpay call."""
    monkeypatch.setattr(gi, "RECURRING", False)
    fake = FakeRzp({})
    monkeypatch.setattr(gi, "_rzp", fake)
    c = TestClient(server.app)
    page = c.get("/give/india?f=month").text
    assert 'value="month"' not in page and 'value="year"' not in page and "How often" not in page
    assert '<input type="hidden" name="frequency" value="once">' in page and "autopay" not in page
    assert 'value="2500" checked' in page                                   # one-time amounts
    r = c.post("/give/india/checkout", data={"frequency": "month", "amount": "1000", **DONOR})
    assert r.status_code == 400 and "one-time gift" in r.text
    r = c.post("/give/india/checkout/session", json={"frequency": "year", "amount": "5000", **DONOR})
    assert r.status_code == 400 and "one-time gift" in r.json()["error"]
    assert fake.calls == []


def test_refund_events_move_the_gift_and_email_no_one(db, monkeypatch):
    """refund.processed, then refund.failed for a payment Razorpay still shows as refunded."""
    import fundraiser_notify
    import india_provisional_receipt as ipr
    import receipt_void
    mailed = []
    monkeypatch.setattr(ipr, "on_payment", lambda p: mailed.append(p["id"]))
    monkeypatch.setattr(fundraiser_notify, "on_gift", lambda did: mailed.append(did))
    notes = {"source": "crm-give", "giving_frequency": "once", "name": "Priya Sharma"}
    pay, refund = _payment(notes=notes), {"id": "rfnd_1", "amount": 250000, "status": "processed"}
    monkeypatch.setattr(gi, "_rzp", FakeRzp({("GET", "/payments/pay_1/refunds"): {"items": [refund]},
                                             ("GET", "/payments/pay_1"): pay}))
    did = "DON-RAZORPAY-pay_1"
    gi.handle_event({"event": "order.paid", "payload": {"payment": {"entity": {"id": "pay_1"}}}})
    assert mailed == ["pay_1"]
    webdb.update_fields("donations", "donation_id", did, {"receipt_no": "AF-RP001"})
    pay.update(status="refunded", amount_refunded=250000)
    gi.handle_event({"event": "refund.processed", "payload": {"payment": {"entity": {"id": "pay_1"}}}})
    receipt_void.run()
    row = webdb.one("donations", "donation_id", did)
    assert row["tag_type"] == "Reimbursement" and row["receipt_void"] and not server._is_giving(row)
    refund["status"] = "failed"
    gi.handle_event({"event": "refund.failed", "payload": {"refund": {"entity": {"payment_id": "pay_1"}}}})
    receipt_void.run()
    row = webdb.one("donations", "donation_id", did)
    assert row["tag_type"] == "Individual" and not row["receipt_void"] and server._is_giving(row)
    assert mailed == ["pay_1"]


def test_a_refunds_lookup_error_does_not_fail_the_webhook(db, monkeypatch):
    """Razorpay turns a webhook off after a day of errors: fall back to the payment's own figure."""
    def rzp(method, path, body=None):
        if path.endswith("/refunds"):
            raise RuntimeError("Razorpay refunds 403")
        return dict(_payment(), status="refunded", amount_refunded=250000)
    monkeypatch.setattr(gi, "_rzp", rzp)
    gi.handle_event({"event": "refund.processed", "payload": {"payment": {"entity": {"id": "pay_1"}}}})
    assert webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_1")["tag_type"] == "Reimbursement"


def test_no_provisional_receipt_for_a_gift_refunded_in_full():
    import time
    import india_provisional_receipt as ipr
    p = dict(_payment(notes={"source": "crm-give", "name": "Priya"}), created_at=int(time.time()))
    assert ipr.details(p) and ipr.details(dict(p, amount_refunded=100))
    assert ipr.details(dict(p, amount_refunded=250000)) is None
    assert ipr.details(dict(p, status="refunded", amount_refunded=250000)) is None
