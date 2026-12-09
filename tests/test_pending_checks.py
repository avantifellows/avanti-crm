"""Undeposited checks surface as taggable PENDING transactions (synthetic donation
rows), and reconcile away without double-counting once the deposit lands. The Drive +
Gemini OCR layer is faked, so only the pending/dedup DB logic is exercised.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import virtual_office as vo  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _check(no, amt, date, file_id="f0", payer="Vanguard Charitable"):
    return {"check_no": no, "amount": amt, "check_date": date, "payer": payer,
            "recommender": "", "memo": "", "scan_link": "http://scan/" + no, "file_id": file_id}


def _fake_vo(monkeypatch, checks):
    idx = {c["file_id"]: c for c in checks}
    monkeypatch.setattr(vo, "_drive", lambda: None)
    monkeypatch.setattr(vo, "_pull_index", lambda svc: [{"file_id": c["file_id"]} for c in checks])
    monkeypatch.setattr(vo, "_ocr_check", lambda svc, fid: idx[fid])


def _pid(no, amt):
    return vo._pending_id({"check_no": no, "amount": amt})


def test_unmatched_check_creates_taggable_pending_row(db, monkeypatch):
    _fake_vo(monkeypatch, [_check("1001", 500.0, "2026-05-01")])
    st = vo.run(apply=True)["stats"]
    assert st["unmatched"] == 1 and st["pending"] == 1
    row = webdb.one("donations", "donation_id", _pid("1001", 500.0))
    assert row["platform"] == "Check" and row["source"].startswith("vo-pending")
    assert row["entity"] == "AF USA" and row["amount"] == 500.0
    assert not (row["bank_deposit_id"] or "")     # undeposited


def test_pending_excluded_from_giving_totals(db, monkeypatch):
    _fake_vo(monkeypatch, [_check("1001", 500.0, "2026-05-01")])
    vo.run(apply=True)
    webdb.update_fields("donations", "donation_id", _pid("1001", 500.0), {"account_id": "ACC-D"})
    # a tagged-but-undeposited check must NOT inflate the account's giving total
    assert server._donations_by_account().get("ACC-D", 0) == 0


def test_pending_shows_in_bank_recon_as_pending(db, monkeypatch):
    _fake_vo(monkeypatch, [_check("1001", 500.0, "2026-05-01")])
    vo.run(apply=True)
    recon = server.getBankRecon("u", entity="AF USA")
    tab = next((p for p in recon["platforms"] if p["platform"] == "Checks (pending)"), None)
    assert tab and tab["pending"] == 1
    assert tab["transactions"][0]["status"] == "pending"


def test_deposit_arrival_clears_pending_no_double_count(db, monkeypatch):
    # 1) check scanned + undeposited → pending row, a human tags it to a donor
    _fake_vo(monkeypatch, [_check("1001", 500.0, "2026-05-01")])
    vo.run(apply=True)
    pid = _pid("1001", 500.0)
    webdb.update_fields("donations", "donation_id", pid,
                        {"account_id": "ACC-D", "account_name": "Donor D"})
    # 2) the bank deposit lands → a real Chase gift, same amount, a day later
    webdb.insert("donations", {"donation_id": "DON-CHASE-dep", "platform": "Chase",
        "entity": "AF USA", "date": "2026-05-02", "amount": 500.0,
        "tag_type": "Institution", "source": "stripe_fc"})
    # 3) re-run: check now matches the deposited gift → pending removed, tag carried over
    st = vo.run(apply=True)["stats"]
    assert st["matched"] == 1 and st["pending_cleared"] == 1
    assert webdb.one("donations", "donation_id", pid) is None          # pending gone
    gift = webdb.one("donations", "donation_id", "DON-CHASE-dep")
    assert gift["account_id"] == "ACC-D"                               # tag carried onto the gift
    assert server._donations_by_account().get("ACC-D", 0) == 500.0    # counted ONCE


def test_repull_preserves_manual_tag_on_pending(db, monkeypatch):
    _fake_vo(monkeypatch, [_check("1001", 500.0, "2026-05-01")])
    vo.run(apply=True)
    pid = _pid("1001", 500.0)
    webdb.update_fields("donations", "donation_id", pid,
                        {"account_id": "ACC-D", "tag_source": "manual_ui"})
    vo.run(apply=True)                                                 # re-pull, still undeposited
    row = webdb.one("donations", "donation_id", pid)
    assert row["account_id"] == "ACC-D" and row["tag_source"] == "manual_ui"
    assert len([d for d in webdb.rows("donations") if (d.get("source") or "").startswith("vo-pending")]) == 1


def test_receipt_refused_for_pending_check(db, monkeypatch):
    _fake_vo(monkeypatch, [_check("1001", 500.0, "2026-05-01")])
    vo.run(apply=True)
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    with pytest.raises(ValueError):
        server.generateReceipt("u", _pid("1001", 500.0))


def test_reconcile_never_files_a_pending_check_under_its_own_deposit(db, monkeypatch):
    """The Oct 2026 $50K cheque: scanned (pending row, tagged), then deposited as a plain
    'ONLINE DEPOSIT' that the team tagged too. Reconcile's amount-match paired the pending row
    under the deposit, flipped the deposit to Bank-Deposit and wiped its tag; the cheque matcher
    skips Bank-Deposit rows, so the cheque stayed pending forever and the gift counted nowhere."""
    import reconcile_only
    _fake_vo(monkeypatch, [_check("7843362", 50000.0, "2026-10-13")])
    vo.run(apply=True)
    pid = _pid("7843362", 50000.0)
    webdb.update_fields("donations", "donation_id", pid, {"account_id": "ACC-B"})
    webdb.insert("donations", {"donation_id": "DON-FC-dep", "platform": "Chase",
        "entity": "AF USA", "date": "2026-10-23", "amount": 50000.0, "bank_ref": "ONLINE DEPOSIT",
        "tag_type": "Individual", "account_id": "ACC-B", "source": "stripe_fc"})
    reconcile_only.run()
    dep = webdb.one("donations", "donation_id", "DON-FC-dep")
    assert dep["tag_type"] == "Individual" and dep["account_id"] == "ACC-B"   # tag kept
    assert not (webdb.one("donations", "donation_id", pid)["bank_deposit_id"] or "")
    # …so the cheque matcher finds the deposit, clears the pending row, and it counts once
    st = vo.run(apply=True)["stats"]
    assert st["matched"] == 1 and st["pending_cleared"] == 1
    assert webdb.one("donations", "donation_id", pid) is None
    assert server._donations_by_account().get("ACC-B", 0) == 50000.0


def test_matcher_repairs_a_deposit_an_old_reconcile_flipped(db, monkeypatch):
    """The state prod was left in: the deposit already flipped to Bank-Deposit with its tag
    cleared, the cheque still pending (tagged). The next checks run restores it."""
    _fake_vo(monkeypatch, [_check("7843362", 50000.0, "2026-10-13")])
    vo.run(apply=True)
    pid = _pid("7843362", 50000.0)
    webdb.update_fields("donations", "donation_id", pid,
                        {"account_id": "ACC-B", "account_name": "Bryan", "tag_type": "Individual"})
    webdb.insert("donations", {"donation_id": "DON-FC-dep", "platform": "Chase",
        "entity": "AF USA", "date": "2026-10-23", "amount": 50000.0, "bank_ref": "ONLINE DEPOSIT",
        "tag_type": "Bank-Deposit", "account_id": "", "source": "stripe_fc"})
    st = vo.run(apply=True)["stats"]
    assert st["matched"] == 1 and st["pending_cleared"] == 1
    dep = webdb.one("donations", "donation_id", "DON-FC-dep")
    assert dep["tag_type"] == "Individual" and dep["account_id"] == "ACC-B"
    assert server._donations_by_account().get("ACC-B", 0) == 50000.0


def test_matcher_leaves_real_platform_lumps_alone(db, monkeypatch):
    """A genuine aggregator deposit (platform name in the reference) is never claimed."""
    _fake_vo(monkeypatch, [_check("900", 300.0, "2026-10-26")])
    webdb.insert("donations", {"donation_id": "DON-FC-fid", "platform": "Chase",
        "entity": "AF USA", "date": "2026-10-28", "amount": 300.0,
        "bank_ref": "ORIG CO NAME:FIDELITY INVESTM", "tag_type": "Bank-Deposit", "source": "stripe_fc"})
    st = vo.run(apply=True)["stats"]
    assert st["matched"] == 0 and st["pending"] == 1
    assert webdb.one("donations", "donation_id", "DON-FC-fid")["tag_type"] == "Bank-Deposit"
