"""The public /give page: Stripe Checkout for one-time / monthly / annual gifts, and the
signed webhook that writes each settled gift into donations. Stripe is faked — `_stripe`
is replaced by a dict of canned responses — so nothing leaves the machine."""
import hashlib
import hmac
import json
import os
import tempfile
import time

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import server  # noqa: E402
import giving  # noqa: E402
import stripe_api_import  # noqa: E402
import receipts  # noqa: E402
import stripe_api_import  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

SECRET = "whsec_test"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    server._DONOR_HITS.clear()
    return p


def _charge(cid="ch_1", cus=None, method="us_bank_account"):
    return {"id": cid, "paid": True, "status": "succeeded", "amount": 10000, "amount_refunded": 0,
            "created": 1761264000, "currency": "usd", "description": "One-time gift",
            "billing_details": {"name": "Meera Patel", "email": None},
            "customer": cus or {"id": "cus_1", "email": "meera@example.com", "metadata": {}},
            "payment_method_details": {"type": method},
            "balance_transaction": {"fee": 80, "net": 9920,
                                    "fee_details": [{"type": "stripe_fee", "amount": 80}]}}


class FakeStripe:
    """Stands in for giving._stripe: records calls, answers from `routes`."""
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def __call__(self, method, path, data=None, params=None):
        self.calls.append((method, path, data, params))
        for (m, prefix), resp in self.routes.items():
            if m == method and path.startswith(prefix):
                return resp(data, params) if callable(resp) else resp
        raise AssertionError(f"unexpected Stripe call {method} {path}")


def _signed(body: dict, secret=SECRET, ts=None):
    raw = json.dumps(body).encode()
    ts = ts or int(time.time())
    sig = hmac.new(secret.encode(), f"{ts}.".encode() + raw, hashlib.sha256).hexdigest()
    return raw, {"Stripe-Signature": f"t={ts},v1={sig}", "Content-Type": "application/json"}


# ------------------------------------------------------------------ pure pieces
def test_parse_amount_bounds():
    assert giving.parse_amount("250") == 25000
    assert giving.parse_amount("$1,000.50") == 100050
    assert giving.parse_amount("4.99") is None
    assert giving.parse_amount("25001") is None
    assert giving.parse_amount("abc") is None and giving.parse_amount("") is None


def test_checkout_params_one_time_vs_recurring():
    once = giving.checkout_params("once", 25000, "https://crm.example")
    assert once["mode"] == "payment" and once["submit_type"] == "donate"
    assert once["customer_creation"] == "always"
    assert once["payment_method_types[0]"] == "us_bank_account"      # ACH listed first
    assert "line_items[0][price_data][recurring][interval]" not in once
    assert once["success_url"].endswith("session_id={CHECKOUT_SESSION_ID}")
    for f in ("month", "year"):
        p = giving.checkout_params(f, 5000, "https://crm.example")
        assert p["mode"] == "subscription"
        assert p["line_items[0][price_data][recurring][interval]"] == f
        assert p["metadata[giving_frequency]"] == f
        assert "customer_creation" not in p and "submit_type" not in p   # payment-mode only


def test_checkout_always_charges_dollars():
    """No rupee price for a visitor from India (Stripe Adaptive Pricing), on every frequency."""
    for f in ("once", "month", "year"):
        assert giving.checkout_params(f, 5000, "https://x")["adaptive_pricing[enabled]"] == "false"


def test_verify_signature():
    raw, h = _signed({"a": 1})
    assert giving.verify_signature(raw, h["Stripe-Signature"], SECRET)
    assert not giving.verify_signature(raw + b" ", h["Stripe-Signature"], SECRET)
    assert not giving.verify_signature(raw, h["Stripe-Signature"], "whsec_other")
    old_raw, old_h = _signed({"a": 1}, ts=int(time.time()) - 3600)
    assert not giving.verify_signature(old_raw, old_h["Stripe-Signature"], SECRET)
    assert not giving.verify_signature(raw, "", SECRET)


def test_to_row_reads_frequency_and_customer_email():
    cus = {"id": "cus_1", "email": "meera@example.com",
           "metadata": {"giving_frequency": "month", "subscription": "sub_9"}}
    r = stripe_api_import._to_row(_charge(cus=cus))
    assert r["donor_email"] == "meera@example.com"      # billing name present, email from customer
    assert r["notes"] == "giving page: monthly · sub_9"
    assert r["payment_method"] == "Stripe (us_bank_account)"
    assert stripe_api_import._to_row(_charge())["notes"] == ""


def test_receipt_says_bank_transfer_for_ach():
    m = receipts._method_label
    assert m({"platform": "Stripe", "payment_method": "Stripe (us_bank_account)"}, "tax") == "Online (bank transfer)"
    assert m({"platform": "Stripe", "payment_method": "Stripe (card)"}, "tax") == "Online (card)"


# ------------------------------------------------------------------ routes
def test_give_page_is_public(db):
    c = TestClient(server.app)
    r = c.get("/give?f=month")
    assert r.status_code == 200 and "Make a gift" in r.text
    assert 'value="month" checked' in r.text and "$50" in r.text
    assert server._is_public("/give") and server._is_public("/give/webhook")
    assert not server._is_public("/giveaway")


def test_checkout_redirects_to_stripe(db, monkeypatch):
    fake = FakeStripe({("POST", "/checkout/sessions"): {"url": "https://checkout.stripe.com/c/x"}})
    monkeypatch.setattr(giving, "_stripe", fake)
    c = TestClient(server.app)
    r = c.post("/give/checkout", data={"frequency": "year", "preset": "500", "amount": ""},
               follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "https://checkout.stripe.com/c/x"
    sent = fake.calls[0][2]
    assert sent["mode"] == "subscription" and sent["line_items[0][price_data][unit_amount]"] == 50000
    # the typed amount wins over a preset
    c.post("/give/checkout", data={"frequency": "once", "preset": "100", "amount": "75"},
           follow_redirects=False)
    assert fake.calls[1][2]["line_items[0][price_data][unit_amount]"] == 7500


def test_checkout_rejects_bad_amount_and_stripe_errors(db, monkeypatch):
    c = TestClient(server.app)
    r = c.post("/give/checkout", data={"frequency": "once", "amount": "2"})
    assert r.status_code == 400 and "between $5" in r.text

    def boom(*a, **k):
        raise RuntimeError("stripe down")
    monkeypatch.setattr(giving, "_stripe", boom)
    r = c.post("/give/checkout", data={"frequency": "once", "amount": "50"})
    assert r.status_code == 502 and "try again" in r.text


def test_live_key_refused_off_prod(monkeypatch):
    monkeypatch.setenv("STRIPE_API_KEY", "sk_live_x")
    monkeypatch.setenv("AVANTI_ENV", "staging")
    with pytest.raises(RuntimeError, match="TEST key"):
        giving._key()
    monkeypatch.setenv("STRIPE_API_KEY", "sk_test_x")
    assert giving._key() == "sk_test_x"


def test_thanks_page(db, monkeypatch):
    sess = {"customer_details": {"name": "Meera Patel"}, "amount_total": 5000,
            "metadata": {"giving_frequency": "month"}, "payment_status": "unpaid"}
    monkeypatch.setattr(giving, "_stripe", FakeStripe({("GET", "/checkout/sessions/"): sess}))
    r = TestClient(server.app).get("/give/thanks?session_id=cs_test_1")
    assert "Thank you, Meera" in r.text and "$50.00 every month" in r.text
    assert "bank transfer is processing" in r.text


# ------------------------------------------------------------------ webhook → donations
def test_webhook_needs_secret_and_valid_signature(db, monkeypatch):
    c = TestClient(server.app)
    monkeypatch.delenv("STRIPE_WEBHOOK_SECRET", raising=False)
    raw, h = _signed({"type": "charge.succeeded"})
    assert c.post("/give/webhook", content=raw, headers=h).status_code == 503
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    raw, h = _signed({"type": "charge.succeeded"}, secret="whsec_wrong")
    assert c.post("/give/webhook", content=raw, headers=h).status_code == 400


def test_charge_succeeded_lands_in_donations(db, monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    fake = FakeStripe({("GET", "/charges/ch_1"): _charge()})
    monkeypatch.setattr(giving, "_stripe", fake)
    raw, h = _signed({"type": "charge.succeeded", "data": {"object": {"id": "ch_1"}}})
    r = TestClient(server.app).post("/give/webhook", content=raw, headers=h)
    assert r.status_code == 200 and r.json()["inserted"] == 1
    d = webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")
    assert d["amount"] == 100.0 and d["net_amount"] == 99.2 and d["entity"] == "AF USA"
    assert d["account_id"], "donor should be attached to an Individual account"
    # a replay is an update, not a second gift
    r = TestClient(server.app).post("/give/webhook", content=raw, headers=h)
    assert r.json()["inserted"] == 0 and r.json()["updated"] == 1


def test_bank_transfer_pending_then_failed(db, monkeypatch):
    """An ACH gift shows as on its way the moment it is pending, and a bounce is recorded
    without counting as giving: the importer's lifecycle, driven by the webhook."""
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    c = TestClient(server.app)
    pend = dict(_charge(), paid=False, status="pending")
    monkeypatch.setattr(giving, "_stripe", FakeStripe({("GET", "/charges/ch_1"): pend}))
    raw, h = _signed({"type": "charge.pending", "data": {"object": {"id": "ch_1"}}})
    assert c.post("/give/webhook", content=raw, headers=h).json()["inserted"] == 1
    d = webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")
    assert d["source"] == stripe_api_import.PENDING_SOURCE and server._is_pending_gift(d)
    monkeypatch.setattr(giving, "_stripe", FakeStripe(
        {("GET", "/charges/ch_1"): dict(pend, status="failed")}))
    raw, h = _signed({"type": "charge.failed", "data": {"object": {"id": "ch_1"}}})
    assert c.post("/give/webhook", content=raw, headers=h).status_code == 200
    d = webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")
    assert not server._is_giving(d)


def test_checkout_completed_tags_customer_and_recording_frequency(db, monkeypatch):
    monkeypatch.setenv("STRIPE_WEBHOOK_SECRET", SECRET)
    cus_after = {"id": "cus_1", "email": "meera@example.com",
                 "metadata": {"giving_frequency": "month", "subscription": "sub_9"}}
    fake = FakeStripe({("POST", "/customers/cus_1"): cus_after,
                       ("GET", "/charges"): {"data": [_charge(cus=cus_after, method="card")]}})
    monkeypatch.setattr(giving, "_stripe", fake)
    ev = {"type": "checkout.session.completed", "data": {"object": {
        "customer": "cus_1", "subscription": "sub_9",
        "metadata": {"source": "crm-give", "giving_frequency": "month"}}}}
    raw, h = _signed(ev)
    assert TestClient(server.app).post("/give/webhook", content=raw, headers=h).status_code == 200
    assert fake.calls[0][2] == {"metadata[giving_frequency]": "month",
                                "metadata[subscription]": "sub_9"}
    assert webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")["notes"] == \
        "giving page: monthly · sub_9"


def test_other_checkouts_and_events_are_ignored(monkeypatch):
    monkeypatch.setattr(giving, "_stripe", FakeStripe({}))   # any call would fail the test
    assert giving.handle_event({"type": "checkout.session.completed",
                                "data": {"object": {"metadata": {}}}}) == {
        "ignored": "checkout.session.completed"}
    assert giving.handle_event({"type": "invoice.paid", "data": {"object": {}}}) == {
        "ignored": "invoice.paid"}


def test_fallback_page_links_to_the_main_donate_pages(db):
    r = TestClient(server.app).get("/give")
    assert "https://www.avantifellows.org/donate" in r.text      # India's own page
    assert "https://avantifellowsusa.org/donate" in r.text       # wire details live there
    assert "Zelle" not in r.text           # Zelle caps a first payment at ~$500: not for big gifts


# ------------------------------------------------------------------ in-page (embedded) checkout
def test_embedded_params_use_one_return_url():
    p = giving.checkout_params("month", 5000, "https://crm.avantifellows.org", embedded=True)
    assert p["ui_mode"] == "embedded"
    assert p["return_url"] == "https://crm.avantifellows.org/give/thanks?session_id={CHECKOUT_SESSION_ID}"
    assert "success_url" not in p and "cancel_url" not in p
    hosted = giving.checkout_params("month", 5000, "https://x")
    assert "ui_mode" not in hosted and hosted["success_url"] and hosted["cancel_url"]


def test_session_endpoint_returns_client_secret(db, monkeypatch):
    fake = FakeStripe({("POST", "/checkout/sessions"): {"client_secret": "cs_test_secret_1"}})
    monkeypatch.setattr(giving, "_stripe", fake)
    monkeypatch.setenv("STRIPE_PUBLISHABLE_KEY", "pk_test_1")
    c = TestClient(server.app)
    r = c.post("/give/checkout/session", json={"frequency": "year", "amount": "500"})
    assert r.status_code == 200 and r.json() == {"client_secret": "cs_test_secret_1",
                                                 "publishable_key": "pk_test_1"}
    assert fake.calls[0][2]["ui_mode"] == "embedded"
    r = c.post("/give/checkout/session", json={"frequency": "once", "amount": "1"})
    assert r.status_code == 400 and "between $5" in r.json()["error"]


def test_page_mounts_stripe_in_place():
    h = giving.give_html("once")
    assert 'id="checkout"' in h and "initEmbeddedCheckout" in h and "/give/checkout/session" in h
    assert 'action="/give/checkout"' in h          # the no-JavaScript fallback still posts



def test_large_gifts_are_pointed_at_the_wire_card_right_under_the_button():
    page = giving.give_html()
    callout = page.index('<p class="big"><b>Giving more than $25,000?</b>')
    assert page.index('id="go"') < callout < page.index('Payments are handled securely by Stripe')
    assert 'href="https://avantifellowsusa.org/donate#afd-wire" target="_top">See our wire transfer details' in page


def test_webhook_failed_refund_puts_the_gift_back(db, monkeypatch):
    """refund.* events carry the refund, not the charge: the charge it was for is re-read."""
    state = {"refunded": 10000}
    fake = FakeStripe({("GET", "/charges/ch_1"): lambda d, p: dict(_charge(), amount_refunded=state["refunded"])})
    monkeypatch.setattr(giving, "_stripe", fake)
    giving.handle_event({"type": "charge.refunded", "data": {"object": {"id": "ch_1"}}})
    assert webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")["tag_type"] == "Reimbursement"
    state["refunded"] = 0
    giving.handle_event({"type": "refund.failed", "data": {"object": {"id": "re_1", "charge": "ch_1"}}})
    row = webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")
    assert row["tag_type"] == "Individual" and server._is_giving(row)
    assert giving.handle_event({"type": "refund.failed", "data": {"object": {"id": "re_2", "charge": None}}}) == {
        "skipped": "refund has no charge"}
