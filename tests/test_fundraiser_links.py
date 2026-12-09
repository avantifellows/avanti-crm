"""Fundraisers on the account pages (fundraiser_links.py): which page a donor came through, what an
account organised and matched, and the Accounts-list tag. Everything is read from
fundraiser_gifts, so these tests set up pages, donations and gift links and read them back."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("AVANTI_FAKE_DRIVE", "1")

import pytest  # noqa: E402
import webdb  # noqa: E402
import server  # noqa: E402
import fundraisers as fr  # noqa: E402
import fundraiser_links as fl  # noqa: E402

from tests.conftest import USER as BY  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _insert(table, row):
    with webdb._conn() as c:
        cols = list(row)
        c.execute(f"INSERT INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                  [row[k] for k in cols])


def _account(aid, name):
    _insert("accounts", {"account_id": aid, "account_name": name, "type": "Individual", "archived": ""})


def _gift(did, aid, amount, date="2026-12-01", fid=None, **kw):
    _insert("donations", {"donation_id": did, "account_id": aid, "platform": "Razorpay", "entity": "AF India",
                          "date": date, "currency": "INR", "amount": amount, "donor_name": "Giver",
                          "tag_type": "Individual", "source": "razorpay_api", **kw})
    if fid:
        fr.link(did.replace("DON-", "pay_"), fid, donation_id=did)


def _page(title="Asha's Birthday Fundraiser", **kw):
    f = fr.create({"title": title, "organiser_name": "Asha", "home": "india", "goal_inr": 100000,
                   "match_name": "Ravi", "match_ratio_inr": 1, **kw}, by=BY)
    fr.set_status(f["fundraiser_id"], "live", BY)
    return fr.get(f["fundraiser_id"])


@pytest.fixture
def setup(db):
    _account("ACC-parent", "Ravi Example")
    _insert("contacts", {"contact_id": "C-asha", "account": "Ravi Example", "full_name": "Asha"})
    f = _page(contact_id="C-asha", match_account_id="ACC-parent")
    fid = f["fundraiser_id"]
    _account("ACC-new", "New Giver")            # first gift ever was on the page
    _gift("DON-a1", "ACC-new", 2500, fid=fid)
    _gift("DON-a2", "ACC-new", 1000, date="2026-12-20")   # a later gift elsewhere
    _account("ACC-old", "Old Giver")            # gave before; the page was a later gift
    _gift("DON-b0", "ACC-old", 5000, date="2025-06-01")
    _gift("DON-b1", "ACC-old", 3000, fid=fid)
    _gift("DON-b2", "ACC-old", 700, fid=fid, tag_type="Reimbursement")   # refunded
    return fid


def test_new_donor_came_in_via_the_page(setup):
    out = fl.for_account("ACC-new")
    assert out["came_via"]["fundraiser_id"] == setup
    assert out["came_via"]["title"] == "Asha's Birthday Fundraiser"
    assert [g["donation_id"] for g in out["gave"]] == ["DON-a1"]
    assert set(out["by_donation"]) == {"DON-a1"}          # the later non-page gift is not tagged
    assert out["count"] == 1 and not out["organised"] and not out["matched"]


def test_existing_donor_gave_through_it_but_did_not_come_in_via_it(setup):
    out = fl.for_account("ACC-old")
    assert out["came_via"] is None
    gave = {g["donation_id"]: g["counts"] for g in out["gave"]}
    assert gave == {"DON-b1": True, "DON-b2": False}      # the refund is listed, not counted


def test_organiser_and_matcher_account_sees_soft_credit(setup):
    out = fl.for_account("ACC-parent", {"C-asha"})
    assert [x["fundraiser_id"] for x in out["organised"]] == [setup]
    assert [x["fundraiser_id"] for x in out["matched"]] == [setup]
    t = out["organised"][0]["totals"]["INR"]
    assert t["raised"] == 5500 and t["donors"] == 2       # refund left out
    assert t["matched"] == 5500                           # 1:1, no cap
    assert out["gave"] == [] and out["came_via"] is None and out["count"] == 1


def test_organiser_needs_the_contact_on_the_account(setup):
    assert fl.for_account("ACC-new", {"C-someone-else"})["organised"] == []


def test_rejected_pages_are_left_out(db):
    _account("ACC-x", "X")
    f = fr.create({"title": "Nope", "organiser_name": "N", "home": "india", "goal_inr": 1000}, by=BY)
    fr.set_status(f["fundraiser_id"], "rejected", BY)
    _gift("DON-x1", "ACC-x", 100, fid=f["fundraiser_id"])
    assert fl.for_account("ACC-x")["count"] == 0
    assert "fundraisers" not in fl.tag_rows([{"id": "ACC-x"}])[0]


def test_accounts_list_rows_carry_page_titles(setup):
    rows = fl.tag_rows([{"id": "ACC-new"}, {"id": "ACC-old"}, {"id": "ACC-parent"}])
    assert rows[0]["fundraisers"] == ["Asha's Birthday Fundraiser"]
    assert rows[1]["fundraisers"] == ["Asha's Birthday Fundraiser"]
    assert "fundraisers" not in rows[2]                   # organising is not giving through it


def test_fundraiser_page_gifts_carry_the_donor_account(setup):
    rows = fr._gift_rows([setup])[setup]
    assert {r["account_id"] for r in rows} == {"ACC-new", "ACC-old"}


def test_server_wires_it_into_the_account_page_and_list():
    import inspect
    assert "fundraiser_links.for_account" in inspect.getsource(server.getDonorFull)
    assert "fundraiser_links.tag_rows" in inspect.getsource(server.listDonors)
