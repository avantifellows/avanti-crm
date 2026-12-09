"""Stripe gifts must sit under the deposit that actually delivered their cash, and only a
fee-sized gap may be booked as a fee. The six-hourly reconcile left them on date guesses (Bank
Recon's "Doesn't add up" read 11, Nov 2026): a clearing bank transfer rode into a same-day
gift's payout, and a charge linked to the wrong payout was booked as a "$5,240 fee"."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import reconcile_only  # noqa: E402
import stripe_api_import as sai  # noqa: E402
import webdb  # noqa: E402
from donations_ingest import reconcile_bank_deposits  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _dep(did, date, amount):
    webdb.insert("donations", {"donation_id": did, "platform": "Chase", "entity": "AF USA",
                               "date": date, "amount": amount, "tag_type": "Bank-Deposit",
                               "bank_ref": "ORIG CO NAME:STRIPE", "source": "stripe_fc"})


def _gift(did, date, amount, net, **kw):
    row = {"donation_id": did, "platform": "Stripe", "entity": "AF USA", "date": date,
           "amount": amount, "net_amount": net, "tag_type": "Individual",
           "account_id": "ACC-A", "source": "stripe_api"}
    row.update(kw)
    webdb.insert("donations", row)


def test_a_clearing_transfer_never_rides_into_a_same_day_gifts_payout(db):
    _dep("DEP-1104", "2026-11-04", 940.36)
    _gift("DON-STRIPE-ch_v", "2026-11-02", 1000.0, 950.70)
    _gift("DON-STRIPE-py_d", "2026-11-02", 1530.0, 1500.0, source="stripe_api-pending")
    rows = webdb.rows("donations")
    reconcile_bank_deposits(rows)
    by = {r["donation_id"]: r.get("bank_deposit_id") for r in rows}
    assert by["DON-STRIPE-ch_v"] == "DEP-1104"
    assert not by["DON-STRIPE-py_d"]


def test_ledger_linker_moves_bank_transfer_payments_too(db, monkeypatch):
    _dep("DEP-A", "2024-10-22", 5705.40)
    _dep("DEP-B", "2024-11-04", 465.14)
    _gift("DON-STRIPE-ch_big", "2024-10-18", 5000.0, 4754.70, bank_deposit_id="DEP-B")   # date guess
    _gift("DON-STRIPE-py_ach", "2024-10-18", 1000.0, 950.70, bank_deposit_id="DEP-B")
    payouts = [{"id": "po_A", "amount": 570540, "arrival_date": 1729555200, "automatic": True},
               {"id": "po_B", "amount": 46514, "arrival_date": 1730678400, "automatic": True}]
    bts = {"po_A": [{"type": "charge", "source": "ch_big", "net": 475470},
                    {"type": "payment", "source": "py_ach", "net": 95070}],
           "po_B": []}
    monkeypatch.setattr(sai, "fetch_payout_bts", lambda po: bts[po])
    sai.link_payouts(payouts)
    assert webdb.one("donations", "donation_id", "DON-STRIPE-ch_big")["bank_deposit_id"] == "DEP-A"
    assert webdb.one("donations", "donation_id", "DON-STRIPE-py_ach")["bank_deposit_id"] == "DEP-A"


def test_only_a_fee_sized_gap_is_booked_as_a_fee(db):
    _dep("DEP-FEE", "2026-11-04", 940.36)
    _gift("DON-STRIPE-ch_v", "2026-11-02", 1000.0, 950.70, bank_deposit_id="DEP-FEE")
    _dep("DEP-WRONG", "2024-11-04", 465.14)
    _gift("DON-STRIPE-ch_w", "2024-10-18", 6000.0, 5705.40, bank_deposit_id="DEP-WRONG")
    webdb.auto_fee_adjustments()
    adj = {r["parent_donation_id"]: r["amount"] for r in webdb.rows("donations")
           if r["donation_id"].startswith("DON-ADJUST-")}
    assert round(adj["DEP-FEE"], 2) == -10.34                  # a fee: booked
    assert "DEP-WRONG" not in adj                              # a mislink: left open


def test_reconcile_ends_with_the_ledger_relink_then_the_fee_adjustments(db, monkeypatch):
    calls = []
    monkeypatch.setattr(sai, "relink_stripe_payouts", lambda: calls.append("relink") or {})
    monkeypatch.setattr(webdb, "auto_fee_adjustments", lambda: calls.append("fees") or 0)
    monkeypatch.setattr(webdb, "ensure_individual_accounts", lambda: 0)
    out = reconcile_only.run()
    assert calls == ["relink", "fees"]
    assert "stripe_relink" in out and "fee_adjustments" in out


def test_gifts_in_a_payout_still_on_its_way_to_the_bank_are_unlinked(db, monkeypatch):
    """One donor's transfer settled at Stripe and was date-guessed onto another donor's 4 Nov deposit; its
    real payout ($1,500) was still pending at Chase, so the ledger had nowhere to put it."""
    import time
    _dep("DEP-1104", "2026-11-04", 940.36)
    _gift("DON-STRIPE-ch_v", "2026-11-02", 1000.0, 950.70, bank_deposit_id="DEP-1104")
    _gift("DON-STRIPE-py_d", "2026-11-02", 1530.0, 1500.0, bank_deposit_id="DEP-1104")   # date guess
    _gift("DON-STRIPE-ch_old", "2024-02-01", 50.0, 48.0, bank_deposit_id="DEP-1104")     # old payout
    now = int(time.time())
    payouts = [{"id": "po_v", "amount": 94036, "arrival_date": now - 2 * 86400, "automatic": True},
               {"id": "po_d", "amount": 150000, "arrival_date": now, "automatic": True},     # not in Chase yet
               {"id": "po_old", "amount": 4800, "arrival_date": now - 400 * 86400, "automatic": True}]
    bts = {"po_v": [{"type": "charge", "source": "ch_v", "net": 95070}],
           "po_d": [{"type": "payment", "source": "py_d", "net": 150000}],
           "po_old": [{"type": "charge", "source": "ch_old", "net": 4800}]}
    monkeypatch.setattr(sai, "fetch_payout_bts", lambda po: bts[po])
    out = sai.link_payouts(payouts)
    dep = {r["donation_id"]: r.get("bank_deposit_id") for r in webdb.rows("donations")}
    assert dep["DON-STRIPE-ch_v"] == "DEP-1104"
    assert not dep["DON-STRIPE-py_d"] and out["awaiting_deposit"] == 1
    assert dep["DON-STRIPE-ch_old"] == "DEP-1104"                     # an old unmatched payout: untouched
