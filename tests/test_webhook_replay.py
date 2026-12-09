"""Replay protection on the Razorpay webhook (/give/india/webhook, webhook_replay.py): a signed
delivery is processed once; the same event again (same id, or the same signed body under a new
id) is a 2xx no-op; a failed run releases its claim so Razorpay's retry is processed; an event
older than Razorpay's retry window is ignored; a bad signature is still refused."""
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
from fastapi.testclient import TestClient  # noqa: E402

import giving_india as gi  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
import webhook_replay  # noqa: E402

SECRET = "rzp_whsec_test"
URL = "/give/india/webhook"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setenv("RAZORPAY_WEBHOOK_SECRET", SECRET)
    webdb.ensure_schema()
    return p


@pytest.fixture
def calls(monkeypatch):
    """handle_event replaced by a recorder: what the webhook actually processed."""
    seen = []
    monkeypatch.setattr(gi, "handle_event", lambda ev: seen.append(ev) or {"inserted": 1})
    return seen


def _event(pid="pay_T1", created_at=None):
    return {"entity": "event", "event": "payment_link.paid",
            "created_at": int(time.time()) if created_at is None else created_at,
            "payload": {"payment": {"entity": {"id": pid}}}}


def _post(body: dict, event_id="evt_T1", secret=SECRET, raw=None):
    raw = raw if raw is not None else json.dumps(body).encode()
    h = {"X-Razorpay-Signature": hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest(),
         "Content-Type": "application/json"}
    if event_id:
        h["X-Razorpay-Event-Id"] = event_id
    return TestClient(server.app).post(URL, content=raw, headers=h)


def test_first_delivery_is_processed_and_a_replay_is_not(db, monkeypatch):
    """End to end through the real handler: one donations row, and the replay writes nothing."""
    fake = {"id": "pay_T1", "status": "captured", "amount": 250000, "fee": 5000, "tax": 900,
            "amount_refunded": 0, "created_at": int(time.time()), "currency": "INR",
            "email": "asha@example.com", "contact": "+91 90000 00001", "method": "upi",
            "description": "Gift", "notes": {"source": "crm-give", "giving_frequency": "once",
                                             "name": "Asha Example"}}
    rzp = []
    monkeypatch.setattr(gi, "_rzp", lambda m, p, b=None: rzp.append(p) or fake)
    raw = json.dumps(_event()).encode()
    r = _post(None, raw=raw)
    assert r.status_code == 200 and r.json()["inserted"] == 1
    assert webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_T1")["donor_name"] == "Asha Example"
    r = _post(None, raw=raw)                                   # Razorpay resends it
    assert r.status_code == 200 and r.json() == {"ok": True, "replay": True}
    assert rzp == ["/payments/pay_T1"]                         # fetched and processed once


def test_replay_under_a_fresh_event_id_is_still_a_replay(db, calls):
    """The event-id header is not signed: the body hash is what catches a re-sent capture."""
    ev = _event()
    assert _post(ev, event_id="evt_A").status_code == 200
    r = _post(ev, event_id="evt_FORGED")
    assert r.status_code == 200 and r.json()["replay"] is True
    r = _post(ev, event_id="")                                 # and with no id at all
    assert r.status_code == 200 and r.json()["replay"] is True
    assert len(calls) == 1


def test_same_event_id_is_a_replay_even_if_the_body_differs(db, calls):
    assert _post(_event(), event_id="evt_B").status_code == 200
    ev = _event()
    ev["created_at"] += 1                                      # a re-serialised resend
    assert _post(ev, event_id="evt_B").json()["replay"] is True
    assert _post(_event("pay_T2"), event_id="evt_C").json()["inserted"] == 1   # a new event is not
    assert len(calls) == 2


def test_bad_signature_is_refused_and_not_recorded(db, calls):
    ev = _event()
    r = _post(ev, secret="not-the-secret")
    assert r.status_code == 400 and r.json() == {"error": "bad signature"}
    assert calls == []
    assert _post(ev).json()["inserted"] == 1                   # the genuine delivery still lands


def test_a_failed_run_releases_its_claim_so_the_retry_is_processed(db, monkeypatch):
    runs = []

    def flaky(ev):
        runs.append(ev)
        if len(runs) == 1:
            raise RuntimeError("Razorpay API timed out")
        return {"inserted": 1}
    monkeypatch.setattr(gi, "handle_event", flaky)
    ev = _event()
    assert _post(ev).status_code == 500
    r = _post(ev)
    assert r.status_code == 200 and r.json()["inserted"] == 1
    assert len(runs) == 2


def test_a_delivery_already_being_processed_gets_a_retryable_answer(db, calls):
    raw = json.dumps(_event()).encode()
    state, key = webhook_replay.claim("razorpay", "evt_T1", raw, "payment_link.paid")
    assert state == "new"
    r = _post(None, raw=raw)                                   # Razorpay's 5-second resend
    assert r.status_code == 409 and calls == []
    webhook_replay.done(key)
    assert _post(None, raw=raw).json()["replay"] is True


def test_events_older_than_the_retry_window_are_ignored(db, calls):
    old = int(time.time()) - webhook_replay.MAX_AGE - 60
    r = _post(_event(created_at=old))
    assert r.status_code == 200 and r.json() == {"ok": True, "ignored": "stale"}
    assert calls == []
    assert _post(_event(created_at=int(time.time()) - 23 * 3600)).json()["inserted"] == 1   # a late retry


def test_too_old():
    now = 1_800_000_000
    assert webhook_replay.too_old(now - webhook_replay.MAX_AGE - 1, now)
    assert not webhook_replay.too_old(now - 24 * 3600, now)
    assert not webhook_replay.too_old(None, now) and not webhook_replay.too_old("x", now)
