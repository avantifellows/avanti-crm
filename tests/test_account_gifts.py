"""One rule for what an account has given (account_gifts), used by the account page, the donor's
public Giving page and the Giving list — so a pending transfer or an employer match reads the
same everywhere."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import account_gifts  # noqa: E402
import donor_portal  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    webdb.insert("accounts", {"account_id": "ACC-D", "account_name": "Asha Example", "type": "Individual"})
    _row("G-1", date="2025-10-15", amount=1000.0, platform="Benevity-USA", company="Google")
    _row("G-1-M", date="2025-10-15", amount=1000.0, platform="Benevity-USA", company="Google",
         tag_type="Workplace-Match", parent_donation_id="G-1")
    _row("G-2", date="2024-10-06", amount=500.0)
    _row("G-PEND", date="2026-11-02", amount=1530.0, source="stripe_api-pending")
    _row("G-NOISE", date="2026-01-01", amount=99.0, tag_type="Reimbursement")
    return p


def _row(did, **kw):
    r = {"donation_id": did, "account_id": "ACC-D", "entity": "AF USA", "currency": "USD",
         "platform": "Stripe", "tag_type": "Individual", "source": "stripe_api"}
    r.update(kw)
    webdb.insert("donations", r)


def test_each_row_is_a_gift_a_match_pending_or_not_giving():
    k = account_gifts.kind
    assert k({"account_id": "A", "tag_type": "Individual"}) == "gift"
    assert k({"account_id": "A", "tag_type": "Workplace-Match"}) == "match"
    assert k({"account_id": "A", "tag_type": "Individual", "source": "vo-pending"}) == "pending"
    assert k({"account_id": "A", "tag_type": "Individual", "source": "stripe_api-pending"}) == "pending"
    assert k({"account_id": "A", "tag_type": "Bank-Deposit"}) is None
    assert k({"account_id": "", "tag_type": "Individual"}) is None
    assert server._is_giving({"account_id": "A", "tag_type": "Workplace-Match"})
    assert not server._is_giving({"account_id": "A", "tag_type": "Individual", "source": "vo-pending"})


def test_matches_sit_under_their_gift_and_pending_is_never_counted(db):
    g = account_gifts.for_account("ACC-D", webdb.rows("donations"))
    assert [x["donation_id"] for x in g["gifts"]] == ["G-1", "G-2"]
    assert [m["donation_id"] for m in g["gifts"][0]["matches"]] == ["G-1-M"]
    assert [x["donation_id"] for x in g["pending"]] == ["G-PEND"]
    assert g["received"] == {"USD": 2500.0} and g["pending_total"] == {"USD": 1530.0}
    assert g["matched"] == {"USD": 1000.0}


def test_account_page_portal_and_giving_rollups_agree(db):
    page = server.getDonations("u", "ACC-D")
    assert page["totals_by_currency"][0]["amount"] == 2500.0                     # pending left out
    assert page["pending_totals"][0]["amount"] == 1530.0
    assert {r["donation_id"]: r["kind"] for r in page["rows"]}["G-PEND"] == "pending"
    portal = donor_portal.section("ACC-D", "AF USA")
    assert portal["total_str"] == "$2,500" and portal["matched_str"] == "$1,000"
    assert [p["amount_str"] for p in portal["pending"]] == ["$1,530"]
    assert server._giving_maps()["ACC-D"]["total_giving_usd"] == 2500.0
    assert server._donations_by_account()["ACC-D"] == 2500.0


def test_portal_shows_the_match_under_the_gift_and_the_pending_gift_as_processing(db):
    html = donor_portal.portal_html("Asha Example", [donor_portal.section("ACC-D", "AF USA")], "tok" * 8)
    assert "Matched by Google" in html and "including $1,000 matched by your employer" in html
    assert "Processing" in html and "$1,530" in html
    assert html.index("$1,530") < html.index("Matched by Google")                 # newest first


def test_giving_list_lists_pending_gifts_on_their_own(db):
    pend = server.getPipeline("u")["AF USA"]["pending"]
    assert [(p["account_name"], p["amount"]) for p in pend] == [("Asha Example", 1530.0)]
    ind = {i["account_id"]: i for i in server.getPipeline("u")["AF USA"]["individuals"]}
    assert ind.get("ACC-D", {}).get("total", 2500.0) == 2500.0                    # not in the rollup


def test_renewal_ask_is_based_on_the_donors_own_landed_gift(db):
    server.recomputeTargetGifts()
    t = webdb.one("target_gifts", "target_id", "ACC-D:AF USA")
    assert (t["basis_date"], float(t["basis_amount"])) == ("2025-10-15", 1000.0)   # not the $1,530 on its way
