"""Razorpay pull (the `razorpay_pull` money-chain task) DB-safety: captured-only,
insert-only-new, upsert that PRESERVES a manual donor mapping across re-pulls, and
full-refund → Reimbursement. No network — fetch_payments is faked.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import razorpay_api_import as rz  # noqa: E402
import webdb  # noqa: E402

CREATED = 1777593600  # 2026-05-01 UTC


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _pay(pid, paise, status="captured", refunded=0, created=CREATED, email="d@x.example.org"):
    return {"id": pid, "amount": paise, "amount_refunded": refunded, "status": status,
            "created_at": created, "currency": "INR", "email": email,
            "contact": "+911234567890", "method": "upi", "fee": 0, "tax": 0,
            "notes": {"name": "Test Donor"}, "description": ""}


def _rz_rows():
    return webdb.rows("donations", "source=?", ("razorpay_api",))


def test_run_inserts_captured_only(db, monkeypatch):
    pays = [_pay("pay_a", 1_000_000),                        # ₹10,000 captured → in
            _pay("pay_b", 500_000, status="authorized"),     # not captured → skipped
            _pay("pay_c", 200_000, refunded=200_000)]        # full refund → Reimbursement
    monkeypatch.setattr(rz, "fetch_payments", lambda since_unix=None: pays)
    out = rz.run()
    assert out["inserted"] == 2 and out["fetched"] == 3 and out["captured"] == 2
    ids = {r["donation_id"] for r in _rz_rows()}
    assert ids == {"DON-RAZORPAY-pay_a", "DON-RAZORPAY-pay_c"}
    a = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_a")
    assert a["amount"] == 10000.0 and a["entity"] == "AF India" and a["tag_type"] == "Individual"
    c = webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_c")
    assert c["tag_type"] == "Reimbursement"   # full refund nets to zero, never counts as giving


def test_repull_is_idempotent(db, monkeypatch):
    pays = [_pay("pay_a", 1_000_000)]
    monkeypatch.setattr(rz, "fetch_payments", lambda since_unix=None: pays)
    rz.run()
    out = rz.run()   # same payment again
    assert out["inserted"] == 0 and out["updated"] == 1
    assert len(_rz_rows()) == 1           # never duplicated


def test_repull_preserves_manual_donor_mapping(db, monkeypatch):
    """A human tags the gift to a donor; the next pull must keep that mapping."""
    monkeypatch.setattr(rz, "fetch_payments", lambda since_unix=None: [_pay("pay_a", 1_000_000)])
    rz.run()
    did = "DON-RAZORPAY-pay_a"
    webdb.update_fields("donations", "donation_id", did,
                        {"account_id": "ACC-IND-testdonor", "contact_id": "C-1",
                         "tag_source": "manual_ui"})
    out = rz.run()   # re-pull the same payment
    assert out["preserved"] >= 1
    row = webdb.one("donations", "donation_id", did)
    assert row["account_id"] == "ACC-IND-testdonor"
    assert row["contact_id"] == "C-1"
    assert len(_rz_rows()) == 1


def test_to_row_skips_uncaptured():
    assert rz._to_row(_pay("x", 100, status="failed")) is None
    assert rz._to_row(_pay("x", 100, status="captured")) is not None


def test_refund_after_the_gift_was_recorded_stops_it_counting(db, monkeypatch):
    """The gift is pulled and linked to a donor, then fully refunded: the next pull must make it
    a Reimbursement even though the donor link is kept (sandbox run, Dec 2026)."""
    monkeypatch.setattr(rz, "fetch_payments", lambda since_unix=None: [_pay("pay_a", 1_000_000)])
    rz.run()
    did = "DON-RAZORPAY-pay_a"
    webdb.update_fields("donations", "donation_id", did, {"account_id": "ACC-IND-x", "tag_source": "manual_ui"})
    monkeypatch.setattr(rz, "fetch_payments",
                        lambda since_unix=None: [_pay("pay_a", 1_000_000, refunded=1_000_000)])
    rz.run()
    row = webdb.one("donations", "donation_id", did)
    assert row["tag_type"] == "Reimbursement" and row["account_id"] == "ACC-IND-x"
