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
        G(id="G6", status="Renewal due", acct="Epsilon", amt=400),
        G(id="G7", status="Signed", acct="Acme", amt=50),
        G(id="G8", status="Signed", acct="Pat", amt=90),          # an individual's own grant
    ],
    "individuals": [
        {"account_id": "ACC-P1", "account_name": "Pat", "fr_poc": "TM-1", "cur_fy": 10, "prev_fy": 5,
         "last_date": "2026-06-01", "total": 15, "count": 2, "target_amount": 20, "ask_due": True,
         "type": "Individual", "grant_type": "Individual"},
        {"account_id": "ACC-P2", "account_name": "Old", "fr_poc": "TM-1", "cur_fy": 0, "prev_fy": 0,
         "last_date": "2011-01-01", "total": 9, "count": 1, "target_amount": 30, "ask_due": True,
         "type": "Individual", "grant_type": "Individual"},
        {"account_id": "ACC-P3", "account_name": "Gita", "fr_poc": "TM-1", "cur_fy": 25, "prev_fy": 0,
         "last_date": "2026-08-01", "total": 25, "count": 1, "type": "Individual", "grant_type": "Individual"},
    ],
    "institutions": [{"account_id": "ACC-DAF", "account_name": "Example Fund", "grant_type": "Foundation",
                      "fr_poc": "TM-1", "cur_fy": 60, "prev_fy": 40, "cur_fy_count": 1, "last_date": "2026-07-01"}]}},
    "counts": {"ACC-Acme": 4}}
DATA["pipeline"]["AF India"]["individuals"][0]["grant_cur"] = 90      # Pat's money IS grant G8
DATA["pipeline"]["AF India"]["grants"][7]["account_id"] = "ACC-P1"


def _render(tab: str, sel: bool = False, lapsed: bool = False) -> str:
    js = (_STUBS + preview_js("var _GF_FALLBACK=", "function _gfBucket(",
                              "function _fyLabel(", "function _grpByAcct(", "function _nAccts(",
                              "function _dshSel(", "function _dshActive(", "function _dshTokens(",
                              "function _dshMatch(")
          + "\n" + (MODS / "giving_view.js").read_text() + "\n" + (MODS / "giving_sheet.js").read_text()
          + f"\nCUR_DTAB={json.dumps(tab)};window.CUR_GSEL={json.dumps(sel)};window.CUR_DSH_LAPSED={json.dumps(lapsed)};"
          + f"_dashView({json.dumps(DATA)});process.stdout.write(JSON.stringify(_OUT));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _sheet(html: str):
    t = html[html.index('<table class="modern no-sort gsheet"><thead>'):]
    t = t[:t.index("</table>")]
    heads = re.findall(r"<th[ >](?:(?!</th>).)*</th>", t.split("</thead>")[0])
    labels = [re.sub(r"<[^>]+>", "", h).strip() for h in heads]
    rows = re.findall(r'<tr class="click"(.*?)</tr>', t, re.S)
    lanes = re.findall(r'<tr class="glane">(.*?)</tr>', t, re.S)
    spans = [int(x) for x in re.findall(r'<td colspan="(\d+)" id="bc_', t)]
    return labels, rows, lanes, spans


def _cells(lane_row: str) -> int:
    return sum(int(c or 1) for c in re.findall(r'<td(?: colspan="(\d+)")?[ >]', lane_row))


@pytest.mark.parametrize("tab,sel", [(t, s) for t in ("committed", "pipeline", "cultivation", "all") for s in (False, True)])
def test_every_row_has_as_many_cells_as_the_header(tab, sel):
    labels, rows, lanes, spans = _sheet(_render(tab, sel))
    assert rows, f"{tab}: no rows rendered"
    for r in rows:
        assert len(re.findall(r"<td[ >]", r)) == len(labels), (tab, sel, labels)
    for ln in lanes:
        assert _cells(ln) == len(labels), (tab, sel, "lane total row")
    assert spans and all(s + 1 == len(labels) for s in spans), "the ▸ drawer row must span the rest"


def test_every_stage_has_three_years_and_open_asks_add_likelihood():
    for tab in ("committed", "pipeline", "cultivation", "all"):
        labels = [x for x in _sheet(_render(tab))[0] if x]
        assert labels[:6] == ["Account", "Grant", "Type", "FC", "POC", "Stage"], tab
        assert all(re.fullmatch(r"FY\d\d", y) for y in labels[6:9]), labels
        assert labels[9:] == ([] if tab == "committed" else ["Likely", "Decision"]), tab


def test_one_row_per_grant_with_the_year_before_and_after():
    labels, rows, lanes, _ = _sheet(_render("committed"))
    g1 = [r for r in rows if ">G1<" in r][0]
    assert "₹111" in g1 and "₹500" in g1 and "₹777" in g1
    acme = [r for r in rows if "ACC-Acme" in r]
    assert len(acme) == 2 and acme[0].count(">Acme<") == 1 and "〃" in acme[1]   # name once per account


def test_gifts_and_people_are_rows_in_the_committed_lane():
    rows = _sheet(_render("committed"))[1]
    assert any(">Example Fund<" in r and "Gave · no grant" in r for r in rows)
    assert any(">Gita<" in r for r in rows)
    pat = [r for r in rows if "ACC-P1" in r]
    assert len(pat) == 1 and ">G8<" in pat[0], "an individual whose money is a grant shows by the grant only"


def test_all_stages_is_one_sheet_with_a_total_row_per_lane():
    labels, rows, lanes, _ = _sheet(_render("all"))
    assert [re.sub(r"<[^>]+>", "", ln).split(" · ")[0] for ln in lanes] == ["Committed", "Pipeline", "Cultivation"]
    assert "₹500" not in lanes[1]
    assert ">Delta<" in "".join(rows) and ">Epsilon<" in "".join(rows) and ">G1<" in "".join(rows)


def test_stage_and_amounts_are_editable_in_place():
    rows = _sheet(_render("pipeline"))[1]
    g3 = [r for r in rows if ">G3<" in r][0]
    for f in ("status", "likelihood", "decision_date", "fc_nfc", "fy27_amount"):
        assert f'data-id="G3" data-f="{f}"' in g3, f
    cmt = [r for r in _sheet(_render("committed"))[1] if ">G1<" in r][0]
    assert 'data-f="likelihood"' not in cmt, "likelihood is for open asks"


@pytest.mark.parametrize("tab", ["committed", "pipeline", "cultivation", "all"])
def test_the_sheet_draws_values_not_controls(tab):
    """A cell is text until clicked; the first version drew ~480 live dropdowns and date boxes
    on All stages. One editor is created on click (_shOpen), never at render time."""
    html = _render(tab)
    body = html[html.index('class="modern no-sort gsheet"'):]
    assert "<select" not in body and 'type="date"' not in body and 'type="number"' not in body


def test_stage_reads_as_a_pill_coloured_by_lane():
    html = _render("all")
    g1 = [r for r in _sheet(html)[1] if ">G1<" in r][0]
    g3 = [r for r in _sheet(html)[1] if ">G3<" in r][0]
    assert "bg-emerald-100" in g1 and ">Signed<" in g1
    assert "bg-teal-100" in g3 and ">Sent<" in g3


def test_a_grant_row_opens_its_own_drawer_and_a_gift_row_the_donor_history():
    rows = _sheet(_render("committed"))[1]
    assert "_shDrawer('sh_committed_" in [r for r in rows if ">G1<" in r][0]
    gift = [r for r in rows if "Example Fund" in r][0]
    assert "_dshExpand(" in gift and "_shDrawer(" not in gift


def _drawer(gid: str, payload: dict) -> str:
    js = (_STUBS + preview_js("var _GF_FALLBACK=", "function _gfBucket(", "function _fyLabel(", "function _grpByAcct(")
          + "\nfunction gnum(v){return +v||0;}\nfunction _dshYearNum(){return 27;}\n"
          + (MODS / "giving_view.js").read_text() + "\n" + (MODS / "giving_sheet.js").read_text()
          + f"\nwindow._dashData={json.dumps(DATA)};window._shCur='INR';"
          + f"process.stdout.write(JSON.stringify(_shDrawerHtml(_shGrant({json.dumps(gid)}),{json.dumps(payload)},'ACC-Acme')));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_grant_drawer_is_about_one_grant():
    """Each issue once with its reason, every year of the grant's money (not only the sheet's
    three), and the sibling grants named in one line, not listed again as a table."""
    payload = {"totals_by_currency": [{"currency": "INR", "amount": 900}],
               "grants": [{"grant_id": "G1", "grant_name": "Example Programme", "entity": "AF India",
                           "fy24_amount": 40, "fy26_amount": 111, "fy27_amount": 500, "fy27_carry": 25, "fy28_amount": 777},
                          {"grant_id": "G7", "grant_code": "G7", "entity": "AF India", "status": "Signed"},
                          {"grant_id": "G9", "grant_code": "G9", "entity": "AF India", "status": "Grant Complete / Ended"}]}
    html = _drawer("G1", payload)
    assert "Example Programme" in html and "go('grant','G1')" in html
    assert html.count("No MoU") == 1 and html.count("Q1 overdue") == 1
    assert "FY24" in html and "₹40" in html and "₹525" in html, "every year, budgeted + carry"
    assert "1 other grant on this sheet (G7)" in html and "1 ended" in html and "lifetime ₹900" in html
    assert "<table" not in html and "Open account" in html
    assert "No MoU." not in html, "the health sentence rewords the flags; the drawer shows them once"
def test_the_select_column_only_appears_in_select_mode():
    assert 'type="checkbox"' not in _render("committed")
    assert 'type="checkbox"' in _render("committed", sel=True)


def test_four_pills_show_and_the_rest_wait_behind_more():
    html = _render("committed")
    for f in ("fr_poc", "status", "grant_type", "cost_centre"):
        assert f'pill-{f}"' in html
    assert 'pill-ops_poc"' not in html and "More filters" in html


def test_lapsed_renewals_leave_the_list_and_the_tile_together():
    shown = _render("pipeline")
    assert ">Old<" not in shown and "Show 1 lapsed" in shown and "1 renewal" in shown and "1 renewals" not in shown
    every = _render("pipeline", lapsed=True)
    assert ">Old<" in every and "2 renewals" in every


def test_the_status_line_drops_zero_counts_and_the_old_caption():
    html = _render("committed")
    assert "0 red" not in html and "not that a donor is unhappy" not in html
    assert "need attention" in html


def test_renewal_due_sits_in_the_pipeline_lane_and_is_counted_on_the_tile():
    pipe = _render("pipeline")
    assert ">Epsilon<" in pipe and "(1 renewal due)" in pipe
    assert ">Epsilon<" not in _render("cultivation") and ">Epsilon<" not in _render("committed")


def test_lane_rule_drops_ended_grants_with_no_money_this_year():
    js = (_STUBS + preview_js("var _GF_FALLBACK=", "function _gfBucket(") + "\n" + (MODS / "giving_sheet.js").read_text()
          + "\nprocess.stdout.write(JSON.stringify([_shLane({status:'Grant Complete / Ended',amount:0}),"
          + "_shLane({status:'Grant Complete / Ended',amount:5}),_shLane({status:'Rejected'}),_shLane({status:'Sent'})]));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout) == ["", "committed", "", "pipeline"]


@pytest.mark.parametrize("tab,tile", [("committed", "Committed"), ("pipeline", "Pipeline")])
def test_a_tile_and_its_lane_total_agree(tab, tile):
    """The tile and the lane's total row add up the same rows: every grant once, a donor's
    gifts only where the donor holds no grant in that lane."""
    html = _render(tab)
    big = re.search(tile + r'</div><div class="num text-xl font-semibold mt-0.5">([^<]*)<', html).group(1)
    lane = _sheet(html)[2][0]
    if tab == "committed":
        assert big == re.findall(r'<td class="text-right num gcur">([^<]*)</td>', lane)[0]
    else:
        raw = re.search(r"raw (₹\d+)", html).group(1)
        assert raw == re.findall(r'<td class="text-right num gcur">([^<]*)</td>', lane)[0]
