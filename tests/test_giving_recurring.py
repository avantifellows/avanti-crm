"""Cancelling a recurring giving-page gift from the donor's own /donor/<token> page."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import server  # noqa: E402
import giving  # noqa: E402
import giving_india  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    server._DONOR_HITS.clear()
    webdb.insert("accounts", {"account_id": "ACC-M", "account_name": "Meera Patel", "type": "Individual",
                              "public_token": "tok_meera_0123456789abcdef"})
    webdb.insert("accounts", {"account_id": "ACC-O", "account_name": "Other Donor", "type": "Individual",
                              "public_token": "tok_other_0123456789abcdef"})
    for did, acct, plat, ent, cur, notes in (
            ("DON-STRIPE-ch_1", "ACC-M", "Stripe", "AF USA", "USD", "giving page: monthly · sub_S1"),
            ("DON-RAZORPAY-pay_1", "ACC-M", "Razorpay", "AF India", "INR", "giving page: annual · sub_R1"),
            ("DON-STRIPE-ch_2", "ACC-M", "Stripe", "AF USA", "USD", "giving page: one-time"),
            ("DON-STRIPE-ch_9", "ACC-O", "Stripe", "AF USA", "USD", "giving page: monthly · sub_OTHER")):
        webdb.insert("donations", {"donation_id": did, "account_id": acct, "platform": plat, "entity": ent,
                                   "currency": cur, "amount": 50.0 if cur == "USD" else 10000.0,
                                   "date": "2026-10-01", "tag_type": "Individual", "notes": notes})
    return p


class Calls(list):
    def stripe(self, method, path, data=None, params=None):
        self.append(("stripe", method, path))
        return {"status": "active"} if method == "GET" else {"status": "canceled"}

    def rzp(self, method, path, body=None):
        self.append(("rzp", method, path, body))
        return {"status": "active"} if method == "GET" else {"status": "cancelled"}


@pytest.fixture
def calls(monkeypatch):
    c = Calls()
    monkeypatch.setattr(giving, "_stripe", c.stripe)
    monkeypatch.setattr(giving_india, "_rzp", c.rzp)
    return c


def test_portal_lists_running_recurring_gifts(db, calls):
    r = TestClient(server.app).get("/donor/tok_meera_0123456789abcdef")
    assert r.status_code == 200 and "Recurring gifts" in r.text
    assert "$50 monthly" in r.text and "₹10,000 annual" in r.text
    assert "sub_OTHER" not in r.text                     # another donor's gift never shows


def test_cancelled_upstream_is_hidden(db, monkeypatch):
    monkeypatch.setattr(giving, "_stripe", lambda *a, **k: {"status": "canceled"})
    monkeypatch.setattr(giving_india, "_rzp", lambda *a, **k: {"status": "cancelled"})
    assert "Recurring gifts" not in TestClient(server.app).get("/donor/tok_meera_0123456789abcdef").text


def test_donor_cancels_stripe_and_razorpay(db, calls):
    c = TestClient(server.app)
    r = c.post("/donor/tok_meera_0123456789abcdef/recurring/cancel",
               data={"platform": "Stripe", "sub": "sub_S1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("?recurring=cancelled")
    assert ("stripe", "DELETE", "/subscriptions/sub_S1") in calls
    c.post("/donor/tok_meera_0123456789abcdef/recurring/cancel",
           data={"platform": "Razorpay", "sub": "sub_R1"}, follow_redirects=False)
    assert ("rzp", "POST", "/subscriptions/sub_R1/cancel", {"cancel_at_cycle_end": 0}) in calls
    assert "has been cancelled" in c.get("/donor/tok_meera_0123456789abcdef?recurring=cancelled").text


def test_cannot_cancel_someone_elses_gift(db, calls):
    c = TestClient(server.app)
    r = c.post("/donor/tok_meera_0123456789abcdef/recurring/cancel",
               data={"platform": "Stripe", "sub": "sub_OTHER"}, follow_redirects=False)
    assert r.status_code == 404 and not any(m == "DELETE" for _, m, *_ in calls)
    assert c.post("/donor/badtokenbadtokenbad/recurring/cancel",
                  data={"platform": "Stripe", "sub": "sub_S1"}).status_code == 404
