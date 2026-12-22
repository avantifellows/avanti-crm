"""The whole Giving view rendered under node, one pass per tab: the sheet (giving_sheet.js,
Dec 2026) has one row per grant plus one per gift-only donor, every row has exactly as many
cells as the header, and every stage carries the year before and the year after.

A stray <td> shifts every cell right of it, so the header and the cells are counted on the
rendered HTML rather than on the source.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile

import pytest

from conftest import preview_js

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"

_STUBS = r"""
var window=globalThis; var document={getElementById:function(){return null;},querySelectorAll:function(){return [];}};
var location={hash:'#dash'};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s);}
function money(n,c){n=+n||0;return n?((c==='USD'?'$':'₹')+n):'—';}
function _who(v){return v||'';}
function statusPill(s){return '<span class="pill">'+esc(s)+'</span>';}
function runF(){}
function _toast(){}
function _gtypeCell(t){return '<span>'+esc(t||'—')+'</span>';}
function _gcodeTag(c){return c?'<div>'+esc(c)+'</div>':'';}
function _gids(l){return (l||[]).map(function(g){return g.grant_id;}).filter(Boolean);}
function _givingPendingPanel(){return '';}
function _corpusPanel(){return '';}
function _lvPill(K,f){return '<button class="pill-'+f.id+'">'+esc(f.label)+'</button>';}
function _lvMsList(){}
function _canEdit(){return true;}
function _projAge(){return '1h ago';}
function _sortAmt(v){return +v||0;}
function tbChips(){return '';}
function tbRow(l,r){return '<div class="tb">'+l+'</div>'+(r||'');}
function _yLabel(e,y){return (e==='AF USA'?'CY':'FY')+y;}
function _yLabelBoth(y){return 'FY/CY '+y;}
var _OUT=''; function setView(h){_OUT=h;}
function run(m,a,cb){if(m==='getGivingHistory')cb(window._HIST||{accounts:{},grants:{}});}
function _shRedraw(){}
var _DSH_GFIELDS=[{f:'fr_poc',label:'FR POC',who:true,any:true},{f:'status',label:'Status'},
  {f:'grant_type',label:'Grant type',any:true},{f:'cost_centre',label:'Cost centre',list:true},
  {f:'ops_poc',label:'Ops POC',who:true},{f:'likelihood',label:'Likelihood'}];
var _DSH_FLABEL={},_DSH_LIST={},_DSH_ANYROW={};
_DSH_GFIELDS.forEach(function(x){_DSH_FLABEL[x.f]=x.label;if(x.list)_DSH_LIST[x.f]=1;if(x.any)_DSH_ANYROW[x.f]=1;});
var CUR_ENT='AF India',CUR_DTAB='committed',CUR_NEEDS=false,CUR_DSH_Q='';
"""

G = lambda **k: {"grant_id": k.get("id"), "account": k.get("acct", "Acme"), "account_id": "ACC-" + k.get("acct", "Acme"),  # noqa: E731
                 "type": "Corporate", "grant_type": "CSR", "status": k["status"], "amount": k.get("amt", 100),
                 "budgeted": k.get("amt", 100), "carry_forward": 0, "fr_poc": "TM-1", "ops_poc": "TM-2",
                 "cost_centre": "CC1", "likelihood": "High", "decision_date": "2026-12-01",
                 "health": k.get("health", ""), "why": k.get("why", ""), "flags": k.get("flags", []),
                 "grant_code": k.get("id"), "fc_nfc": "FC",
                 "yr_budgeted": k.get("yrs", [0, k.get("amt", 100), 0]), "yr_carry": [0, 0, 0]}

DATA = {"pipeline": {"AF India": {
    "currency": "INR", "weighted": 50, "fy_prev_label": "FY26", "fy_cur_label": "FY27",
    "grants": [
        G(id="G1", status="Signed", amt=500, yrs=[111, 500, 777], health="red", why="No MoU. From the channel: late",
          flags=[{"family": "docs", "severity": "amber", "rank": 2, "label": "No MoU"},
                 {"family": "reporting", "severity": "red", "rank": 3, "label": "Q1 overdue"}]),
        G(id="G2", status="Approved", acct="Beta", health="ok"),
        G(id="G3", status="Sent", acct="Gamma", amt=300),
        G(id="G4", status="Final stages of approval", acct="Gamma", amt=200),
        G(id="G5", status="Qualified lead", acct="Delta", amt=0),
        G(id="G6", status="Sent", acct="Epsilon", amt=400),
        G(id="G7", status="Signed", acct="Acme", amt=50),
        dict(G(id="G8", status="Signed", acct="Pat", amt=90), type="Individual"),   # an individual's own grant
        G(id="G10", status="Sent", acct="Eta", amt=150),
        G(id="G11", status="In conversation", acct="Theta", amt=0),
    ],
    # giving_stages.grant_stages: a grant ending this year with no renewal, one that ended last
    # year and did not renew.
    "renewals": [{"grant_id": "Z1", "grant_name": "Zeta Centre", "grant_code": "ZET-CEN", "account": "Zeta",
                  "account_id": "ACC-Zeta", "entity": "AF India", "end_date": "2027-03-31", "end_year": 27,
                  "days_left": 100, "soon": True, "state": "not_started", "yr": [60, 70, 0], "last_amount": 70, "grant_type": "CSR", "fc_nfc": "FC",
                  "fr_poc": "TM-1", "status": "Signed"}],
    "lapsed": [{"grant_id": "K1", "grant_name": "Kappa Labs", "grant_code": "KAP-LAB", "account": "Kappa",
                "account_id": "ACC-Kappa", "entity": "AF India", "end_date": "2026-03-31", "end_year": 26,
                "days_left": -265, "soon": True, "state": "not_started", "yr": [80, 0, 0], "last_amount": 80, "grant_type": "Foundation", "fc_nfc": "FC",
                "fr_poc": "TM-1", "status": "Grant Complete / Ended"}],
    "individuals": [
        {"account_id": "ACC-P1", "account_name": "Pat", "fr_poc": "TM-1", "cur_fy": 10, "prev_fy": 5,
         "last_date": "2026-06-01", "total": 15, "count": 2,
         "type": "Individual", "grant_type": "Individual"},
        {"account_id": "ACC-P2", "account_name": "Old", "fr_poc": "TM-1", "cur_fy": 0, "prev_fy": 0,
         "last_date": "2011-01-01", "total": 9, "count": 1,
         "type": "Individual", "grant_type": "Individual"},
        {"account_id": "ACC-P3", "account_name": "Gita", "fr_poc": "TM-1", "cur_fy": 25, "prev_fy": 0,
         "last_date": "2026-08-01", "total": 25, "count": 1, "type": "Individual", "grant_type": "Individual",
         "by_year": {"27": 25}},
        # gave last year, not yet this year: Renewals
        {"account_id": "ACC-P4", "account_name": "Ravi", "fr_poc": "TM-1", "cur_fy": 0, "prev_fy": 40,
         "last_date": "2025-12-01", "total": 40, "count": 1, "expected": 55, "type": "Individual", "grant_type": "Individual",
         "by_year": {"26": 40}},
        # last gave two years ago: Lapsed
        {"account_id": "ACC-P5", "account_name": "Lata", "fr_poc": "TM-1", "cur_fy": 0, "prev_fy": 0,
         "last_date": "2024-11-01", "total": 12, "count": 1, "type": "Individual", "grant_type": "Individual",
         "by_year": {"25": 12}},
        # never gave: a first ask to them is a grant, so nothing to show here
        {"account_id": "ACC-P6", "account_name": "Neha", "fr_poc": "TM-1", "cur_fy": 0, "prev_fy": 0,
         "last_date": "", "total": 0, "count": 0,
         "type": "Individual", "grant_type": "Individual"},
    ],
    "institutions": [{"account_id": "ACC-DAF", "account_name": "Example Fund", "grant_type": "Foundation",
                      "fr_poc": "TM-1", "cur_fy": 60, "prev_fy": 40, "cur_fy_count": 1, "last_date": "2026-07-01",
                      "by_year": {"26": 40, "27": 60}}]}},
    "counts": {"ACC-Acme": 4}}
DATA["pipeline"]["AF India"]["individuals"][0]["grant_cur"] = 90      # Pat's money IS grant G8
DATA["pipeline"]["AF India"]["grants"][7]["account_id"] = "ACC-P1"
for _g in DATA["pipeline"]["AF India"]["grants"]:          # what compliance.decorate sends
    _g["issues"] = __import__("flag_engine").issue_items(_g)


def _render(tab: str, sel: bool = False, pre: str = "") -> str:
    return _render_src(tab, DATA, sel, pre)


def _render_src(tab: str, data: dict, sel: bool = False, pre: str = "") -> str:
    js = (_STUBS + pre + preview_js("var _GF_FALLBACK=", "function _gfBucket(",
                                    "function _fyLabel(", "function _grpByAcct(", "function _nAccts(",
                                    "function _dshSel(", "function _dshActive(", "function _dshTokens(",
                                    "function _dshMatch(")
          + "\n" + (MODS / "giving_view.js").read_text() + "\n" + (MODS / "giving_sheet.js").read_text() + "\n" + (MODS / "person_stage.js").read_text() + "\n" + (MODS / "giving_widths.js").read_text() + "\n" + (MODS / "table_sort.js").read_text() + "\n" + (MODS / "cultivation_split.js").read_text() + "\n" + (MODS / "committed_renewal.js").read_text() + "\n" + (MODS / "giving_status.js").read_text() + "\n" + (MODS / "giving_edit.js").read_text() + "\n" + (MODS / "issues.js").read_text() + "\n" + (MODS / "cultivation.js").read_text()
          + f"\nCUR_DTAB={json.dumps(tab)};window.CUR_GSEL={json.dumps(sel)};"
          + f"_dashView({json.dumps(data)});process.stdout.write(JSON.stringify(_OUT));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# Every account with something to expand, expanded.
EXPAND = "window._shExp={'ACC-Acme':1,'ACC-Gamma':1,'ACC-P1':1,'ACC-Zeta':1,'ACC-Delta':1,'ACC-Kappa':1};"
# What getGivingHistory returns for the fixture: Acme had an earlier, ended grant; Zeta's grant
# ended with no renewal; Delta is a cultivation prospect with a decision maker.
HIST = {"accounts": {
    "ACC-Acme": {"given": {"AF India": {"total": 900, "currency": "INR", "fx": "", "n": 3, "first": "2023-05-01", "last": "2026-06-01",
                                       "by_fy": {"25": 100, "26": 300, "27": 500}}},
                 "grants": [{"grant_id": "G1", "grant_name": "G1", "status": "Signed", "entity": "AF India", "fy": {"26": 111, "27": 500}},
                            {"grant_id": "G7", "grant_name": "G7", "status": "Signed", "entity": "AF India", "fy": {"27": 50}, "renews_grant_id": "H1"},
                            {"grant_id": "H1", "grant_name": "Old Labs", "status": "Grant Complete / Ended", "entity": "AF India",
                             "start_date": "2023-04-01", "end_date": "2025-03-31", "fy": {"24": 300, "25": 300}}],
                 "next_step": None},
    "ACC-Zeta": {"given": {}, "grants": [], "next_step": None},
    # gave only through grants nobody entered as gifts
    "ACC-Gamma": {"given": {}, "grants": [{"grant_id": "GX", "grant_name": "Earlier", "status": "Signed",
                                           "entity": "AF India", "fy": {"25": 30, "26": 40}}], "next_step": None},
    "ACC-Delta": {"priority": "H", "priority_reason": "Warm intro", "introduced_by": "Ravi Test (board)",
                  "funder_interests": "STEM, girls", "board_poc": "Sample Trustee", "last_heard": "2026-12-01", "last_heard_from": "email",
                  "last_heard_days": 17, "decision_maker": "Asha Example", "decision_maker_role": "Decision maker",
                  "next_step": {"title": "Send the concept note", "deadline": "2099-01-05", "assignee": "TM-1"},
                  "given": {}, "grants": []}},
    "grants": {"G5": {"stage_since": "2026-08-20", "in_stage_days": 120}}}
WITH_HIST = "window._HIST=" + json.dumps(HIST) + ";"


def _sheet(html: str):
    """(labels of the first table, account + grant rows of every table, lane total rows)."""
    t = html[html.index('<table class="modern no-sort gsheet"'):]
    heads = re.findall(r"<th[ >](?:(?!</th>).)*</th>", t.split("</thead>")[0])
    labels = [re.sub(r"<[^>]+>", "", h).strip() for h in heads]
    rows = re.findall(r'<tr class="g(?:acct|kid)[^"]*"(.*?)</tr>', t, re.S)
    totals = re.findall(r'<tr class="gtotal">(.*?)</tr>', t, re.S)
    return labels, rows, totals, []


def _tables(html: str):
    return re.findall(r'<table class="modern no-sort gsheet"(.*?)</table>', html, re.S)


def _cells(lane_row: str) -> int:
    return sum(int(c or 1) for c in re.findall(r'<td(?: colspan="(\d+)")?[ >]', lane_row))


def _acct(html, name):
    return [r for r in _sheet(html)[1] if f">{name}</a>" in r][0]


def _kid(html, name):
    return [r for r in _sheet(html)[1] if f'<span class="text-zinc-600">{name}</span>' in r][0]


LANES = ("prospecting", "cultivation", "pipeline", "renewals", "committed", "lapsed", "all")


@pytest.mark.parametrize("tab,sel", [(t, s) for t in LANES for s in (False, True)])
def test_every_row_has_as_many_cells_as_the_header(tab, sel):
    html = _render(tab, sel, pre=EXPAND + WITH_HIST)
    for t in _tables(html):
        heads = re.findall(r"<th[ >]", t.split("</thead>")[0])
        rows = re.findall(r'<tr class="g(?:acct|kid)[^"]*"(.*?)</tr>', t, re.S)
        assert rows, f"{tab}: no rows rendered"
        for r in rows:
            assert len(re.findall(r"<td[ >]", r)) == len(heads), (tab, sel)
        for ln in re.findall(r'<tr class="g(?:lane|total)">(.*?)</tr>', t, re.S):
            assert _cells(ln) == len(heads), (tab, sel, "lane label and total rows")


def test_each_lane_has_its_own_columns():
    """The Dec 2026 mock-up's order: Stage first in every lane (frozen beside Account), FR POC and
    Next step owner named the same everywhere."""
    lab = lambda tab: [x for x in _sheet(_render(tab))[0]]  # noqa: E731
    yrs = lab("committed")[7:10]
    assert all(re.fullmatch(r"FY\d\d", y) for y in yrs)
    assert lab("committed") == ["Account", "Stage", "Status", "Next move", "Next step", "Next step owner", "Giving till date"] + yrs \
        + ["Type", "FC", "FR POC", "Last interaction", ""], "Status in place of the three issue counts; renewal in next year's column"
    assert lab("pipeline") == ["Account", "Stage", "Ask " + yrs[1], "Weighted", "Next move", "Next step", "Next step owner",
                               "Decision date", "Days since", "In stage since", "Donor summary", "FR POC", "Board POC", "Priority", "Decision maker",
                               "Giving till date", "Given " + yrs[0], "Given " + yrs[1], "Ask " + yrs[0], "Ask " + yrs[2],
                               "FC", "Type", "Introduced by", "Funder interests", "Priority reason"]
    assert lab("cultivation") == ["Account", "Stage", "Next move", "Priority", "Donor summary", "Days since", "Next step", "Next step owner", "FR POC",
                                  "Board POC", "In stage since", "Giving till date", "Potential ask", "Priority reason",
                                  "Decision maker", "Given " + yrs[0], "Given " + yrs[1], "Type", "FC", "Expected closure",
                                  "Decision date"]
    assert lab("prospecting") == ["Account", "Stage", "Next move", "Priority", "Donor summary", "Days since", "Next step", "Next step owner", "FR POC",
                                  "Board POC", "Introduced by", "In stage since", "Funder interests", "Priority reason",
                                  "Type", "Giving till date"]
    assert lab("renewals") == ["Account", "Grant stage", "Renewal stage", "Next move", "Next step", "Next step owner", "FR POC", "Ends", "Up for renewal"] + yrs \
        + ["Type", "FC", "Last interaction", "Giving till date"]
    assert lab("lapsed") == ["Account", "Stage", "Next move", "Last gave", "Last amount", "FR POC", "Last interaction",
                             "Giving till date", "Type", "FC", "Next step", "Next step owner"]
    for tab in LANES:
        assert "Last interaction" not in lab(tab) or tab in ("committed", "renewals", "lapsed", "all"), tab
        assert all(h not in lab(tab) for h in ("POC", "FR owner", "Next action owner", "Docs", "Overdue", "Other"))
        assert "Renewal stage" not in lab(tab) or tab == "renewals", tab


def test_given_by_year_reads_gifts_by_year_else_the_won_grants_that_year():
    html = _render("pipeline", pre=WITH_HIST)
    heads = _sheet(html)[0]
    cell = lambda row, h: re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[heads.index(h)]  # noqa: E731
    g0, g1 = [h for h in heads if h.startswith("Given ")]
    gamma = _acct(html, "Gamma")
    assert "₹40" in cell(gamma, g0), "no gifts: the won grant's FY26"


def test_a_committed_year_shows_what_came_in_under_it():
    html = _render("committed", pre=EXPAND + WITH_HIST)
    heads = _sheet(html)[0]
    cell = lambda row, h: re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[heads.index(h)]  # noqa: E731
    yrs = heads[7:10]
    acme = _acct(html, "Acme")
    assert "₹300 received" in cell(acme, yrs[0]) and "₹500 received" in cell(acme, yrs[1]), "the account's gifts, by year"
    assert "received" not in cell(acme, yrs[2]), "nothing comes in ahead of its year"


def test_one_row_per_account_and_expanding_shows_every_grant():
    shut = _render("committed")
    acme = _acct(shut, "Acme")
    assert "₹550" in acme and "2 grants" in acme and "_shToggle('ACC-Acme')" in acme
    assert "go('grant','G1')" not in shut, "collapsed: the grants are not drawn"
    open_ = _render("committed", pre=EXPAND + WITH_HIST)
    g1 = _kid(open_, "G1")
    assert "₹111" in g1 and "₹500" in g1 and "go('grant','G1')" in g1 and 'data-id="G1" data-f="status"' in g1
    old = _kid(open_, "Old Labs")
    assert 'class="gkid click ghist"' in open_ and "go('grant','H1')" in old and "data-f=" not in old, "history is read-only"
    assert "↻" in _kid(open_, "G7"), "a renewal is marked against the grant it continues"
    assert "1 earlier" in _acct(open_, "Acme")


def test_giving_till_date_on_the_account_and_committed_to_date_on_a_grant():
    html = _render("committed", pre=EXPAND + WITH_HIST)
    assert "₹900" in _acct(html, "Acme")
    assert "₹611" in _kid(html, "G1"), "committed to the grant up to the viewed year (111 + 500)"
    assert "₹600" in _kid(html, "Old Labs")
    assert "none yet" in _render("pipeline", pre=WITH_HIST)


def test_giving_till_date_falls_back_to_grant_money_when_no_gifts_are_recorded():
    html = _render("pipeline", pre=WITH_HIST)
    gamma = _acct(html, "Gamma")
    assert "₹70" in gamma and ">grants</span>" in gamma, "no gifts entered: its won grants up to the viewed year"
    assert ">grants</span>" not in _acct(_render("committed", pre=WITH_HIST), "Acme"), "gifts win when there are any"


def test_a_chase_shows_the_accounts_grants_in_other_stages():
    """A donor being chased may already be giving: its live grants elsewhere are counted on the row
    and shown in full colour when it opens, apart from old and ended ones."""
    html = _render("pipeline", pre=EXPAND + WITH_HIST)
    gamma = _acct(html, "Gamma")
    assert "1 other stage" in gamma and "also " not in gamma
    gx = _kid(html, "Earlier")
    assert "go('grant','GX')" in gx and 'class="opacity-70"' not in gx
    assert '<tr class="gkid click ghist"' not in html.split("Earlier")[0][-400:], "a live grant is not greyed"
    old = _kid(_render("committed", pre=EXPAND + WITH_HIST), "Old Labs")
    assert 'class="opacity-70"' in old, "an ended grant stays grey"


def test_renewals_hold_the_grants_still_to_renew_and_donors_due():
    """Renewals: a grant ending this year at Renewal required (rose: inside six months), and a donor
    who gave last year but not yet this year. The asks that renew a grant are in Pipeline."""
    html = _render("renewals", pre=EXPAND + WITH_HIST)
    zeta = _acct(html, "Zeta")
    assert "Renewal required" in zeta and "bg-rose-100" in zeta and "₹70" in zeta, "ends this year: this year's money is at stake"
    assert "go('grant','Z1')" in zeta, "one grant: the row opens it"
    ravi = _acct(html, "Ravi")
    assert "Due to renew" in ravi and "₹40" in ravi and "₹55" in ravi, "what they gave, and what is expected"
    for gone in ("Epsilon", "Gamma", "Eta", "Gita", "Lata", "Kappa"):
        assert f">{gone}</a>" not in html, gone
    assert _tile(html, "Renewals")[0] == "₹125", "Up for renewal: Zeta 70 + the 55 expected of Ravi"


def test_a_renewal_shows_the_grants_own_status_and_its_renewal_apart():
    """Akshay, 22 Dec 2026: Renewal is a field of its own, not the grant's status."""
    data = json.loads(json.dumps(DATA))
    E = data["pipeline"]["AF India"]
    ren = lambda **k: dict(E0, account="Iota", account_id="ACC-Iota", grant_code="", **k)  # noqa: E731
    E0 = E["renewals"][0]
    E["renewals"] = [ren(grant_id="I1", grant_name="Iota one", status="Signed"),
                     ren(grant_id="I2", grant_name="Iota two", status="Grant Complete / Ended")]
    html = _render_src("renewals", data, pre="window._shExp={'ACC-Iota':1};" + WITH_HIST)
    heads = _sheet(html)[0]
    cell = lambda row, h: re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[heads.index(h)]  # noqa: E731
    one, two, acct = _kid(html, "Iota one"), _kid(html, "Iota two"), _acct(html, "Iota")
    assert ">Signed<" in cell(one, "Grant stage") and "Ended" in cell(two, "Grant stage")
    for row in (one, two):
        assert ">Renewal required<" in cell(row, "Renewal stage") and "_crOpen" in cell(row, "Renewal stage")
    assert "go('grant','I1')" in one, "the row opens the grant it names"
    assert ">Signed<" in cell(acct, "Grant stage") and "2 renewal required" in cell(acct, "Renewal stage")


def test_a_started_renewal_stays_on_the_tab_with_its_link_and_stage():
    """Akshay, 22 Dec 2026: grants whose renewal had started vanished from Renewals; keep them there."""
    data = json.loads(json.dumps(DATA))
    E = data["pipeline"]["AF India"]
    E0 = E["renewals"][0]
    on = dict(state="started", renewal_id="N1", renewal_name="Next one", renewal_status="In conversation")
    E["renewals"] = [dict(E0, **on),
                     dict(E0, account="Iota", account_id="ACC-Iota", grant_id="I1", grant_name="Iota one"),
                     dict(E0, account="Iota", account_id="ACC-Iota", grant_id="I2", grant_name="Iota two", **on)]
    html = _render_src("renewals", data, pre="window._shExp={'ACC-Iota':1};" + WITH_HIST)
    zeta = _acct(html, "Zeta")
    assert ">Renewal grant created<" in zeta and 'href="#grant/N1"' in zeta and "· In conversation<" in zeta
    assert ">Signed<" in zeta, "the grant's own status is a column of its own"
    assert "1 renewal required · 1 started" in _acct(html, "Iota")
    big, sub = _tile(html, "Renewals")[:2]
    assert big == "₹265", "three grants at 70 and the 55 expected of Ravi: started ones count until won"
    assert "2 started" in sub


def test_the_cultivation_tile_shows_its_weighted_money():
    """Renewals under way start In conversation, so their weighted money left the Pipeline tile."""
    data = json.loads(json.dumps(DATA))
    for g in data["pipeline"]["AF India"]["grants"]:
        g["w"] = 21 if g["status"] == "In conversation" else 0
    assert "₹21 weighted" in _render_src("cultivation", data)
    assert "weighted · in conversation" not in _render("cultivation")


def test_a_person_whose_grant_ends_reads_due_to_renew_like_a_donor_with_no_grant():
    """One label for individuals (Akshay, 22 Dec 2026); Not started stays for organisations."""
    data = json.loads(json.dumps(DATA))
    for b in data["pipeline"]["AF India"]["renewals"]:
        b["type"] = "Individual"
    zeta = _acct(_render_src("renewals", data, pre=EXPAND + WITH_HIST), "Zeta")
    assert "Due to renew" in zeta and "Not started" not in zeta and "bg-rose-100" not in zeta


def test_gifts_and_people_are_account_rows():
    html = _render("committed")
    assert "Gave · no grant" in _acct(html, "Example Fund") and "go('donor','ACC-DAF')" in _acct(html, "Example Fund")
    assert _acct(html, "Gita")
    pat = [r for r in _sheet(html)[1] if "ACC-P1" in r]
    assert len(pat) == 1 and "G8" in pat[0], "an individual whose money is a grant shows by the grant only"


def test_all_stages_stacks_one_table_per_lane():
    html = _render("all")
    assert len(_tables(html)) == 6
    labels = re.findall(r'<tr class="glane"><td[^>]*>([^<·]*)', html)
    assert [x.strip() for x in labels] == ["Committed", "Renewals", "Pipeline", "Cultivation", "Prospecting", "Lapsed"]


def test_an_account_with_one_grant_edits_it_on_its_own_row():
    eta = _acct(_render("pipeline"), "Eta")
    for f in ("status", "decision_date", "fc_nfc", "fy27_amount"):
        assert f'data-id="G10" data-f="{f}"' in eta, f
    assert "go('grant','G10')" in eta, "nothing to expand: the row opens the grant"
    ep = _acct(_render("pipeline"), "Epsilon")
    for f in ("status", "fc_nfc", "fy27_amount"):
        assert f'data-id="G6" data-f="{f}"' in ep, f
    gamma = _acct(_render("pipeline"), "Gamma")
    assert "data-f=" not in gamma and "2 grants" in gamma, "two asks: totals, edited on the grant rows"
    assert 'data-id="G3" data-f="decision_date"' in _kid(_render("pipeline", pre=EXPAND), "G3")
    assert 'data-f="decision_date"' not in _render("committed")


@pytest.mark.parametrize("tab", LANES)
def test_the_sheet_draws_values_not_controls(tab):
    """A cell is text until clicked; one editor is created on click (_shOpen), never at render time."""
    html = _render(tab, pre=EXPAND + WITH_HIST)
    body = html[html.index('class="modern no-sort gsheet"'):]
    assert "<select" not in body and 'type="date"' not in body and 'type="number"' not in body


def test_stage_reads_as_a_pill_coloured_by_lane():
    html = _render("all")
    assert "bg-emerald-100" in _acct(html, "Acme") and ">Signed<" in _acct(html, "Acme")
    gamma = _acct(html, "Gamma")
    assert "bg-teal-100" in gamma and ">Final stages of approval<" in gamma and "+1" in gamma


def test_status_is_the_worst_health_then_its_flags_red_first():
    html = _render("committed", pre=EXPAND)
    heads = _sheet(html)[0]
    cell = lambda row: re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[heads.index("Status")]  # noqa: E731
    acme = cell(_acct(html, "Acme"))
    assert ">Red<" in acme and "bg-rose-100" in acme, "the worst of its grants"
    assert acme.index("Q1 overdue") < acme.index("No MoU"), "red flags before amber"
    assert ">Green<" in cell(_acct(html, "Beta"))
    assert ">Red<" in cell(_kid(html, "G1")) and cell(_kid(html, "G7")) == "", "a grant with no rating shows none"


def test_cultivation_row_shows_every_lead_field_in_its_own_cell():
    html = _render("prospecting", pre=WITH_HIST)
    heads = _sheet(html)[0]
    row = _acct(html, "Delta")
    cells = [re.sub(r"<[^>]+>", " ", c) for c in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
    cell = dict(zip(heads, cells))
    assert "Ravi Test (board)" in cell["Introduced by"]
    assert "TM-1" in cell["Next step owner"] or cell["Next step owner"].strip()
    assert cell["Priority"].strip() == "H" and "Warm intro" in cell["Priority reason"]
    assert "Send the concept note" in cell["Next step"] and "Jan" in cell["Next step"], "with its due date"
    assert "17d" in cell["Days since"] and "Dec" in row.split("17d")[0][-200:], "the date is in the hover"
    assert "STEM, girls" in cell["Funder interests"]
    assert "Sample Trustee" in cell["Board POC"]
    assert "Aug" in cell["In stage since"] and "120d" in cell["In stage since"]
    assert 'data-f="status"' in row
    for f in ("introduced_by", "fr_poc", "board_poc", "task", "priority", "priority_reason", "funder_interests"):
        assert f'data-acc="ACC-Delta" data-f="{f}"' in row, f"the account's {f} is click-to-edit"
    assert 'data-f="grant_type"' in row
    assert "text-amber-700" in row.split("120d")[0][-60:], "over 90 days in stage reads amber"


def test_the_account_column_stays_put_when_the_sheet_scrolls_sideways():
    assert 'data-freeze="2"' in _render("committed"), "Account and Stage"
    assert 'data-freeze="3"' in _render("committed", sel=True), "the checkbox, the account and its stage"


def test_the_select_column_only_appears_in_select_mode():
    assert 'type="checkbox"' not in _render("committed")
    assert 'type="checkbox"' in _render("committed", sel=True)
    assert "_gtoggleMany('G1,G7'" in _render("committed", sel=True), "an account row selects all its grants"


def test_four_pills_show_and_the_rest_wait_behind_more():
    html = _render("committed")
    for f in ("fr_poc", "status", "grant_type", "cost_centre"):
        assert f'pill-{f}"' in html
    assert 'pill-ops_poc"' not in html and "More filters" in html


def test_lapsed_holds_grants_that_did_not_renew_and_donors_who_missed_a_year():
    html = _render("lapsed", pre=EXPAND + WITH_HIST)
    kappa = _acct(html, "Kappa")
    assert "Did not renew" in kappa and "₹80" in kappa and "Mar" in kappa
    lata = _acct(html, "Lata")
    assert "Lapsed" in lata and "₹12" in lata
    assert ">Old<" not in html, "no gift in three years: off the page"
    assert ">Old<" not in _render("pipeline") and ">Old<" not in _render("renewals")
    assert "Show " not in _render("pipeline"), "the old lapsed toggle is gone"
    assert re.search(r"Lapsed</div><div class=\"num[^>]*>2 donors<", html)


def test_the_status_line_drops_zero_counts_and_the_old_caption():
    html = _render("committed")
    assert "0 red" not in html and "not that a donor is unhappy" not in html
    assert "document missing" in html and "report overdue" in html and "other issue" in html
    assert "need attention" not in html


def test_pipeline_holds_every_ask_new_or_renewing():
    pipe = _render("pipeline")
    assert ">Gamma<" in pipe and ">Eta<" in pipe, "new asks"
    assert ">Sent<" in _acct(pipe, "Epsilon"), "a renewal ask sits in the lane of its own status"
    assert ">Neha<" not in pipe, "a person with no grant has no ask"
    for other in ("Zeta", "Ravi", "Delta", "Theta"):
        assert f">{other}<" not in pipe, other
    assert ">Theta<" in _render("cultivation") and ">Delta<" not in _render("cultivation")


def test_lane_rule_drops_ended_grants_with_no_money_this_year():
    js = (_STUBS + preview_js("var _GF_FALLBACK=", "function _gfBucket(") + "\n" + (MODS / "giving_sheet.js").read_text() + "\n" + (MODS / "person_stage.js").read_text() + "\n" + (MODS / "giving_widths.js").read_text() + "\n" + (MODS / "table_sort.js").read_text() + "\n" + (MODS / "cultivation_split.js").read_text() + "\n" + (MODS / "committed_renewal.js").read_text() + "\n" + (MODS / "giving_status.js").read_text() + "\n" + (MODS / "giving_edit.js").read_text() + "\n" + (MODS / "issues.js").read_text() + "\n" + (MODS / "cultivation.js").read_text()
          + "\nprocess.stdout.write(JSON.stringify([_shLane({status:'Grant Complete / Ended',amount:0}),"
          + "_shLane({status:'Grant Complete / Ended',amount:5}),_shLane({status:'Rejected'}),_shLane({status:'Sent'}),"
          + "_shLane({status:'Sent',renews_grant_id:'G-OLD'}),_shLane({status:'In conversation',renews_grant_id:'G-OLD',mirror:'1'})]));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["", "committed", "", "pipeline", "pipeline", ""], \
        "a renewal ask on the AF USA mirror is in no lane"


@pytest.mark.parametrize("tab,tile", [("committed", "Committed"), ("pipeline", "Pipeline")])
def test_a_tile_and_its_lane_total_agree(tab, tile):
    """The tile and the lane's total row add up the same rows: every grant once, a donor's
    gifts only where the donor holds no grant in that lane."""
    html = _render(tab)
    big = re.search(tile + r'</div><div class="num[^>]*>([^<]*)<', html).group(1)
    lane = _sheet(html)[2][0]
    if tab == "committed":
        assert big == re.findall(r'<td class="text-right num gcur">([^<]*)</td>', lane)[0]
    else:
        raw = re.search(r"raw (₹\d+)", html).group(1)
        assert raw == re.findall(r'<td class="text-right num gcur">([^<]*)</td>', lane)[0]


def test_a_grant_rows_hover_says_what_it_has_utilised():
    """Giving's Utilised is the grant page's (budget_utilisation.utilised): the pull's actuals,
    or the hand-entered figure for a grant the pull does not carry. It rides the grant's hover."""
    data = json.loads(json.dumps(DATA))
    gs = data["pipeline"]["AF India"]["grants"]
    gs[0].update(utilised_source="budget_app", utilised_pct=40, utilised_year=27, utilised_through="2026-10")
    gs[6].update(utilised_source="hand", utilised_pct=75, utilised_year=27, utilised_through="2026-11-30")
    html = _render_src("committed", data, pre=EXPAND)
    assert "Utilised 40% of FY27 funds available (actuals through Oct 2026, Budget app)" in _kid(html, "G1")
    assert "Utilised 75% of FY27 funds available (as of 2026-11-30, entered by hand)" in _kid(html, "G7")
    assert "Utilised" not in _render("committed", pre=EXPAND)        # no figure, no line


def test_individuals_sit_in_one_open_group_at_the_end_with_their_sums():
    html = _render("committed")
    t = re.findall(r"<table.*?</table>", html, re.S)[0]
    assert t.count("gindgrp") == 1 and ">Individuals<" in t
    grp = t[t.index("gindgrp"):]
    assert ">Gita</a>" in grp, "open by default: the people follow the group row"
    assert ">Gita</a>" not in t[:t.index("gindgrp")] and ">Acme</a>" not in grp, "organisations first, people after"
    head = grp.split("</tr>")[0]
    assert "<b>₹" in head, "the group row carries the people's sums"
    shut = _render("committed", pre="window._shIndShut={committed:1};")
    s = re.findall(r"<table.*?</table>", shut, re.S)[0]
    assert ">Individuals<" in s and ">Gita</a>" not in s, "a click on the group hides them"


def _with_people_holding_grants() -> dict:
    """DATA plus one person in every stage whose money is a grant (Asha …), as getPipeline sends it:
    `type` is the ACCOUNT's, `grant_type` the grant's own, which can say Foundation for a person."""
    data = json.loads(json.dumps(DATA))
    E = data["pipeline"]["AF India"]
    for gid, status, amt in (("P-CMT", "Approved", 31), ("P-PIPE", "Sent", 32), ("P-REN", "Final stages of approval", 33),
                             ("P-CULT", "In conversation", 34), ("P-LEAD", "Qualified lead", 0), ("P-OUT", "Outreach made", 0)):
        E["grants"].append(dict(G(id=gid, status=status, acct="Asha " + gid, amt=amt), type="Individual", issues=[],
                                grant_type="Foundation" if gid == "P-PIPE" else "Individual"))
    for key, gid in (("renewals", "P-END"), ("lapsed", "P-LAP")):
        E[key].append(dict(E[key][0], grant_id=gid, grant_name=gid, account="Asha " + gid,
                           account_id="ACC-Asha " + gid, type="Individual", grant_type="Individual"))
    return data


@pytest.mark.parametrize("tab,people,orgs", [
    ("committed", ["P-CMT"], ["Acme", "Beta", "Example Fund"]),
    ("pipeline", ["P-PIPE", "P-REN"], ["Gamma", "Eta", "Epsilon"]),
    ("renewals", ["P-END"], ["Zeta"]),
    ("cultivation", ["P-CULT"], ["Theta"]),
    ("prospecting", ["P-LEAD", "P-OUT"], ["Delta"]),
    ("lapsed", ["P-LAP"], ["Kappa"])])
def test_a_person_with_a_grant_sits_in_the_individuals_group(tab, people, orgs):
    """The account's type decides, on every stage: a person whose money is a grant was drawn among
    the organisations, because only gift rows counted as people (22 Dec 2026)."""
    data = _with_people_holding_grants()
    t = _tables(_render_src(tab, data))[0]
    top, _, grp = t.partition("gindgrp")
    for p in people:
        assert f">Asha {p}</a>" in grp and f">Asha {p}</a>" not in top, p
    for o in orgs:
        assert f">{o}</a>" in top and f">{o}</a>" not in grp, o
    shut = _tables(_render_src(tab, data, pre=f"window._shIndShut={{{tab}:1}};"))[0]
    assert ">Individuals<" in shut and ">Asha " not in shut, "folded away with the group"


def test_prospectings_two_headings_count_the_organisations():
    """The person is a lead too, but the headings are the organisations' and the group comes last."""
    data = _with_people_holding_grants()
    data["pipeline"]["AF India"]["grants"].append(dict(G(id="G12", status="Outreach made", acct="Iota", amt=0), issues=[]))
    t = _tables(_render_src("prospecting", data))[0]
    heads = re.findall(r'<tr class="gcultgrp">.*?</tr>', t)
    assert [re.sub("<[^>]*>", "", x) for x in heads] == ["Reached out · 1", "Qualified leads, no outreach yet · 1"]
    assert t.index("gindgrp") > t.rindex("gcultgrp")


def _tile(html: str, name: str) -> tuple[str, str]:
    return re.search(name + r'(?: due for&nbsp;\w+)?</div><div class="num[^>]*>([^<]*)</div><div[^>]*>([^<]*)<', html).groups()


def _tiles(html: str) -> list[tuple[str, str, str]]:
    """(key, classes, label) of every stage tile, in the order drawn."""
    return re.findall(r"""<button onclick="_dshSetTab\('(\w+)'\)"[^>]* class="([^"]*)"><div[^>]*>([^<]*)</div>""", html)


def test_the_renewals_tile_comes_last_in_its_own_colour():
    """Akshay, 22 Dec 2026: after All stages, in a different colour, selected or not."""
    off, on = _tiles(_render("committed")), _tiles(_render("renewals"))
    order = ["prospecting", "cultivation", "pipeline", "committed", "lapsed", "all", "renewals"]
    assert [t[0] for t in off] == [t[0] for t in on] == order
    assert "bg-violet-50" in off[-1][1] and "bg-violet-700 text-white" in on[-1][1]
    assert not any("violet" in t[1] for t in off[:-1] + on[:-1]), "only Renewals"
    assert "bg-teal-700" in off[3][1], "a selected stage stays teal"


@pytest.mark.parametrize("ent,back,year", [("AF India", 0, "FY28"), ("AF India", 1, "FY27"), ("AF India", -1, "FY29"),
                                           ("AF USA", 0, "CY27"), ("AF USA", 1, "CY26"), ("AF USA", -1, "CY28")])
def test_the_renewals_tile_names_the_year_after_the_viewed_one(ent, back, year):
    """Akshay, 22 Dec 2026: "Renewals due for FY28", and CY27 on AF USA, on the FY27 / 2026 view. A
    grant that ends in the viewed year is renewed for the next one."""
    data = {**DATA, "pipeline": {ent: DATA["pipeline"]["AF India"]}}
    clock = "var _D=Date;Date=function(a){return arguments.length?new _D(a):new _D(2026,11,22);};Date.now=_D.now;Date.parse=_D.parse;"
    html = _render_src("committed", data, pre=f"{clock}CUR_ENT={json.dumps(ent)};window.CUR_DSH_BACK={back};")
    assert _tiles(html)[-1][2] == f"Renewals due for&nbsp;{year}"


def test_tiles_count_a_person_with_a_grant_as_a_person():
    """N people on a tile = the people in that stage's group, each once; the money does not move."""
    data = _with_people_holding_grants()
    html = _render_src("all", data)
    assert "3 orgs · 3 people" in _tile(html, "Committed")[1], "Acme, Beta, Example Fund; Pat, Gita, Asha"
    assert "3 orgs · 2 people" in _tile(html, "Pipeline")[1]
    assert _tile(html, "Renewals")[1] == "1 orgs · 2 people", "Zeta; Ravi and Asha"
    assert "2 people" in _tile(html, "Lapsed")[1], "Lata and Asha"
    for t in _tables(html):
        lane = re.search(r'data-lane="(\w+)"', t).group(1)
        n = int(re.search(r'gindgrp.*?<div class="gsub">(\d+) (?:person|people)', t, re.S).group(1))
        if lane not in ("cultivation", "prospecting"):       # those two tiles count accounts
            assert re.search(rf"\b{n} (person|people)", _tile(html, lane.capitalize())[1]), lane
    as_orgs = json.loads(json.dumps(data))                    # the same rows, typed as organisations
    for k in ("grants", "renewals", "lapsed"):
        for g in as_orgs["pipeline"]["AF India"][k]:
            g["type"] = "Corporate"
    was = _render_src("all", as_orgs)
    for name in ("Pipeline", "Renewals", "Committed"):
        assert _tile(html, name)[0] == _tile(was, name)[0], name
    total = lambda h: re.findall(r'<tr class="gtotal">.*?</tr>', h)  # noqa: E731
    assert total(html) == total(was), "each stage's Total row is the same"


def test_the_location_filter_narrows_a_persons_grant_too():
    data = _with_people_holding_grants()
    data["pipeline"]["AF India"]["individuals"] += [
        {"account_id": "ACC-Asha P-CMT", "account_name": "Asha P-CMT", "cur_fy": 0, "prev_fy": 0, "total": 0, "count": 0,
         "last_date": "", "type": "Individual", "grant_type": "Individual", "grant_cur": 31, "loc_key": "Pune"}]
    here = _render_src("committed", data, pre="window.CUR_DSH_LOC='Pune';")
    away = _render_src("committed", data, pre="window.CUR_DSH_LOC='Delhi';")
    assert ">Asha P-CMT</a>" in here and ">Asha P-CMT</a>" not in away
    assert ">Acme</a>" in away, "organisations are not narrowed by where individuals live"


def test_pipeline_shows_each_ask_weighted_by_its_stage():
    data = json.loads(json.dumps(DATA))
    for g in data["pipeline"]["AF India"]["grants"]:
        if g["grant_id"] == "G3":
            g["w"] = 180
    html = _render_src("pipeline", data, pre=EXPAND)
    heads = _sheet(html)[0]
    cell = lambda row: re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[heads.index("Weighted")]  # noqa: E731
    assert "₹180" in cell(_kid(html, "G3")) and "₹180" in cell(_acct(html, "Gamma"))


def test_the_next_move_shows_the_crms_colour_and_the_summarys_words():
    """next_move.py picks the move and its colour; the cell shows the AI's wording when it worded
    that move, and offers "+ Task" only when no open task is on the account."""
    hist = json.loads(json.dumps(HIST))
    acme = hist["accounts"]["ACC-Acme"]
    acme["move"] = {"code": "report_overdue", "level": "red", "line": "Report overdue since 1 Dec 2026: send it.",
                    "text": "Send the half-year report Asha Example asked for.", "ai": True, "due": "2026-12-01"}
    acme["next_step"] = None
    acme["summary"] = "A steady funder; the half-year report is late."
    html = _render("committed", pre="window._HIST=" + json.dumps(hist) + ";")
    heads = _sheet(html)[0]
    cell = lambda row, h: re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)[heads.index(h)]  # noqa: E731
    mv = cell(_acct(html, "Acme"), "Next move")
    assert "bg-rose-500" in mv and "Asha Example asked for" in mv, "red dot, the AI's words"
    assert "The CRM\u2019s read: Report overdue" in mv, "the CRM's own line on hover"
    assert "_gmTask('ACC-Acme')" in mv, "no open task: offer to make one"
    acme["next_step"] = {"task_id": "T1", "title": "Send it", "deadline": "", "assignee": ""}
    html = _render("committed", pre="window._HIST=" + json.dumps(hist) + ";")
    assert "_gmTask(" not in cell(_acct(html, "Acme"), "Next move"), "a task already covers it"
    html = _render("cultivation", pre=WITH_HIST)
    assert "Donor summary" in _sheet(html)[0]


def test_an_af_usa_mirror_grant_is_marked_on_the_sheet():
    data = json.loads(json.dumps(DATA))
    for g in data["pipeline"]["AF India"]["grants"]:
        if g.get("account_id") == "ACC-Acme":
            g["mirror"] = "1"
    html = _render_src("committed", data, pre=EXPAND + WITH_HIST)
    acme = _acct(html, "Acme")
    assert "AF USA mirror</span>" in acme and "left out of Renewals" in acme
    assert "AF USA mirror</span>" not in _acct(html, "Beta")
