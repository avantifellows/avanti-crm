"""Public donor portal: tokenised, login-exempt, read-only AF USA giving page + a
token-scoped receipt stream. Tokens are editor-minted + revocable; the page shows only
RECEIVED AF USA gifts (excludes undeposited-check pending rows + noise)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import donor_portal  # noqa: E402
import server  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    return p


def _seed(aid="ACC-D"):
    webdb.insert("accounts", {"account_id": aid, "account_name": "Meera Patel", "type": "Individual"})
    webdb.insert("donations", {"donation_id": "D1", "account_id": aid, "entity": "AF USA",
        "platform": "Chase", "source": "stripe_fc", "tag_type": "Institution", "amount": 5000.0,
        "date": "2026-05-01", "receipt_link": "https://drive.google.com/file/d/abc123def456ghi789jklm/view"})
    webdb.insert("donations", {"donation_id": "D2", "account_id": aid, "entity": "AF USA",
        "platform": "Check", "source": "vo-pending:x", "amount": 999.0, "date": "2026-05-02"})  # pending → excluded
    webdb.insert("donations", {"donation_id": "D3", "account_id": aid, "entity": "AF USA",
        "platform": "Chase", "tag_type": "Reconciliation", "amount": 123.0, "date": "2026-05-03"})  # noise → excluded


def test_mint_token_editor_only_and_revocable(db, monkeypatch):
    _seed()
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        server.mintDonorToken("viewer", "ACC-D")
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    r = server.mintDonorToken("ed", "ACC-D")
    assert r["token"] and r["path"] == "/donor/" + r["token"]
    assert server.mintDonorToken("ed", "ACC-D")["token"] == r["token"]          # idempotent
    assert server.mintDonorToken("ed", "ACC-D", regenerate=True)["token"] != r["token"]  # revokes old


def test_portal_data_received_only(db):
    _seed()
    d = donor_portal.section("ACC-D", "AF USA")
    assert len(d["gifts"]) == 1 and d["gifts"][0]["receipt_did"] == "D1"   # pending + noise excluded
    assert "5,000" in d["total_str"]


def test_portal_page_public_and_404(db):
    _seed()
    tok = server.mintDonorToken("ed", "ACC-D")["token"]
    c = TestClient(server.app)
    r = c.get(f"/donor/{tok}")
    assert r.status_code == 200 and "Meera Patel" in r.text and "Download" in r.text
    assert c.get("/donor/nosuchtokennosuchtoken").status_code == 404


def test_receipt_stream_token_scoped(db, monkeypatch):
    _seed()
    tok = server.mintDonorToken("ed", "ACC-D")["token"]

    class _FakeDrive:
        def files(self): return self
        def get_media(self, fileId, supportsAllDrives=True): return self
        def execute(self): return b"%PDF-1.4 fake receipt"
    monkeypatch.setattr(server, "_drive_svc", lambda: _FakeDrive())
    c = TestClient(server.app)
    r = c.get(f"/donor/{tok}/receipt/D1")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert c.get(f"/donor/{tok}/receipt/D2").status_code == 404        # pending gift, no receipt
    assert c.get("/donor/wrongtokenwrongtoken/receipt/D1").status_code == 404  # wrong token
