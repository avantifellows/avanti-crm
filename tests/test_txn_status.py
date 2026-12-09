"""setTxnStatus RPC — the one inline control for classifying a bank credit.
Non-donor statuses (blank/Reimbursement/Reconciliation/Revenue/Not a donation) save
in place and clear any donor; donation types must go through the Tag modal."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _credit(did="DON-CHASECSV-X", **kw):
    r = {"donation_id": did, "platform": "Chase", "entity": "AF USA",
         "tag_type": "", "date": "2026-05-01", "amount": 42.0,
         "bank_ref": "ZELLE FROM X", "source": "chase_csv:x"}
    r.update(kw)
    return r


def test_set_non_donation_status_inline(db, monkeypatch):
    import server
    webdb.insert("donations", _credit())
    monkeypatch.setattr(server, "_is_editor", lambda u: True)

    out = server.setTxnStatus("u@x", "DON-CHASECSV-X", "Not a donation")
    assert out["ok"] and out["status"] == "Not a donation"
    row = webdb.one("donations", "donation_id", "DON-CHASECSV-X")
    assert row["tag_type"] == "Not a donation" and row["tag_source"] == "manual_ui"

    from constants import NON_DONATION_TAGS
    assert "Not a donation" in NON_DONATION_TAGS

    # change to untagged (blank) clears it
    server.setTxnStatus("u@x", "DON-CHASECSV-X", "")
    assert webdb.one("donations", "donation_id", "DON-CHASECSV-X")["tag_type"] == ""


def test_setting_a_non_donation_clears_the_donor(db, monkeypatch):
    import server
    webdb.insert("donations", _credit(did="DON-WASGIFT", tag_type="Individual",
                                      account_id="ACC-IND-A", donor_name="Real Donor"))
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    server.setTxnStatus("u@x", "DON-WASGIFT", "Reimbursement")
    row = webdb.one("donations", "donation_id", "DON-WASGIFT")
    assert row["tag_type"] == "Reimbursement" and (row["account_id"] or "") == ""


def test_donation_types_rejected_inline(db, monkeypatch):
    # A donation type needs a donor account → not settable inline; use the Tag modal.
    import server
    webdb.insert("donations", _credit(did="DON-Y"))
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    for t in ("Individual", "Workplace-Match", "Institution", "Bogus"):
        with pytest.raises(ValueError):
            server.setTxnStatus("u@x", "DON-Y", t)


def test_editor_gated_and_registered(db, monkeypatch):
    import server
    assert "setTxnStatus" in server.RPC and "setTxnStatus" not in server._READ_OK
    assert "ignoreTransaction" not in server.RPC   # old parallel concept removed
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        server.setTxnStatus("viewer@x", "DON-CHASECSV-X", "Not a donation")


def test_not_a_gift_keeps_the_reason(db, monkeypatch):
    # Receipts queue → Not a gift sends a reason; it lands in tag_reason (shown in the edit history).
    import server
    webdb.insert("donations", _credit(did="DON-ACME", tag_type="Institution", account_id="ACC-AP"))
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    server.setTxnStatus("u@x", "DON-ACME", "Reimbursement", "  event cost reimbursement ")
    row = webdb.one("donations", "donation_id", "DON-ACME")
    assert row["tag_reason"] == "event cost reimbursement" and (row["account_id"] or "") == ""
    # It leaves the receipts queue.
    import receipt_queue
    assert all(x["donation_id"] != "DON-ACME" for v in receipt_queue._queue("2026-01-01")["items"].values() for x in v)
