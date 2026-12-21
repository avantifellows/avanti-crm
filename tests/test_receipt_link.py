"""receipt_link.py: candidates from the receipt archives (fake Drive), attach, upload, and the
refusals. Fake data only; AVANTI_FAKE_DRIVE stands in for Drive."""
import base64
import json

import pytest

import drive_config
import fake_drive
import receipt_link as rl

from tests.conftest import USER  # noqa: E402

FOLDER = "application/vnd.google-apps.folder"
PDF = base64.b64encode(b"%PDF-1.4 fake receipt").decode()


def _fid(tag):  # a Drive-shaped id (20+ chars), so gift_receipts.file_id reads it
    return (tag + "x" * 25)[:28]


def _drive(tmp_path, monkeypatch, tree):
    p = tmp_path / "drive.json"
    p.write_text(json.dumps(tree))
    monkeypatch.setenv("AVANTI_FAKE_DRIVE", "1")
    monkeypatch.setenv("AVANTI_FAKE_DRIVE_FIXTURE", str(p))
    import server
    svc = fake_drive.FakeDriveService()
    monkeypatch.setattr(server, "_drive_svc", lambda: svc)


def _usa_tree():
    root = drive_config.RECEIPTS["AF USA"]["root"]
    return {
        _fid("Y2026"): {"name": "2026", "mimeType": FOLDER, "parents": [root]},
        _fid("Y2019"): {"name": "2019", "mimeType": FOLDER, "parents": [root]},
        _fid("AMT"): {"name": "2026-05-02_Someone-Else_$5000.pdf", "mimeType": "application/pdf", "parents": [_fid("Y2026")]},
        _fid("ACCT"): {"name": "2026-06-11_Example-Foundation_$10.pdf", "mimeType": "application/pdf", "parents": [_fid("Y2026")]},
        _fid("TAKEN"): {"name": "2026-05-02_Example-Foundation_$5000.pdf", "mimeType": "application/pdf", "parents": [_fid("Y2026")]},
        _fid("OLD"): {"name": "2019-01-01_Example-Foundation_$5000.pdf", "mimeType": "application/pdf", "parents": [_fid("Y2019")]},
    }


def _gifts(webdb):
    for did, amt, link in (("DON-RL-1", 5000, ""),
                           ("DON-RL-2", 5000, f"https://drive.google.com/file/d/{_fid('TAKEN')}/view")):
        webdb.insert("donations", {"donation_id": did, "account_id": "ACC-EXAMPLE", "account_name": "Example Foundation",
                                   "entity": "AF USA", "currency": "USD", "amount": amt, "date": "2026-05-02",
                                   "tag_type": "Institution", "receipt_link": link})


def test_sources_are_named_in_one_place():
    assert set(rl.RECEIPT_SOURCES) == set(drive_config.RECEIPTS), "one archive per entity with receipts"
    assert rl.year_folders({"entity": "AF India", "date": "2026-05-02"}) == ["FY 2026-27", "FY 2027-28"]
    assert rl.year_folders({"entity": "AF India", "date": "2027-02-02"}) == ["FY 2026-27", "FY 2027-28"]
    assert rl.year_folders({"entity": "AF USA", "date": "2026-05-02"}) == ["2026", "2027"]


def test_candidates_skip_linked_and_other_years_and_rank_matches(crm_full, tmp_path, monkeypatch):
    import webdb
    _drive(tmp_path, monkeypatch, _usa_tree())
    _gifts(webdb)
    out = rl.receiptCandidates(USER, "DON-RL-1")
    ids = [c["file_id"] for c in out["candidates"]]
    assert _fid("TAKEN") not in ids, "linked to another gift"
    assert _fid("OLD") not in ids, "not in this gift's year"
    assert ids == [_fid("AMT"), _fid("ACCT")], "amount and date first, then the account name"
    assert out["candidates"][0]["matches"] == ["amount", "date"]
    assert out["candidates"][1]["matches"] == ["account"] and out["candidates"][1]["strong"]


def test_india_80g_unmatched_subfolder_and_receipt_number(crm_full, tmp_path, monkeypatch):
    import webdb
    root = drive_config.RECEIPTS["AF India"]["root"]
    _drive(tmp_path, monkeypatch, {
        _fid("FY27"): {"name": "FY 2026-27", "mimeType": FOLDER, "parents": [root]},
        _fid("UNM"): {"name": "Unmatched", "mimeType": FOLDER, "parents": [_fid("FY27")]},
        _fid("R27"): {"name": "AF027 2026-27.pdf", "mimeType": "application/pdf", "parents": [_fid("UNM")]},
    })
    # The 80G row for AF027 points at another copy, so the file in Unmatched is free; its known
    # amount and account come from that row.
    webdb.insert("donations", {"donation_id": "DON-80G-27", "account_id": "ACC-EXAMPLE", "entity": "AF India",
                               "currency": "INR", "amount": 250000, "date": "2026-06-01", "receipt_no": "AF027/26-27",
                               "receipt_link": f"https://drive.google.com/file/d/{_fid('COPY')}/view"})
    webdb.insert("donations", {"donation_id": "DON-RL-IN", "account_id": "ACC-EXAMPLE", "entity": "AF India",
                               "account_name": "Example Foundation", "currency": "INR", "amount": 250000,
                               "date": "2026-06-01", "tag_type": "Institution"})
    c = rl.receiptCandidates(USER, "DON-RL-IN")["candidates"]
    assert [x["file_id"] for x in c] == [_fid("R27")]
    assert c[0]["folder"] == "FY 2026-27 › Unmatched" and c[0]["matches"] == ["amount", "account"]


def test_attach_sets_the_link_and_logs(crm_full, tmp_path, monkeypatch):
    import webdb
    _drive(tmp_path, monkeypatch, _usa_tree())
    _gifts(webdb)
    with pytest.raises(ValueError, match="not one of this gift"):
        rl.attachReceipt(USER, "DON-RL-1", _fid("TAKEN"))
    rl.attachReceipt(USER, "DON-RL-1", _fid("AMT"))
    d = webdb.one("donations", "donation_id", "DON-RL-1")
    assert _fid("AMT") in d["receipt_link"]
    log = webdb.rows("changelog", "row_id=? AND field='receipt_link'", ("DON-RL-1",))
    assert log and log[-1]["old"] == "" and _fid("AMT") in log[-1]["new"]
    with pytest.raises(ValueError, match="already has a receipt"):
        rl.attachReceipt(USER, "DON-RL-1", _fid("ACCT"))
    assert _fid("AMT") not in [c["file_id"] for c in rl.receiptCandidates(USER, "DON-RL-2")["candidates"]]


def test_upload_files_in_the_year_folder_and_links(crm_full, tmp_path, monkeypatch):
    import server
    import webdb
    _drive(tmp_path, monkeypatch, _usa_tree())
    _gifts(webdb)
    made = []

    class Files:
        def list(self, **kw):
            return type("E", (), {"execute": lambda s: {"files": []}})()

        def create(self, **kw):
            made.append(kw)
            fid = _fid("NEW%d" % len(made))
            return type("E", (), {"execute": lambda s: {"id": fid, "webViewLink": f"https://drive.google.com/file/d/{fid}/view"}})()

    monkeypatch.setattr(server, "_drive_rw_svc", lambda: type("S", (), {"files": lambda s: Files()})())
    with pytest.raises(ValueError, match="PDF, JPEG or PNG"):
        rl.uploadReceipt(USER, "DON-RL-1", base64.b64encode(b"hello").decode())
    out = rl.uploadReceipt(USER, "DON-RL-1", "data:application/pdf;base64," + PDF, "scan.pdf")
    folder, upload = made[0], made[1]
    assert folder["body"]["name"] == "2026" and folder["body"]["parents"] == [drive_config.RECEIPTS["AF USA"]["root"]]
    assert upload["body"]["name"] == "2026-05-02_Example-Foundation_USD5000.pdf"
    assert upload["body"]["parents"] == [_fid("NEW1")]
    assert out["receipt_link"].endswith(_fid("NEW2") + "/view")
    assert webdb.one("donations", "donation_id", "DON-RL-1")["receipt_link"] == out["receipt_link"]


def test_upload_refused_on_staging_and_for_viewers(crm_full, tmp_path, monkeypatch):
    import server
    import webdb
    _drive(tmp_path, monkeypatch, _usa_tree())
    _gifts(webdb)
    monkeypatch.setenv("AVANTI_ENV", "staging")
    with pytest.raises(ValueError, match="staging"):
        rl.uploadReceipt(USER, "DON-RL-1", PDF)
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        rl.receiptCandidates("viewer@example.org", "DON-RL-1")
    with pytest.raises(PermissionError):
        rl.attachReceipt("viewer@example.org", "DON-RL-1", _fid("AMT"))


def test_upload_under_fake_drive_writes_nothing_real(crm_full, tmp_path, monkeypatch):
    """With AVANTI_FAKE_DRIVE=1 and the stock fake, an upload goes through end to end."""
    import server
    import webdb
    _drive(tmp_path, monkeypatch, _usa_tree())
    _gifts(webdb)
    monkeypatch.setattr(server, "_DRIVE_RW_SVC", None)
    out = rl.uploadReceipt(USER, "DON-RL-1", PDF)
    assert out["ok"] and "fake-created" in out["receipt_link"]
