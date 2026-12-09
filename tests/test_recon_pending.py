"""Bank Recon's Bank deposits view lists money on its way, not only Chase credits: a cheque
scanned before deposit and a Stripe bank transfer still clearing both show as "pending"."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def test_bank_deposits_view_lists_pending_cheques_and_transfers(db):
    webdb.insert("donations", {"donation_id": "VOP-1-50000", "platform": "Check", "entity": "AF USA",
        "date": "2026-10-13", "amount": 50000.0, "tag_type": "Individual", "account_id": "ACC-B",
        "source": "vo-pending:f1"})
    webdb.insert("donations", {"donation_id": "DON-STRIPE-py_1", "platform": "Stripe", "entity": "AF USA",
        "date": "2026-11-02", "amount": 1530.0, "tag_type": "Individual", "source": "stripe_api-pending"})
    webdb.insert("donations", {"donation_id": "DON-STRIPE-ch_1", "platform": "Stripe", "entity": "AF USA",
        "date": "2026-11-01", "amount": 100.0, "tag_type": "Individual", "source": "stripe_api"})
    rows = server.getReconciliation("u")["rows"]
    pending = {r["deposit"]["donation_id"] for r in rows if r["status"] == "pending"}
    assert pending == {"VOP-1-50000", "DON-STRIPE-py_1"}          # a settled charge is not pending
    assert all(r["children"] == [] for r in rows if r["status"] == "pending")
