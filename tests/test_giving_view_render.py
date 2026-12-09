"""The whole Giving view rendered under node, one pass per tab: every row has exactly as many
cells as the header, and the per-tab column sets are what the Nov 2026 rework promised
(gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/GIVING-REVIEW-2026-11.md §4.2).

A stray <td> shifts every cell right of it, and each tab now has its own column set, so the
header and the cells are counted on the rendered HTML rather than on the source.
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

VIEW = pathlib.Path(__file__).parent.parent / "apps_script" / "modules" / "giving_view.js"

_STUBS = r"""
var window=globalThis; var document={getElementById:function(){return null;},querySelectorAll:function(){return [];}};
var location={hash:'#dash'};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s);}
function money(n,c){n=+n||0;return n?((c==='USD'?'$':'₹')+n):'—';}
function _who(v){return v||'';}
function statusPill(s){return '<span class="pill">'+esc(s)+'</span>';}
function _statusSummary(gs){return gs.map(function(g){return esc(g.status);}).join(' ');}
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
                 "health": k.get("health", ""), "why": k.get("why", ""), "flags": k.get("flags", [])}

DATA = {"pipeline": {"AF India": {
    "currency": "INR", "weighted": 50, "fy_prev_label": "FY26", "fy_cur_label": "FY27",
    "grants": [
        G(id="G1", status="Signed", amt=500, health="red", why="No MoU. From the channel: late",
          flags=[{"family": "docs", "severity": "amber", "rank": 2, "label": "No MoU"},
                 {"family": "reporting", "severity": "red", "rank": 3, "label": "Q1 overdue"}]),
        G(id="G2", status="Approved", acct="Beta", health="ok"),
        G(id="G3", status="Sent", acct="Gamma", amt=300),
        G(id="G4", status="Final stages of approval", acct="Gamma", amt=200),
        G(id="G5", status="Qualified lead", acct="Delta", amt=0),
        G(id="G6", status="Renewal due", acct="Epsilon", amt=400),
    ],
    "individuals": [
        {"account_id": "ACC-P1", "account_name": "Pat", "fr_poc": "TM-1", "cur_fy": 10, "prev_fy": 5,
         "last_date": "2026-06-01", "total": 15, "count": 2, "target_amount": 20, "ask_due": True,
         "type": "Individual", "grant_type": "Individual"},
        {"account_id": "ACC-P2", "account_name": "Old", "fr_poc": "TM-1", "cur_fy": 0, "prev_fy": 0,
         "last_date": "2011-01-01", "total": 9, "count": 1, "target_amount": 30, "ask_due": True,
         "type": "Individual", "grant_type": "Individual"},
    ],
    "institutions": []}}, "counts": {"ACC-Acme": 4}}


def _render(tab: str, sel: bool = False, lapsed: bool = False) -> str:
    js = (_STUBS + preview_js("var _GF_FALLBACK=", "function _gfBucket(",
                              "function _fyLabel(", "function _grpByAcct(", "function _nAccts(",
                              "function _dshSel(", "function _dshActive(", "function _dshTokens(",
                              "function _dshMatch(")
          + "\n" + VIEW.read_text()
          + f"\nCUR_DTAB={json.dumps(tab)};window.CUR_GSEL={json.dumps(sel)};window.CUR_DSH_LAPSED={json.dumps(lapsed)};"
          + "window.CUR_IND_OPEN=true;"
          + f"_dashView({json.dumps(DATA)});process.stdout.write(JSON.stringify(_OUT));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _org_table(html: str):
    t = html[html.index('<table class="modern"><thead>'):]
    t = t[:t.index("</table>")]
    heads = re.findall(r"<th[ >](?:(?!</th>).)*</th>", t.split("</thead>")[0])
    labels = [re.sub(r"<[^>]+>", "", h).strip() for h in heads]
    rows = re.findall(r'<tr class="click"(.*?)</tr>', t, re.S)
    spans = [int(x) for x in re.findall(r'colspan="(\d+)"', t)]
    return labels, rows, spans


@pytest.mark.parametrize("tab,sel", [(t, s) for t in ("committed", "pipeline", "cultivation") for s in (False, True)])
def test_every_row_has_as_many_cells_as_the_header(tab, sel):
    labels, rows, spans = _org_table(_render(tab, sel))
    assert rows, f"{tab}: no rows rendered"
    for r in rows:
        assert len(re.findall(r"<td[ >]", r)) == len(labels), (tab, sel, labels)
    assert spans and all(s + 1 == len(labels) for s in spans), "the ▸ drawer row must span the rest"


def test_each_tab_shows_the_columns_its_question_needs():
    cmt = [x for x in _org_table(_render("committed"))[0] if x]
    pipe = [x for x in _org_table(_render("pipeline"))[0] if x]
    cult = [x for x in _org_table(_render("cultivation"))[0] if x]
    assert cmt[:4] == ["Account", "POC", "Grant", "Status"] and cmt[4].endswith(" funds") and cmt[5:] == ["Utilised", "Attention"]
    assert "Health" not in cmt and "Why" not in cmt and "Flags" not in cmt
    assert pipe[4].endswith(" ask") and {"Likelihood", "Decision", "Needs"} <= set(pipe)
    assert "Attention" not in pipe and "Attention" not in cult
    assert cult == ["Account", "POC", "Stage", "Funder type", "Needs"]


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
