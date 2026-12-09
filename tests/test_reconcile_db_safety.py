"""reconcile_only (the `reconcile` money-chain task) DB-safety. It relinks platform
rows to Chase deposits and creates an Individual account per gift — but it must NEVER
drop a row, never duplicate on a 2nd pass, and never clobber a donor mapping a human
set (account_id / tag_type)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import reconcile_only  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def test_reconcile_preserves_manual_tag(db):
    webdb.insert("donations", {"donation_id": "D1", "platform": "Chase", "entity": "AF USA",
        "date": "2026-05-01", "amount": 5000.0, "account_id": "ACC-X",
        "tag_type": "Institution", "tag_source": "manual_ui"})
    reconcile_only.run()
    row = webdb.one("donations", "donation_id", "D1")
    assert row["account_id"] == "ACC-X"          # manual donor mapping intact
    assert row["tag_type"] == "Institution"


def test_reconcile_never_drops_rows_and_is_idempotent(db):
    for i in range(3):
        webdb.insert("donations", {"donation_id": f"D{i}", "platform": "Razorpay",
            "entity": "AF India", "date": "2026-05-01", "amount": 100.0 + i})
    n_before = len(webdb.rows("donations"))
    reconcile_only.run()
    reconcile_only.run()                          # second pass
    assert len(webdb.rows("donations")) == n_before   # no rows dropped, none duplicated


def test_ensure_individual_accounts_idempotent(db):
    webdb.insert("donations", {"donation_id": "DI", "platform": "Chase", "entity": "AF USA",
        "date": "2026-05-01", "amount": 500.0, "donor_name": "Jane Donor",
        "donor_email": "jane@example.org", "tag_type": "Individual"})
    reconcile_only.run()
    n1 = len(webdb.rows("accounts"))
    reconcile_only.run()
    n2 = len(webdb.rows("accounts"))
    assert n2 == n1                               # a 2nd run creates no duplicate account
