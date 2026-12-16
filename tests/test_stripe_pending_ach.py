"""A Stripe bank transfer (ACH) takes ~4 business days to clear. It shows up as a PENDING
gift as soon as the donor pays — on the donor's record, out of giving totals and receipts —
and becomes an ordinary gift once it settles. One that fails stays as a record, never a gift.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
from tests.conftest import USER  # noqa: E402
import receipts  # noqa: E402
import donor_portal  # noqa: E402
import server  # noqa: E402
import stripe_api_import as sai  # noqa: E402
import webdb  # noqa: E402

DID = "DON-STRIPE-py_1"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _charge(status, method="us_bank_account", paid=None):
    return {"id": "py_1", "status": status, "paid": status == "succeeded" if paid is None else paid,
            "amount": 153000, "amount_refunded": 0, "currency": "usd", "created": 1793922000,
            "description": "Donation to Avanti Fellows USA Donate from a donor",
            "payment_method_details": {"type": method},
            "billing_details": {"name": "Test Donor", "email": "dv@example.com"},
            "balance_transaction": {"fee": 3000, "net": 150000, "fee_details": [
                {"type": "application_fee", "amount": 2500}, {"type": "stripe_fee", "amount": 500}]}}


def test_only_bank_transfers_come_in_before_they_settle():
    assert sai._to_row(_charge("pending"))["source"] == sai.PENDING_SOURCE
    assert sai._to_row(_charge("failed"))["source"] == sai.FAILED_SOURCE
    assert sai._to_row(_charge("succeeded"))["source"] == "stripe_api"
    assert sai._to_row(_charge("pending", method="card")) is None    # a card is never "pending" for days
    assert sai._to_row(_charge("failed", method="card")) is None


def test_pending_transfer_is_visible_but_not_giving_and_not_receiptable(db):
    sai.upsert([sai._to_row(_charge("pending"))])
    row = webdb.one("donations", "donation_id", DID)
    assert row["amount"] == 1530.0 and row["donor_name"] == "Test Donor"
    webdb.update_fields("donations", "donation_id", DID, {"account_id": "ACC-D"})
    row = webdb.one("donations", "donation_id", DID)
    assert server._is_pending_gift(row) and not server._is_giving(row)
    assert server._donations_by_account().get("ACC-D", 0) == 0
    with pytest.raises(ValueError, match="isn't in the bank yet"):
        server.generateReceipt(USER, DID)
    portal = donor_portal.section("ACC-D", "AF USA")                  # on the public donor page as on its way,
    assert portal["gifts"] == [] and len(portal["pending"]) == 1   # not as a gift
    assert portal["total_str"] == "$0"


def test_settling_turns_the_same_row_into_a_gift_keeping_its_tag(db):
    sai.upsert([sai._to_row(_charge("pending"))])
    webdb.update_fields("donations", "donation_id", DID,
                        {"account_id": "ACC-D", "tag_source": "manual_ui"})
    sai.upsert([sai._to_row(_charge("succeeded"))])
    row = webdb.one("donations", "donation_id", DID)
    assert row["source"] == "stripe_api" and row["account_id"] == "ACC-D"
    assert not server._is_pending_gift(row) and server._is_giving(row)
    assert server._donations_by_account().get("ACC-D", 0) == 1530.0     # counted once
    assert receipts.variant_for(dict(row)) == "tax"


def test_failed_transfer_stays_as_a_record_never_a_gift(db):
    sai.upsert([sai._to_row(_charge("pending"))])
    webdb.update_fields("donations", "donation_id", DID, {"account_id": "ACC-D"})
    sai.upsert([sai._to_row(_charge("failed"))])
    row = webdb.one("donations", "donation_id", DID)
    assert row["source"] == sai.FAILED_SOURCE and row["tag_type"] == "Not a donation"
    assert not server._is_giving(row)
    assert receipts.variant_for(dict(row)) is None


def test_pending_transfer_shows_as_pending_in_bank_recon(db):
    sai.upsert([sai._to_row(_charge("pending"))])
    recon = server.getBankRecon("u", entity="AF USA")
    tab = next(p for p in recon["platforms"] if p["platform"] == "Stripe")
    assert tab["pending"] == 1 and tab["transactions"][0]["status"] == "pending"


def test_failure_never_seen_pending_is_not_recorded(db):
    st = sai.upsert([sai._to_row(_charge("failed"))])
    assert st["inserted"] == 0 and webdb.one("donations", "donation_id", DID) is None


def test_not_a_donation_never_gets_a_receipt():
    """receipts used its own copy of the noise tags, which lacked 'Not a donation'."""
    assert receipts.variant_for({"entity": "AF USA", "platform": "Stripe",
                                 "tag_type": "Not a donation"}) is None


def test_refund_after_the_gift_was_recorded_stops_it_counting(db):
    """Found in the sandbox run (Dec 2026): the gift is recorded and put on a donor's account,
    then refunded. The re-pull must turn it into a Reimbursement even though the donor link is
    kept — before the fix the kept tag_type left a refunded gift counting as giving."""
    sai.upsert([sai._to_row(_charge("succeeded", method="card"))])
    webdb.update_fields("donations", "donation_id", DID, {"account_id": "ACC-D", "tag_source": "manual_ui"})
    refunded = _charge("succeeded", method="card")
    refunded["amount_refunded"] = refunded["amount"]
    sai.upsert([sai._to_row(refunded)])
    row = webdb.one("donations", "donation_id", DID)
    assert row["tag_type"] == "Reimbursement" and row["account_id"] == "ACC-D"
    assert not server._is_giving(row)
    assert server._donations_by_account().get("ACC-D", 0) == 0


def test_partial_refund_keeps_the_gift(db):
    sai.upsert([sai._to_row(_charge("succeeded", method="card"))])
    webdb.update_fields("donations", "donation_id", DID, {"account_id": "ACC-D", "tag_source": "manual_ui"})
    part = _charge("succeeded", method="card")
    part["amount_refunded"] = 50000
    sai.upsert([sai._to_row(part)])
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Individual"


# --- a refund that fails. What Stripe does, from a sandbox run with pm_card_refundFail (16 Dec 2026):
# the charge's amount_refunded goes 0 -> full -> back to 0, then a refund.failed event.
def _refunded(**kw):
    ch = _charge("succeeded", **kw)
    return dict(ch, amount_refunded=ch["amount"])


def _account_notes(aid="ACC-D"):
    with webdb._conn() as c:
        return [r[0] for r in c.execute("SELECT new FROM changelog WHERE table_name='accounts' AND row_id=? "
                                        "AND action='refund failed'", (aid,))]


@pytest.mark.parametrize("tag", ["Individual", "Workplace-Match"])
def test_a_failed_refund_gives_the_gift_its_own_tag_back(db, tag):
    sai.upsert([sai._to_row(_charge("succeeded"))])
    webdb.update_fields("donations", "donation_id", DID,
                        {"account_id": "ACC-D", "tag_source": "manual_ui", "tag_type": tag})
    sai.upsert([sai._to_row(_refunded())])
    sai.upsert([sai._to_row(_refunded())])              # the pull re-reads it while the refund is in flight
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Reimbursement"
    sai.upsert([sai._to_row(_charge("succeeded"))])     # the bank sent it back
    row = webdb.one("donations", "donation_id", DID)
    assert row["tag_type"] == tag and row["account_id"] == "ACC-D" and row["net_amount"] == 1500.0
    assert server._is_giving(row)
    (note,) = _account_notes()
    assert "USD 1,530.00" in note and "NOT been repaid" in note and f"tagged {tag} again" in note
    sai.upsert([sai._to_row(_charge("succeeded"))])
    assert len(_account_notes()) == 1                   # said once


def test_a_refund_first_seen_refunded_then_failed_becomes_a_gift(db):
    sai.upsert([sai._to_row(_refunded())])
    sai.upsert([sai._to_row(_charge("succeeded"))])
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Individual"


def test_a_persons_own_reimbursement_tag_is_never_undone(db):
    """No refund behind it, or tagged again after a refund failed: the next pull leaves it."""
    sai.upsert([sai._to_row(_charge("succeeded"))])
    mine = {"account_id": "ACC-D", "tag_source": "manual_ui", "tag_type": "Reimbursement"}
    webdb.update_fields("donations", "donation_id", DID, mine)
    sai.upsert([sai._to_row(_charge("succeeded"))])
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Reimbursement"
    sai.upsert([sai._to_row(_refunded())])              # already Reimbursement: the refund changes nothing
    sai.upsert([sai._to_row(_charge("succeeded"))])
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Reimbursement"
    webdb.update_fields("donations", "donation_id", DID, {"tag_type": "Individual"})
    sai.upsert([sai._to_row(_refunded())])
    sai.upsert([sai._to_row(_charge("succeeded"))])     # refunded and failed: back to Individual
    webdb.update_fields("donations", "donation_id", DID, mine)
    sai.upsert([sai._to_row(_charge("succeeded"))])
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Reimbursement"


class _Resp:
    ok, status_code, text = True, 200, ""

    def __init__(self, body):
        self._b = body

    def json(self):
        return self._b


def test_the_pull_rereads_charges_behind_recent_refunds(db, monkeypatch):
    """A refund can fail 30 days on; the charge is older than the pull's 14-day window by then."""
    sai.upsert([sai._to_row(_charge("succeeded"))])
    sai.upsert([sai._to_row(_refunded())])
    asked = []

    def get(url, auth=None, params=None, timeout=None):
        asked.append(url)
        if url.endswith("/refunds"):
            assert "data.charge.balance_transaction" in params["expand[]"]
            return _Resp({"data": [{"id": "re_1", "status": "failed", "charge": _charge("succeeded")},
                                   {"id": "re_2", "status": "failed", "charge": None}], "has_more": False})
        return _Resp({"data": [], "has_more": False})
    monkeypatch.setattr(sai, "_load_key", lambda: "sk_test_x")
    monkeypatch.setattr(sai.requests, "get", get)
    res = sai.run()
    assert "refunds_error" not in res and any(u.endswith("/refunds") for u in asked)
    assert webdb.one("donations", "donation_id", DID)["tag_type"] == "Individual"


def test_a_refunds_outage_does_not_stop_the_gifts(db, monkeypatch):
    monkeypatch.setattr(sai, "fetch_charges", lambda since_unix=None: [_charge("succeeded")])
    monkeypatch.setattr(sai, "fetch_payouts", lambda: [])
    monkeypatch.setattr(sai, "fetch_refunded_charges", lambda: (_ for _ in ()).throw(RuntimeError("Stripe refunds 500")))
    res = sai.run()
    assert res["inserted"] == 1 and "Stripe refunds 500" in res["refunds_error"]
