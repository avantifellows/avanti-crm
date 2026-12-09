"""Virtual Office check enrichment: matching + apply logic. OCR (Gemini) and the Drive
pull are stubbed — the pipeline is exercised with fixed check data.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import virtual_office as vo  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def test_donor_name_from_cheque():
    assert vo._donor_name({"recommender": "The Example Family", "payer": "Vanguard Charitable"}) == "Example Family"
    assert vo._donor_name({"recommender": "", "payer": "Meera and Ravi Example"}) == "Meera and Ravi Example"


def test_method_line():
    assert vo._method_line({"check_no": "0003334", "payer": "Acme Gives"}) == "Check #3334 — Acme Gives"
    assert vo._method_line({"check_no": "1427", "payer": ""}) == "Check #1427"
    assert vo._method_line({"check_no": "", "payer": ""}) == "Check"


def _stub_pipeline(monkeypatch, checks):
    monkeypatch.setattr(vo, "_drive", lambda: object())
    monkeypatch.setattr(vo, "_pull_index", lambda svc: [{"file_id": c["file_id"], "vo_date": c["check_date"]} for c in checks])
    monkeypatch.setattr(vo, "_ocr_check", lambda svc, fid: next(c for c in checks if c["file_id"] == fid))


def test_run_matches_and_applies(db, monkeypatch):
    webdb.insert("donations", {"donation_id": "G1", "entity": "AF USA", "amount": 5000.0,
                               "date": "2026-07-09", "donor_name": "Dev Example",
                               "tag_type": "Individual", "bank_ref": "REMOTE ONLINE DEPOSIT # 1"})
    check = {"file_id": "F1", "payer": "Vanguard Charitable", "recommender": "The Example Family",
             "amount": 5000.0, "check_no": "1918947", "check_date": "2026-06-29",
             "scan_link": "https://drive.google.com/file/d/F1/view", "memo": ""}
    _stub_pipeline(monkeypatch, [check])
    res = vo.run(apply=True)
    assert res["stats"]["matched"] == 1 and res["stats"]["applied"] == 1
    g = webdb.one("donations", "donation_id", "G1")
    assert g["receipt_method"] == "Check #1918947 — Vanguard Charitable"
    assert g["check_scan_link"] == "https://drive.google.com/file/d/F1/view"
    assert g["receipt_donor"] == "Example Family"          # name on the cheque (recommender, "The" stripped)
    # idempotent + does NOT clobber a manual override
    webdb.update_fields("donations", "donation_id", "G1", {"receipt_method": "Wire — hand-typed"})
    vo.run(apply=True)
    assert webdb.one("donations", "donation_id", "G1")["receipt_method"] == "Wire — hand-typed"


def test_run_out_of_window_unmatched(db, monkeypatch):
    webdb.insert("donations", {"donation_id": "G2", "entity": "AF USA", "amount": 5000.0,
                               "date": "2026-01-01", "donor_name": "X", "tag_type": "Individual"})
    check = {"file_id": "F2", "payer": "Vanguard Charitable", "recommender": "", "amount": 5000.0,
             "check_no": "999", "check_date": "2026-07-01", "scan_link": "http://x/F2", "memo": ""}
    _stub_pipeline(monkeypatch, [check])
    res = vo.run(apply=True)   # 181 days apart → no match
    assert res["stats"]["unmatched"] == 1 and res["stats"]["matched"] == 0
    assert not (webdb.one("donations", "donation_id", "G2").get("check_scan_link") or "")


def test_rpc_admin_gated_and_registered(db, monkeypatch):
    import server
    assert "enrichChecks" in server.RPC and "enrichChecks" not in server._READ_OK
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    with pytest.raises(PermissionError):
        server.enrichChecks("viewer@x")
