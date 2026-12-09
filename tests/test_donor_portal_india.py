"""The donor Giving page for AF India donors, and the staff Receipt link on the account page.

An AF India donor's /donor/<token> page lists their AF India gifts with an INR total, AF India
branding (12A / 80G, not the US 501(c)(3) / EIN), and a download for each gift's 80G receipt.
A donor of both organisations sees two sections with two totals, never one sum across
currencies. Receipts stream through the app, token-scoped for donors (/donor/<t>/receipt/<id>)
and login-scoped for staff (/gift-receipt/<id>). All names here are made up."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import donor_portal  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

LINK = "https://drive.google.com/file/d/{}/view"
FID_80G, FID_RZP, FID_USA = "80gfileid0000000000000001", "rzpfileid0000000000000002", "usafileid0000000000000003"


class _FakeDrive:
    def __init__(self, fail=False):
        self.fail, self.asked = fail, []

    def files(self):
        return self

    def get_media(self, fileId, supportsAllDrives=True):
        self.asked.append(fileId)
        return self

    def execute(self):
        if self.fail:
            raise RuntimeError("drive down")
        return b"%PDF-1.4 fake receipt"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    monkeypatch.setattr(server, "_user", lambda req: "staff@example.org")
    drive = _FakeDrive()
    monkeypatch.setattr(server, "_drive_svc", lambda: drive)
    return drive


def _india(aid="ACC-IN", name="Noor Example"):
    webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": "Individual"})
    webdb.insert("donations", {"donation_id": "DON-80G-AF027-26-27", "account_id": aid,
        "entity": "AF India", "currency": "INR", "platform": "80G Receipts",
        "source": "india_80g_receipts", "tag_type": "Individual", "amount": 100000.0,
        "date": "2026-08-14", "payment_method": "NEFT", "receipt_no": "AF027/26-27",
        "receipt_type": "80G", "receipt_link": LINK.format(FID_80G),
        "notes": "80G receipt AF027/26-27 PAN ABCDE1234F, 12 Example Road, Pune"})
    webdb.insert("donations", {"donation_id": "DON-RAZORPAY-pay_1", "account_id": aid,
        "entity": "AF India", "currency": "INR", "platform": "Razorpay", "source": "razorpay_api",
        "tag_type": "Individual", "amount": 50000.0, "date": "2026-09-02",
        "payment_method": "Razorpay (upi)", "receipt_no": "AF-RP014/26-27",
        "receipt_link": LINK.format(FID_RZP)})
    webdb.insert("donations", {"donation_id": "DON-RAZORPAY-pay_2", "account_id": aid,
        "entity": "AF India", "currency": "INR", "platform": "Razorpay", "source": "razorpay_api",
        "tag_type": "Individual", "amount": 2500.0, "date": "2026-10-20",
        "payment_method": "Razorpay (card)"})                       # receipt not issued yet


def _usa(aid):
    webdb.insert("donations", {"donation_id": "D-USA-1", "account_id": aid, "entity": "AF USA",
        "currency": "USD", "platform": "Chase", "source": "stripe_fc", "tag_type": "Individual",
        "amount": 5000.0, "date": "2026-05-01", "receipt_link": LINK.format(FID_USA)})


def _page(aid):
    tok = server.mintDonorToken("ed", aid)["token"]
    return tok, TestClient(server.app).get(f"/donor/{tok}")


def test_india_donor_page_has_india_gifts_total_branding_and_80g_downloads(db):
    _india()
    tok, r = _page("ACC-IN")
    assert r.status_code == 200 and "Noor Example" in r.text
    assert "Avanti Fellows (India)" in r.text and "12A and 80G" in r.text
    assert "501(c)(3)" not in r.text and "EIN" not in r.text and "Avanti Fellows USA" not in r.text
    assert "₹1,52,500" in r.text                                    # Indian grouping, INR only
    assert "80G receipt AF027/26-27" in r.text and "NEFT" in r.text
    assert f"/donor/{tok}/receipt/DON-80G-AF027-26-27" in r.text
    assert f"/donor/{tok}/receipt/DON-RAZORPAY-pay_1" in r.text
    assert f"/donor/{tok}/receipt/DON-RAZORPAY-pay_2" not in r.text  # no receipt yet → no link
    assert "contact@avantifellows.org" in r.text
    assert 'class="mark"' in r.text                                # sunburst, not the "USA" wordmark


def test_page_never_shows_the_pan_or_address(db):
    _india()
    _, r = _page("ACC-IN")
    assert "ABCDE1234F" not in r.text and "Example Road" not in r.text


def test_donor_of_both_sees_two_sections_and_two_totals_never_summed(db):
    _india()
    _usa("ACC-IN")
    secs = donor_portal.sections(webdb.one("accounts", "account_id", "ACC-IN"))
    assert [s["entity"] for s in secs] == ["AF USA", "AF India"]
    assert [s["total_str"] for s in secs] == ["$5,000", "₹1,52,500"]
    _, r = _page("ACC-IN")
    assert r.text.count('<h2 class="org">') == 2
    assert "Avanti Fellows USA" in r.text and "Avanti Fellows (India)" in r.text
    assert "501(c)(3)" in r.text and "12A and 80G" in r.text      # both registration lines
    assert r.text.index("$5,000") < r.text.index("₹1,52,500")


def test_usa_only_page_is_unchanged(db):
    webdb.insert("accounts", {"account_id": "ACC-US", "account_name": "Rohan Mehta", "type": "Individual"})
    _usa("ACC-US")
    _, r = _page("ACC-US")
    assert "Avanti Fellows USA" in r.text and "501(c)(3)" in r.text and "12A" not in r.text
    assert '<h2 class="org">' not in r.text and 'class="mark"' not in r.text   # full USA logo


def test_account_with_no_gifts_takes_its_grants_organisation(db):
    webdb.insert("accounts", {"account_id": "ACC-NEW", "account_name": "Asha Example", "type": "Individual"})
    webdb.insert("grants", {"grant_id": "G-NEW", "account": "Asha Example", "entity": "AF India",
                            "grant_name": "Asha Example FY27"})
    _, r = _page("ACC-NEW")
    assert "Avanti Fellows (India)" in r.text and "No recorded gifts yet" in r.text and "₹0" in r.text


def test_india_receipt_download_is_token_scoped(db):
    _india()
    webdb.insert("accounts", {"account_id": "ACC-OTHER", "account_name": "Neel Shah", "type": "Individual"})
    tok = server.mintDonorToken("ed", "ACC-IN")["token"]
    other = server.mintDonorToken("ed", "ACC-OTHER")["token"]
    c = TestClient(server.app)
    r = c.get(f"/donor/{tok}/receipt/DON-80G-AF027-26-27")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert "80g-receipt-AF027-26-27" in r.headers["content-disposition"]
    assert db.asked == [FID_80G]
    assert c.get(f"/donor/{other}/receipt/DON-80G-AF027-26-27").status_code == 404   # not their gift
    assert c.get(f"/donor/{tok}/receipt/DON-RAZORPAY-pay_2").status_code == 404      # no receipt
    assert db.asked == [FID_80G]                                                  # Drive never asked


def test_drive_failure_is_a_real_error_not_an_empty_file(db, monkeypatch):
    _india()
    monkeypatch.setattr(server, "_drive_svc", lambda: _FakeDrive(fail=True))
    tok = server.mintDonorToken("ed", "ACC-IN")["token"]
    assert TestClient(server.app).get(f"/donor/{tok}/receipt/DON-80G-AF027-26-27").status_code == 502


def test_staff_receipt_route_needs_a_signed_in_user(db, monkeypatch):
    _india()
    c = TestClient(server.app)
    r = c.get("/gift-receipt/DON-RAZORPAY-pay_1")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert c.get("/gift-receipt/DON-RAZORPAY-pay_2").status_code == 404      # no receipt on file
    assert c.get("/gift-receipt/NO-SUCH-GIFT").status_code == 404
    monkeypatch.setattr(server, "_user", lambda req: "")
    assert c.get("/gift-receipt/DON-RAZORPAY-pay_1").status_code == 403


def test_account_page_rows_say_which_gifts_have_a_receipt(db):
    _india()
    _usa("ACC-IN")
    rows = {r["donation_id"]: r["has_receipt"] for r in server.getDonations("u", "ACC-IN")["rows"]}
    assert rows == {"DON-80G-AF027-26-27": True, "DON-RAZORPAY-pay_1": True,
                    "DON-RAZORPAY-pay_2": False, "D-USA-1": True}


def test_inr_grouping():
    assert donor_portal._inr(0) == "₹0"
    assert donor_portal._inr(999) == "₹999"
    assert donor_portal._inr(152500) == "₹1,52,500"
    assert donor_portal._inr(12345678) == "₹1,23,45,678"


def test_india_method_lines_read_for_a_donor():
    assert donor_portal._method({"entity": "AF India", "platform": "Audited-Financials"}) == \
        "Year total, from our audited accounts"
    assert donor_portal._method({"entity": "AF India", "platform": "Bank-Wire"}) == "Bank transfer"
    assert donor_portal._method({"entity": "AF India", "platform": "80G Receipts",
                                 "payment_method": "RTGS", "receipt_no": "AF031/26-27"}) == \
        "RTGS · 80G receipt AF031/26-27"
