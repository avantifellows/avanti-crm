"""A person's stage before they give, with no grant (person_stage.py): where it puts them, what ends it,
what a grant does to it, and the Giving sheet and account page that show it."""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import subprocess

import pytest

import donor_renewal as dr
import person_stage as ps
from test_account_page_render import _render as render_account
from test_donor_renewal import IN, MODS, US, USER, _g, db  # noqa: F401  (db: the fixture)
from test_giving_view_render import DATA, _acct, _render_src, _sheet

TODAY = dt.date.today()
D = lambda n: (TODAY + dt.timedelta(days=n)).isoformat()  # noqa: E731
node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _a(stage="Asked", **kw):
    return {"account_id": "A", "account_name": "Asha Example", "type": "Individual", "ask_stage": stage,
            "ask_entity": US, "ask_amount": "50000", "ask_since": D(-20), "ask_stage_on": D(-5), **kw}


@pytest.mark.parametrize("stage,lane,p,where", [
    ("Qualified lead", "prospecting", 0, "Cultivation"), ("Outreach made", "prospecting", 0, "Cultivation"),
    ("In conversation", "cultivation", .2, "Cultivation"), ("Asked", "pipeline", .6, "Pipeline")])
def test_each_stage_has_its_lane_and_weight(stage, lane, p, where):
    a = ps.open_ask(_a(stage), None, [])
    assert (a["lane"], round(a["w"]), a["currency"], a["in_stage_days"]) == (lane, 50000 * p, "USD", 5)
    assert ps.position(_a(stage), None, []) == where


def test_who_has_no_open_ask():
    assert ps.open_ask(_a("Not now"), None, []) is None and ps.position(_a("Not now"), None, []) == "Not now"
    assert ps.open_ask(_a(type="Foundation"), None, []) is None
    assert ps.open_ask(_a(archived="1"), None, []) is None


@pytest.mark.parametrize("day,ent,still", [(-1, US, False), (-1, IN, False), (-30, US, True)])
def test_a_gift_after_the_ask_began_ends_it(day, ent, still):
    gave = dr.index([_g(D(day), ent=ent)]).get("A")
    assert bool(ps.open_ask(_a(), gave, [])) is still


@pytest.mark.parametrize("grant,still", [
    ({"status": "Sent", "created_at": D(-60)}, False),               # an open ask, however old
    ({"status": "Signed", "created_at": D(-60)}, True),              # an older grant, and now a new ask
    ({"status": "Sent", "created_at": D(-1), "archived": "1"}, True)])
def test_an_open_grant_always_wins(grant, still):
    assert bool(ps.open_ask(_a(), None, [grant])) is still


def _acc(db):
    return db.one("accounts", "account_id", "A")


def _stage_of(db):
    import contact_segments
    a = _acc(db)
    return contact_segments.stage_for(a, contact_segments.live_grants(db.rows("grants")).get(a["account_name"], []),
                                      dr.index(db.rows("donations")).get("A"))


def test_set_move_and_clear(db):
    r = ps.setPersonStage(USER, "A", "Qualified lead", US)
    assert r["open"]["lane"] == "prospecting" and _stage_of(db) == "Cultivation"
    db.update_fields("accounts", "account_id", "A", {"ask_since": D(-9), "ask_stage_on": D(-9)})
    r = ps.setPersonStage(USER, "A", "Asked", amount="50,000")
    assert (r["open"]["amount"], r["open"]["since"], r["open"]["stage_since"]) == (50000, D(-9), D(0)), "the same ask, a new stage"
    ps.setPersonStage(USER, "A", "Asked")
    assert _acc(db)["ask_amount"] == "50000", "an amount not sent is left alone"
    ps.setPersonStage(USER, "A", "Asked", IN)
    assert _acc(db)["ask_amount"] == "", "the other currency"
    assert ps.setPersonStage(USER, "A", "Not now")["open"] is None and _stage_of(db) == "Not now"
    ps.setPersonStage(USER, "A", "")
    assert not any(_acc(db)[f] for f in ps.FIELDS) and _stage_of(db) == "Contact"
    assert any("ask_stage" in json.dumps(r, default=str) for r in db.rows("changelog"))


def test_after_a_gift_the_next_ask_starts_afresh(db):
    db.update_fields("accounts", "account_id", "A", {k: v for k, v in _a().items() if k.startswith("ask_")})
    db.insert("donations", _g(D(-2), 500, US))
    assert ps.open_asks(db.rows("accounts"), [], db.rows("donations")) == {}
    r = ps.setPersonStage(USER, "A", "In conversation")
    assert (r["open"]["since"], r["open"]["amount"]) == (D(0), 0)


@pytest.mark.parametrize("args,why", [(("Sent", US), "must be one of"), (("Asked", ""), "AF India or AF USA"),
                                      (("Asked", US, "lots"), "not an amount"), (("Asked", US, "-1"), "more than zero")])
def test_refusals(db, args, why):
    with pytest.raises(ValueError, match=why):
        ps.setPersonStage(USER, "A", *args)
    db.update_fields("accounts", "account_id", "A", {"type": "Foundation"})
    with pytest.raises(ValueError, match="Add a grant"):
        ps.setPersonStage(USER, "A", "Asked", US)
    with pytest.raises(PermissionError):
        ps.setPersonStage("viewer@example.org", "A", "Asked", US)


def _grant(db, status, **kw):
    db.insert("grants", {"grant_id": "G", "grant_code": "ASE-ORG", "grant_name": "Example gift", "account": "Asha Example",
                         "status": status, "entity": US, "currency": "USD", "created_at": D(0) + " 09:00", **kw})


OPEN = ["Qualified lead", "In conversation", "Concept note", "Sent", "Final stages of approval"]


def _rpc(method, *args):
    """Through the dispatcher, as the website and the connector call it."""
    import asyncio
    import server
    r = asyncio.run(server.run_rpc(method, list(args), USER))
    assert isinstance(r, dict), r.body
    return r["result"]


@pytest.fixture
def held(db):
    """Asha Example, asked for $20,000, with the ask in a grant."""
    ps.setPersonStage(USER, "A", "Asked", US, "20000")
    _grant(db, "Sent", fy26_amount="75000", created_at=D(-10))
    ps.settle(USER)
    return db


def test_a_new_grant_takes_the_ask_with_its_stage_and_amount(db):
    import giving_export
    col = f"fy{giving_export.year_of(US)}_amount"
    _rpc("setPersonStage", "A", "Asked", US, "50000")
    new = lambda **kw: {"table": "Grants", "values": {"account": "Asha Example", "status": "Qualified lead", **kw}}  # noqa: E731
    _rpc("saveRecord", new(grant_name="Example centre", grant_code="ASE-COE", entity=US, currency="USD"))
    g = db.rows("grants")[0]
    assert (g["status"], g[col]) == ("Sent", "50000")
    a = _acc(db)
    assert (a["ask_stage"], a["ask_amount"], a["ask_grants"]) == ("", "", g["grant_id"]), "in one place"
    with pytest.raises(ValueError, match="open ask as a grant"):
        ps.setPersonStage(USER, "A", "Asked")
    _rpc("saveRecord", new(grant_name="Second", grant_code="ASE-TWO", entity=US, currency="USD"))
    two = db.one("grants", "grant_name", "Second")
    assert two["status"] == "Qualified lead" and not two.get(col), "the ask already moved: the second is its own"
    assert len(_acc(db)["ask_grants"].split(",")) == 2


@pytest.mark.parametrize("sent,want", [
    ({"entity": IN}, ("Sent", "")), ({"entity": US, "status": "Final stages of approval"}, ("Final stages of approval", "50000")),
    ({"entity": US, "fy27_amount": "9"}, ("Sent", "")), ({"entity": US, "status": "Signed"}, ("Signed", ""))])
def test_what_a_new_grant_keeps_of_its_own(db, monkeypatch, sent, want):
    monkeypatch.setattr(ps.giving_export, "year_of", lambda e: 26)
    ps.setPersonStage(USER, "A", "Asked", US, "50000")
    g = ps.into_grant({"account": "Asha Example", "status": "Qualified lead", **sent})
    assert (g["status"], g.get("fy26_amount", "")) == want


@pytest.mark.parametrize("change", [
    lambda: _rpc("setInlineField", "grant", "G", "status", "On hold"),
    lambda: _rpc("bulkSetGrantStatus", ["G"], "Deprioritized"),
    lambda: _rpc("setArchived", "Grants", "G", True)])
def test_a_grant_that_falls_through_gives_the_ask_back_and_asks(held, change):
    r = change()
    assert [q["account_id"] for q in r["asks"]] == ["A"] and "Where do they stand now?" in r["asks"][0]["question"]
    a = ps.open_ask(_acc(held), None, held.rows("grants"))
    assert (a["stage"], a["amount"], a["entity"], a["check"]) == ("In conversation", 0, US, True), "no old amount in the forecast"
    assert ps.settle(USER) == [], "asked once"
    r = _rpc("setPersonStage", "A", "Asked")
    assert r["open"]["stage"] == "Asked" and not r["open"]["check"]


def test_moved_to_another_account_gives_it_back(held):
    held.update_fields("grants", "grant_id", "G", {"account": "Example Foundation"})
    assert len(ps.settle(USER)) == 1


@pytest.mark.parametrize("status", ["Approved", "Signed", "Grant Complete / Ended"])
def test_a_yes_ends_it_and_archiving_later_changes_nothing(held, status):
    held.update_fields("grants", "grant_id", "G", {"status": status})
    assert ps.settle(USER) == [] and not any(_acc(held).get(f) for f in ps.FIELDS)
    assert "asks" not in _rpc("setArchived", "Grants", "G", True) and not _acc(held)["ask_stage"]


def test_archiving_a_rejected_grant_leaves_the_answer_alone(held):
    held.update_fields("grants", "grant_id", "G", {"status": "Rejected"})
    ps.settle(USER)
    _rpc("setPersonStage", "A", "Not now")
    assert "asks" not in _rpc("setArchived", "Grants", "G", True) and _acc(held)["ask_stage"] == "Not now"


def test_reopened_it_goes_back_in(held):
    _rpc("setArchived", "Grants", "G", True)
    _rpc("setArchived", "Grants", "G", False)
    a, g = _acc(held), held.rows("grants")[0]
    assert (a["ask_stage"], a["ask_check"], a["ask_grants"]) == ("", "", "G") and g["status"] == "Sent" and g["fy26_amount"] == "75000"


def test_with_two_grants_it_comes_back_only_after_the_last(held):
    held.insert("grants", {"grant_id": "G2", "grant_code": "ASE-TWO", "grant_name": "Second", "account": "Asha Example",
                           "status": "In conversation", "entity": US, "created_at": D(-3)})
    ps.settle(USER)
    held.update_fields("grants", "grant_id", "G", {"status": "Rejected"})
    assert ps.settle(USER) == [] and _acc(held)["ask_grants"] == "G2"
    held.update_fields("grants", "grant_id", "G2", {"status": "Rejected"})
    assert len(ps.settle(USER)) == 1


def test_a_gift_since_the_ask_began_means_no_question(held):
    held.insert("donations", _g(D(-1), 500, US))
    held.update_fields("grants", "grant_id", "G", {"status": "Rejected"})
    assert ps.settle(USER) == [] and not _acc(held)["ask_stage"]


def test_the_first_change_after_a_deploy_is_noticed(db):
    """Grants open before this shipped are recorded before the first write, not after it."""
    _grant(db, "Sent")
    ps._first["done"] = ""
    assert len(_rpc("setArchived", "Grants", "G", True)["asks"]) == 1


def test_who_settle_leaves_alone(db):
    _grant(db, "Rejected")
    db.insert("accounts", {"account_id": "O", "account_name": "Acme Trust", "type": "Foundation"})
    db.insert("grants", {"grant_id": "O1", "grant_code": "ACT-ORG", "account": "Acme Trust", "status": "Sent"})
    n = len(db.rows("changelog"))
    assert ps.settle(USER) == [] and len(db.rows("changelog")) == n


def test_a_save_that_landed_is_never_reported_as_failed(held, monkeypatch, capsys):
    monkeypatch.setattr(ps, "settle", lambda u: 1 / 0)
    assert _rpc("setArchived", "Grants", "G", True)["ok"] and "ZeroDivisionError" in capsys.readouterr().err


def test_the_nightly_step_catches_what_a_script_changed(held):
    import housekeeping
    held.update_fields("grants", "grant_id", "G", {"status": "Rejected"})
    assert housekeeping.STEPS["person_asks"]() == {"came_back": 1}
    assert _acc(held)["ask_check"] == "1"


def test_giving_has_the_person_once_in_the_entity_that_asks(db):
    import server
    ps.setPersonStage(USER, "A", "Asked", US, "50000")
    P = server.getPipeline(USER)
    rows = [r for r in P[US]["individuals"] if r["account_id"] == "A"]
    assert len(rows) == 1 and rows[0]["ask"]["lane"] == "pipeline" and rows[0]["cur_fy"] == 0
    assert (P[US]["Sent"], P[US]["weighted"]) == (50000, 30000), "the daily brief reads these"
    assert not P[IN]["individuals"] and not server.getPipeline(USER, 1)[US]["individuals"]
    _grant(db, "Sent", fy26_amount="50000")
    P = server.getPipeline(USER)
    assert not any(r.get("ask") for r in P[US]["individuals"]), "the grant counts, not both"


def test_the_next_move_reads_the_ask(db):
    import next_move
    ps.setPersonStage(USER, "A", "Asked", US)
    m = next_move.for_accounts(["A"], {})["A"]
    assert m["code"] == "pipeline_quiet" and "on the ask" in m["line"]


def test_a_merge_carries_the_ask_whole(db):
    ps.setPersonStage(USER, "A", "Asked", US, "50000")
    db.insert("accounts", {"account_id": "B", "account_name": "A. Example", "type": "Individual"})
    db.merge_account("A", "B", USER)
    b = db.one("accounts", "account_id", "B")
    assert (b["ask_stage"], b["ask_entity"], b["ask_amount"]) == ("Asked", US, "50000")


# ── The pages ──
def _data(**ask):
    d = json.loads(json.dumps(DATA))
    for i in d["pipeline"]["AF India"]["individuals"]:
        if i["account_id"] in ask:
            i["ask"] = ps.open_ask(_a(ask[i["account_id"]], ask_entity=IN), None, [])
    return d


@node
@pytest.mark.parametrize("stage,tab", [("Outreach made", "prospecting"), ("In conversation", "cultivation"), ("Asked", "pipeline")])
def test_the_sheet_lists_them_with_the_people(stage, tab):
    d = _data(**{"ACC-P6": stage})
    html = _render_src(tab, d)
    row = _acct(html, "Neha")
    assert stage in row and "_psOpen(this,event)" in row and "go('donor','ACC-P6')" in row
    assert html.index("<b>Individuals</b>") < html.index(">Neha</a>")
    n = len(_sheet(html)[0])
    assert row.count("<td") == n, "a cell for every column"
    if tab == "pipeline":
        assert "₹50000" in row and "₹30000" in row and "1 person" in html
    assert "Neha" not in _render_src("committed", d)


@node
def test_the_pipeline_tile_counts_an_ask_when_there_are_no_grants():
    """An amount typed on the sheet changes the ask in the loaded page, not the server's old total."""
    d = _data(**{"ACC-P6": "Asked"})
    d["pipeline"]["AF India"].update(grants=[], weighted=0)
    assert re.search(r"₹30000[^<]*(<[^>]+>\s*)*weighted", _render_src("prospecting", d))


@node
def test_a_lapsed_donor_being_asked_leaves_lapsed_and_one_due_to_renew_stays():
    d = _data(**{"ACC-P5": "Asked", "ACC-P4": "Asked"})
    assert ">Lata</a>" not in _render_src("lapsed", d) and ">Lata</a>" in _render_src("pipeline", d)
    ren = _acct(_render_src("renewals", d), "Ravi")
    assert "Asked" in ren and "Due to renew" not in ren and ">Ravi</a>" in _render_src("pipeline", d)


PERSON = {"account": {"account_id": "A", "account_name": "Asha Example", "type": "Individual"}, "grants": [], "contacts": [],
          "donations": {"rows": [], "totals_by_currency": []}, "derived_stage": "Pipeline"}


@node
def test_the_account_page_box():
    v = render_account({**PERSON, "ask": ps.for_page(_a(), None, [])})["view"]
    assert 'id="dAsk"' in v and 'value="50000"' in v and "Mark for outreach" not in v and "+ Add a grant" not in v
    v = render_account({**PERSON, "derived_stage": "Contact", "ask": ps.for_page(_a(""), None, [])})["view"]
    assert 'id="dAsk"' not in v and "+ Mark for outreach" in v
    v = render_account({**PERSON, "ask": ps.for_page(_a(), None, [{"status": "Sent"}])})["view"]
    assert 'id="dAsk"' not in v and "+ Mark for outreach" not in v, "the grant says where they stand"
    v = render_account({**PERSON, "ask": ps.for_page(_a(), None, [])}, readonly=True)["view"]
    assert 'id="dAsk"' in v and "<select" not in v.split('id="dAsk"')[1].split('id="d')[0]


@node
def test_the_pages_ask_where_they_stand():
    back = _a("In conversation", ask_check="1", ask_amount="")
    v = render_account({**PERSON, "ask": ps.for_page(back, None, [])})["view"]
    assert "Where do they stand now?" in v and v.count("_psAnswer(this") == 5
    d = _data(**{"ACC-P6": "In conversation"})
    for i in d["pipeline"]["AF India"]["individuals"]:
        if i.get("ask"):
            i["ask"]["check"] = True
    assert "Where do they stand now?" in _acct(_render_src("cultivation", d), "Neha")


@node
def test_mark_for_outreach_adds_a_grant_for_an_organisation_only():
    js = ("var window=globalThis,C=[];function run(m,a,cb){C.push(m);cb({code:'X'});}function runF(m){C.push(m);}\n" +
          (MODS / "person_stage.js").read_text() + "\n_psMark=function(){C.push('asks');};" +
          "_startChasingAsk('A','Asha Example','Individual');_startChasingAsk('B','Example Foundation','Foundation');console.log(JSON.stringify(C));")
    r = subprocess.run(["node", "-"], input=js, capture_output=True, text=True)
    assert json.loads(r.stdout) == ["asks", "suggestGrantCode", "saveRecord"], r.stderr
