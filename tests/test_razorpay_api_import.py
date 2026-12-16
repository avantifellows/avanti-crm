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
    monkeypatch.setattr(rz, "_get", FakeGet())     # no refunds unless a test says so
    monkeypatch.setattr(rz, "_load_keys", lambda: pytest.fail("a test reached for the real Razorpay keys"))
    return p


class FakeGet:
    """Razorpay's GETs: /refunds, /payments/<id>/refunds and /payments/<id>."""
    def __init__(self, refunds=(), payments=()):
        self.refunds, self.payments, self.calls = list(refunds), {p["id"]: p for p in payments}, []

    def __call__(self, path, **params):
        self.calls.append(path)
        if path == "/refunds":
            return {"items": self.refunds[params["skip"]:params["skip"] + params["count"]]}
        if path.endswith("/refunds"):
            return {"items": [r for r in self.refunds if r["payment_id"] == path.split("/")[2]]}
        return self.payments[path.split("/")[2]]


def _rf(pid, paise, status="processed"):
    return {"id": f"rfnd_{pid}_{status}", "payment_id": pid, "amount": paise, "status": status}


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


# --- refunds. Razorpay's docs do not say whether a full refund turns the payment's status to
# "refunded", nor whether a failed refund comes off amount_refunded, so both are covered.
DID = "DON-RAZORPAY-pay_a"


def _run(monkeypatch, payments, refunds=(), behind=()):
    monkeypatch.setattr(rz, "fetch_payments", lambda since_unix=None: payments)
    monkeypatch.setattr(rz, "_get", FakeGet(refunds, behind))
    return rz.run()


def _linked(monkeypatch, tag="Individual"):
    _run(monkeypatch, [_pay("pay_a", 1_000_000)])
    webdb.update_fields("donations", "donation_id", DID,
                        {"account_id": "ACC-IND-x", "tag_source": "manual_ui", "tag_type": tag})


def _tag():
    return webdb.one("donations", "donation_id", DID)["tag_type"]


@pytest.mark.parametrize("status", ["captured", "refunded"])
def test_a_full_refund_counts_whatever_status_the_payment_gets(db, monkeypatch, status):
    _linked(monkeypatch)
    _run(monkeypatch, [_pay("pay_a", 1_000_000, status=status, refunded=1_000_000)], [_rf("pay_a", 1_000_000)])
    assert _tag() == "Reimbursement"


@pytest.mark.parametrize("tag", ["Individual", "Workplace-Match"])
@pytest.mark.parametrize("after", [("captured", 0), ("captured", 1_000_000), ("refunded", 1_000_000)])
def test_a_failed_refund_gives_the_gift_its_own_tag_back(db, monkeypatch, tag, after):
    _linked(monkeypatch, tag)
    full = [_pay("pay_a", 1_000_000, refunded=1_000_000)]
    _run(monkeypatch, full, [_rf("pay_a", 1_000_000, "pending")])
    assert _tag() == "Reimbursement"
    status, still = after
    for _ in range(2):
        _run(monkeypatch, [_pay("pay_a", 1_000_000, status=status, refunded=still)],
             [_rf("pay_a", 1_000_000, "failed")])
    row = webdb.one("donations", "donation_id", DID)
    assert row["tag_type"] == tag and row["account_id"] == "ACC-IND-x" and row["net_amount"] == 10000.0
    with webdb._conn() as c:
        (note,) = [r[0] for r in c.execute("SELECT new FROM changelog WHERE table_name='accounts' AND "
                                           "row_id='ACC-IND-x' AND action='refund failed'")]
    assert note.startswith("Razorpay refund of INR 10,000.00") and f"tagged {tag} again" in note


def test_a_second_refund_after_a_failed_one_counts_once(db, monkeypatch):
    _linked(monkeypatch)
    _run(monkeypatch, [_pay("pay_a", 1_000_000, refunded=1_000_000)],
         [_rf("pay_a", 1_000_000, "failed"), _rf("pay_a", 400_000)])
    row = webdb.one("donations", "donation_id", DID)
    assert row["tag_type"] == "Individual" and row["net_amount"] == 6000.0      # only the ₹4,000 went back


def test_a_persons_own_reimbursement_tag_is_never_undone(db, monkeypatch):
    _linked(monkeypatch, "Reimbursement")
    _run(monkeypatch, [_pay("pay_a", 1_000_000)])
    assert _tag() == "Reimbursement"


def test_the_pull_rereads_payments_behind_recent_refunds(db, monkeypatch):
    """The payment left the 7-day window long ago; its refund is from today."""
    _linked(monkeypatch)
    out = _run(monkeypatch, [], [_rf("pay_a", 1_000_000)],
               behind=[_pay("pay_a", 1_000_000, status="refunded", refunded=1_000_000)])
    assert _tag() == "Reimbursement" and "refunds_error" not in out


def test_refunds_are_paged(db, monkeypatch):
    monkeypatch.setattr(rz, "_get", FakeGet([_rf(f"pay_{i}", 100) for i in range(150)]))
    assert len(rz.refunded_payment_ids()) == 150


def test_a_refund_the_api_does_not_list_is_still_a_refund(db, monkeypatch):
    _linked(monkeypatch)
    _run(monkeypatch, [_pay("pay_a", 1_000_000, refunded=1_000_000)], [])
    assert _tag() == "Reimbursement"


def test_a_refunds_outage_does_not_stop_the_gifts(db, monkeypatch):
    monkeypatch.setattr(rz, "fetch_payments", lambda since_unix=None: [
        _pay("pay_a", 1_000_000), _pay("pay_b", 500_000, refunded=500_000)])

    def down(path, **params):
        raise RuntimeError("Razorpay refunds 500")
    monkeypatch.setattr(rz, "_get", down)
    out = rz.run()
    assert out["inserted"] == 2 and "Razorpay refunds 500" in out["refunds_error"]
    assert webdb.one("donations", "donation_id", "DON-RAZORPAY-pay_b")["tag_type"] == "Reimbursement"
