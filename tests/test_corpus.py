"""Corpus (endowment) gifts (corpus.py): the principal is in no giving total, its yearly interest is
money available but never a commitment, and the donor is never due to renew nor lapsed. Fake data."""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

import account_gifts
import corpus
import donor_renewal
import next_move
import server
import webdb
from conftest import preview_js

USER = "owner@avantifellows.org"
IN = "AF India"
T = dt.date(2026, 12, 22)          # AF India FY27
MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"


def _gift(did, aid, name, date, amount, **kw):
    webdb.insert("donations", {"donation_id": did, "account_id": aid, "account_name": name, "donor_name": name,
                               "date": date, "amount": amount, "currency": "INR", "entity": IN,
                               "tag_type": "Individual", "platform": "Test", **kw})


def _grant(gid, account, **kw):
    webdb.insert("grants", {"grant_id": gid, "account": account, "grant_name": gid + " name", "status": "Approved",
                            "entity": IN, "currency": "INR", "created_at": "2026-04-01", **kw})


@pytest.fixture
def db(crm_full):
    """Asha gave a corpus of 1,000,000 in FY21, ordinary gifts in FY25, and earns interest each year.
    Ravi is an ordinary donor with a grant."""
    for aid, name in (("ACC-ASHA", "Asha Example"), ("ACC-RAVI", "Ravi Test"), ("ACC-TRUST", "Sample Trust")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "fr_poc": "AS",
                                  "type": "Foundation" if aid == "ACC-TRUST" else "Individual"})
    _gift("D-CORPUS", "ACC-ASHA", "Asha Example", "2020-12-21", 1000000, tag_type="Corpus")
    _gift("D-OLD", "ACC-ASHA", "Asha Example", "2024-06-01", 5000)
    _grant("G-INT", "Asha Example", grant_type="Corpus interest", fy26_amount="70000", fy27_amount="80000",
           fy27_carry="20000", end_date="2027-03-31", cost_centre="Flexible — Org Wide")
    _grant("G-RAVI", "Ravi Test", grant_type="Individual", fy27_amount="300", end_date="2028-03-31")
    return crm_full


def _view(back=0):
    return server.getPipeline(USER, back)[IN]


def test_the_principal_is_no_gift_but_its_giver_is_known():
    d = {"account_id": "A", "tag_type": "Corpus"}
    assert corpus.is_gift(d) and account_gifts.kind(d) is None and not account_gifts.counts(d)
    assert not corpus.is_gift({"tag_type": "Corpus"}), "no donor yet"
    assert not corpus.is_gift({"account_id": "A", "tag_type": "Individual"})


def test_giving_counts_neither_the_principal_nor_the_interest(db):
    E = _view()
    assert E["Approved"] == 300, "only Ravi's grant"
    assert [g["grant_id"] for g in E["grants"]] == ["G-RAVI"]
    asha = next(i for i in E["individuals"] if i["account_id"] == "ACC-ASHA")
    assert asha["total"] == 5000 and asha["grant_cur"] == 0
    m = server._giving_maps()["ACC-ASHA"]
    assert m["committed_usd"] == 0 and "10" not in m["total_giving"]
    assert server.getDonations(USER, "ACC-ASHA")["total_rows"] == 1


def test_the_interest_no_longer_hides_the_gifts_of_the_same_year(db):
    # FY25 (back 2): the interest grant used to stand in for the donor's own gifts
    webdb.update_fields("grants", "grant_id", "G-INT", {"fy25_amount": "60000"})
    E = _view(2)
    asha = next(i for i in E["individuals"] if i["account_id"] == "ACC-ASHA")
    assert asha["cur_fy"] == 5000 and asha["grant_cur"] == 0 and E["Approved"] == 0


def test_the_giving_panel_shows_what_the_year_can_spend(db):
    (r,) = _view()["corpus"]
    assert (r["interest"], r["carry"], r["available"], r["principal"]) == (80000, 20000, 100000, 1000000)
    assert (r["account_id"], r["grant_id"], r["account"]) == ("ACC-ASHA", "G-INT", "Asha Example")
    (r,) = _view(1)["corpus"]
    assert (r["interest"], r["carry"], r["available"]) == (70000, 0, 70000)
    assert _view(9)["corpus"] == [], "before the corpus was given"
    assert server.getPipeline(USER, 0)["AF USA"]["corpus"] == []


def test_a_principal_with_no_interest_grant_still_shows_once(db):
    _gift("D-T", "ACC-TRUST", "Sample Trust", "2026-05-01", 700, tag_type="Corpus")
    _grant("G-INT2", "Asha Example", grant_type="Corpus interest", fy27_amount="1")
    rows = _view()["corpus"]
    assert sum(r["principal"] for r in rows) == 1000700, "a donor with two interest grants is not doubled"
    trust = next(r for r in rows if r["account_id"] == "ACC-TRUST")
    assert trust["principal"] == 700 and trust["available"] == 0 and trust["grant_id"] == ""
    assert all(i["account_id"] != "ACC-TRUST" for i in _view()["institutions"])


def _stage(aid):
    return next(a for a in server.listDonors(USER) if a["id"] == aid)["derived_stage"]


def test_a_corpus_donor_is_never_due_to_renew_and_never_lapsed(db):
    assert _stage("ACC-ASHA") == "Corpus donor"          # last ordinary gift two years ago
    E = _view()
    asha = next(i for i in E["individuals"] if i["account_id"] == "ACC-ASHA")
    assert asha["pool"] == "1", "the sheet keeps them off Renewals and Lapsed"
    assert all(b["account_id"] != "ACC-ASHA" for b in E["renewals"] + E["lapsed"])
    p = server.getDonorFull(USER, "ACC-ASHA")
    assert p["derived_stage"] == "Corpus donor" and p["renewal"]["rows"] == []


def test_a_gift_this_year_or_a_live_ask_still_wins(db):
    _grant("G-ASK", "Asha Example", status="Sent", fy27_amount="10")
    assert _stage("ACC-ASHA") == "Pipeline"
    _gift("D-NEW", "ACC-ASHA", "Asha Example", "2026-06-01", 50)
    assert donor_renewal.stage({"account_id": "ACC-ASHA"}, donor_renewal.index(webdb.rows("donations"))["ACC-ASHA"], T) \
        == "Committed"


def test_an_organisation_can_be_a_corpus_donor(db):
    _gift("D-T", "ACC-TRUST", "Sample Trust", "2020-05-01", 700, tag_type="Corpus")
    _grant("G-ENDED", "Sample Trust", status="Signed", end_date="2025-03-31", fy25_amount="5")
    assert _stage("ACC-TRUST") == "Corpus donor"
    assert all(b["account_id"] != "ACC-TRUST" for b in _view()["lapsed"])
    assert "ACC-TRUST" not in next_move.for_accounts(["ACC-TRUST"], {}, T), "no Lapsed move either"


def test_the_marks_are_read_from_the_live_rows(db):
    assert corpus.donor_ids() == {"ACC-ASHA"}
    webdb.update_fields("donations", "donation_id", "D-CORPUS", {"tag_type": "Individual"})
    assert corpus.donor_ids() == {"ACC-ASHA"}, "the interest grant alone is enough"
    webdb.update_fields("grants", "grant_id", "G-INT", {"archived": "1"})
    assert corpus.donor_ids() == frozenset()


def test_the_interest_grant_keeps_its_reports_and_never_renews(db):
    g = [{"grant_id": "G", "status": "Approved", "grant_type": "Corpus interest", "end_date": "2026-03-31", "entity": IN}]
    late = [{"report_type": "Programme report", "deadline": "2026-10-30"}]
    assert [m["code"] for m in next_move.account_moves(g, late, "", "", T)] == ["report_overdue"]
    assert [m["code"] for m in next_move.account_moves(g, [], "", "", T)] == ["on_track"]
    import grant_renewals
    row = webdb.one("grants", "grant_id", "G-INT")
    assert grant_renewals.renewal_state(row, set()) == ""
    assert grant_renewals.renewal_state(dict(row, grant_type="Individual"), set()) == "not_started"


def test_the_money_is_still_there_to_budget_against(db):
    import budget_feed
    feed = {g["crm_grant_id"]: g for g in budget_feed.grants_feed()["grants"]}
    assert feed["G-INT"]["amounts"]["fy27"] == 80000 and feed["G-INT"]["carry_forward"] == 20000


def test_the_account_card_lists_the_gift_and_each_years_interest(db):
    c = server.getDonorFull(USER, "ACC-ASHA")["corpus"]
    assert [(g["date"], g["amount"]) for g in c["gifts"]] == [("2020-12-21", 1000000)]
    assert [(y["year"], y["interest"], y["carry"], y["available"]) for y in c["interest"][0]["years"]] == [
        (27, 80000, 20000, 100000), (26, 70000, 0, 70000)]
    assert server.getDonorFull(USER, "ACC-RAVI")["corpus"] is None


def test_a_corpus_donor_is_a_donor_for_the_newsletter(db):
    import contact_segments
    webdb.insert("contacts", {"contact_id": "C-A", "full_name": "Asha Example", "account": "Sample Trust",
                              "primary_email": "asha@example.org"})
    _gift("D-T", "ACC-TRUST", "Sample Trust", "2020-05-01", 700, tag_type="Corpus")
    seg = contact_segments.compute(contacts=webdb.rows("contacts"), accounts=webdb.rows("accounts"),
                                   donations=webdb.rows("donations"), contact_lists=[], account_people=[],
                                   team=[], grants=webdb.rows("grants"))
    assert seg["C-A"]["segment"] == contact_segments.DONOR[IN]


# ── recording one ──
def test_add_corpus_gift_records_it_once(db):
    r = corpus.addCorpusGift(USER, "ACC-TRUST", "2021-04-02", "2,500", "Shares, valued on the day")
    d = webdb.one("donations", "donation_id", r["donation_id"])
    assert (d["tag_type"], d["amount"], d["currency"], d["entity"], d["year"]) == ("Corpus", 2500, "INR", IN, "FY22")
    assert d["account_name"] == "Sample Trust" and d["tagged_by"] == USER
    with pytest.raises(ValueError, match="already recorded"):
        corpus.addCorpusGift(USER, "ACC-TRUST", "2021-04-02", 2500)
    assert any(x["row_id"] == r["donation_id"] for x in webdb.rows("changelog"))


@pytest.mark.parametrize("args,msg", [
    (("ACC-NONE", "2021-04-02", 5), "not found"), (("ACC-TRUST", "2021", 5), "date"),
    (("ACC-TRUST", "2999-01-01", 5), "past day"), (("ACC-TRUST", "2021-04-02", 0), "more than zero"),
    (("ACC-TRUST", "2021-04-02", "lots"), "not an amount")])
def test_add_corpus_gift_refuses_bad_input(db, args, msg):
    with pytest.raises(ValueError, match=msg):
        corpus.addCorpusGift(USER, *args)


def test_a_viewer_cannot_record_one(db):
    with pytest.raises(PermissionError):
        corpus.addCorpusGift("viewer@example.org", "ACC-TRUST", "2021-04-02", 5)


# ── the pages ──
_STUBS = r"""
var window=globalThis;function esc(s){return String(s==null?'':s);}function money(n,c){return (c==='USD'?'$':'₹')+n;}
function aesc(s){return esc(s);}function go(){}function _shRedraw(){}
"""


def _node(expr):
    js = (_STUBS + preview_js("function _yLabel(") + "\n" + (MODS / "table_sort.js").read_text() + "\n"
          + (MODS / "corpus.js").read_text() + f"\nprocess.stdout.write(JSON.stringify({expr}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


@node
def test_the_card_and_the_panel_draw(db):
    c = server.getDonorFull(USER, "ACC-ASHA")["corpus"]
    h = _node(f"_corpusCard({json.dumps(c)})")
    assert "₹1000000" in h and "given 2020-12-21" in h and "FY27" in h and "₹100000" in h
    assert "not recorded yet" not in h
    assert "not recorded yet" in _node(f"_corpusCard({json.dumps(dict(c, gifts=[]))})")
    assert _node("_corpusCard(null)") == "" and _node("_corpusPanel([],'INR','FY27')") == ""
    p = _node(f"_corpusPanel({json.dumps(_view()['corpus'])},'INR','FY27')")
    assert "1 donor " in p and "₹100000" in p and "available in FY27" in p
    head, body = p.split("<tbody>")
    assert head.count("<th ") + head.count("<th>") == body.count("<td") == 5
