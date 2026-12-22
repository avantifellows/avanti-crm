"""Grant page redesign, PR 1: one status colour per stage (apps_script/modules/status_ui.js) and
tables that stack on a phone (apps_script/modules/ui_table.js). The modules run for real under
node; Preview.html is read for the CSS they depend on."""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
STATUS = (MODS / "status_ui.js").read_text()
TABLE = (MODS / "ui_table.js").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_PRELUDE = r"""
var window=globalThis;
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s).replace(/'/g,"\\'");}
function _cellAttr(k,i,f){return ' data-cell="'+k+'|'+i+'|'+f+'"';}
var CAN=true;function _canEdit(){return CAN;}
var _GF={'qualified lead':'cultivation','in conversation':'cultivation','sent':'pipeline','renewal due':'pipeline',
  'final stages of approval':'pipeline','approved':'committed','signed':'committed'};
function _gfBucket(s){return _GF[String(s||'').toLowerCase()]||'';}
"""


def _run(src: str, expr: str):
    js = _PRELUDE + src + f"\nprocess.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


SIX = ["cultivation", "pipeline", "committed", "ended", "rejected", "paused"]


@needs_node
def test_every_grant_status_has_one_of_six_stages():
    got = _run(STATUS, "['Qualified lead','In conversation','Sent','Renewal due','Approved','Signed',"
                       "'Grant Complete / Ended','Rejected','Deprioritized','Not selected','On hold','',"
                       "'warm'].map(stageOf)")
    assert got == ["cultivation", "cultivation", "pipeline", "pipeline", "committed", "committed",
                   "ended", "rejected", "rejected", "rejected", "paused", "", ""]


@needs_node
def test_status_pill_is_coloured_by_stage_and_keeps_its_signature():
    got = _run(STATUS, "[statusPill('Signed'),statusPill('On hold'),statusPill('Grant Complete / Ended'),"
                       "statusPill('Sent','Award'),statusPill('individual'),statusPill('open'),statusPill('')]")
    assert "st st-committed" in got[0] and 'title="Committed"' in got[0]
    assert "st st-paused" in got[1] and "st st-ended" in got[2]
    assert "st st-pipeline" in got[3] and ">Submitted<" in got[3], "award labels survive"
    assert "pillbrand" in got[4] and "pillmut" in got[5], "non-grant values keep their old colours"
    assert "—" in got[6]


def test_each_stage_colour_is_one_css_variable():
    root = re.search(r":root\{([^}]*--st-[^}]*)\}", PREVIEW).group(1)
    for st in SIX:
        assert len(re.findall(rf"--st-{st}:#[0-9a-f]{{6}}", root)) == 1, st
        assert f".st-{st}{{--st:var(--st-{st})}}" in PREVIEW, st
    # Paused is unconfirmed (amber is also the flag colour): one line to change, and the module says so.
    assert "Paused" in STATUS and "confirm" in STATUS


def test_the_old_three_colour_pill_is_gone():
    assert "function statusPill(" not in PREVIEW
    assert "function statusPill(" in STATUS


@needs_node
def test_status_menu_groups_every_status_under_its_stage():
    opts = [{"value": v, "label": v} for v in ("Qualified lead", "Sent", "Signed", "Grant Complete / Ended",
                                               "Rejected", "Deprioritized", "On hold")]
    got = _run(STATUS, f"statusMenu({{grant_id:'GR-EXF',status:'Sent'}},{json.dumps(opts)})")
    groups = re.findall(r'<optgroup label="([^"]+)">', got)
    assert groups == ["Cultivation", "Pipeline", "Committed", "Ended", "Rejected", "Paused"]
    assert 'value="Sent" selected' in got and "st st-pipeline" in got
    assert 'style="color:var(--st-committed)"' in got
    assert "_stageMenuPick(this" in got and 'data-cell="grant|GR-EXF|status"' in got


@needs_node
def test_status_menu_keeps_a_legacy_value_and_reads_only_for_viewers():
    got = _run(STATUS, "[statusMenu({grant_id:'G',status:'Awarded'},[{value:'Sent',label:'Sent'}]),"
                       "(CAN=false,statusMenu({grant_id:'G',status:'Sent'},[]))]")
    assert 'value="Awarded" selected' in got[0]
    assert "<select" not in got[1] and "st st-pipeline" in got[1]


def test_rejected_and_deprioritized_ask_why_through_the_existing_field():
    """The reason goes to grants.rejection_reason through setInlineField, before the status."""
    pick = STATUS[STATUS.index("function _stageMenuPick("):STATUS.index("function _stageAskWhy(")]
    assert "'rejection_reason',why" in pick
    assert pick.index("'rejection_reason',why") < pick.index("'status',v],function(r2)")
    assert "'rejected':" in STATUS and "'deprioritized':" in STATUS
    ask = STATUS[STATUS.index("function _stageAskWhy("):]
    assert "is required" in ask and "cancel()" in ask
    import server
    assert "rejection_reason" in server._INLINE_EDIT["grant"][2] and "status" in server._INLINE_EDIT["grant"][2]


def test_grant_page_uses_the_status_menu():
    page = (MODS / "grant_page.js").read_text()
    assert "statusMenu(g,GS)" in page and "selRow('Status','status'" not in page


@needs_node
def test_table_labels_every_cell_and_marks_its_kind():
    got = _run(TABLE, "table([{label:'Due',kind:'lead',key:'d'},{label:'Amount',kind:'num',key:'a'},"
                      "{label:'Status',kind:'mark',cell:function(r){return '<b>'+r.s+'</b>';}},{kind:'acts',cell:function(){return 'x';}}],"
                      "[{d:'2026-12-21',a:'<5>',s:'Due'}],{id:'t1'})")
    assert 'class="modern uit"' in got and 'id="t1"' in got
    assert '<td data-label="Due" class="lead">2026-12-21</td>' in got
    assert '<td data-label="Amount" class="num text-right">&lt;5></td>' in got, "a key cell is escaped"
    assert '<td data-label="Status" class="mark"><b>Due</b></td>' in got
    assert '<td class="acts">x</td>' in got
    assert '<th class="text-right">Amount</th>' in got


@needs_node
def test_table_empty_and_foot():
    got = _run(TABLE, "table([{label:'A'},{label:'B'}],[],{empty:'None yet.',foot:'<tr id=\"f\"></tr>'})")
    assert '<td colspan="2" class="text-zinc-400">None yet.</td>' in got and '<tr id="f"></tr></tbody>' in got


@needs_node
def test_a_column_can_carry_a_second_heading_line_and_a_sort_value():
    got = _run(TABLE, "table([{label:'A',sub:'7 of 12 &',kind:'num',sort:function(r){return r.n;},cell:function(r){return r.t;}},{label:'B',key:'t'}],[{n:-8,t:'8% under'}])")
    assert '<th class="text-right">A<div class="uit-sub">7 of 12 &amp;</div></th><th>B</th>' in got
    assert '<td data-label="A" class="num text-right" data-sort="-8">8% under</td><td data-label="B">8% under</td>' in got


@needs_node
def test_a_total_row_is_a_footer_drawn_by_the_same_columns():
    cols = "[{label:'T',kind:'lead',key:'t'},{label:'N',kind:'num',cell:function(r){return r.n*2;}}]"
    got = _run(TABLE, "table(" + cols + ",[{t:'a',n:1}],{total:{t:'Total',n:4}})")
    assert '</tbody><tfoot><tr><td data-label="T" class="lead">Total</td><td data-label="N" class="num text-right">8</td></tr></tfoot></table>' in got
    assert "<tfoot>" not in _run(TABLE, "table(" + cols + ",[],{empty:'None',total:{t:'Total',n:0}})"), "no total of nothing"


def test_tables_stack_under_700px():
    block = TABLE[TABLE.index("var UIT_CSS="):TABLE.index("if(typeof document")]
    assert "@media (max-width:700px)" in block and "table.uit thead{display:none;}" in block
    assert "table.uit tr{display:flex;flex-direction:row;flex-wrap:wrap" in block, "cells two to a line"
    for k in ("lead", "mark", "acts"):
        assert f"td.{k}" in block, k
    assert "overflow-x:visible" in block, "no sideways scroll on a phone"
    assert "td.mark input[type=checkbox]" in block, "a tick box sits beside the title"
    assert "@media (max-width: 700px)" not in PREVIEW, "the phone table CSS lives in ui_table.js only"


@needs_node
def test_a_long_table_shows_three_rows_on_a_phone_then_show_all():
    rows = "[" + ",".join("{t:'r%d'}" % i for i in range(6)) + "]"
    got = _run(TABLE, "table([{label:'T',kind:'lead',key:'t'}]," + rows + ",{rowAttr:function(r,i){return ' data-i='+i;}})")
    assert got.count('class="uit-x"') == 3 and "<tr data-i=2>" in got
    assert '<tr data-i=3 class="uit-x">' in got, "a row attribute is kept"
    assert 'Show all 6</button>' in got and 'onclick="_uitAll(this)"' in got
    four = _run(TABLE, "table([{label:'T',key:'t'}],[{t:1},{t:2},{t:3},{t:4}])")
    assert "uit-x" not in four and "Show all" not in four, "never 'show 1 more'"
    keep = _run(TABLE, "table([{label:'T',key:'t'}]," + rows + ",{phoneAll:true})")
    assert "uit-x" not in keep and "Show all" not in keep


def test_grant_page_tables_use_it():
    for mod, marker in (("grant_money.js", "table(cols,rows,"), ("grant_budget.js", "table(["),
                        ("grant_documents.js", "table([{label:'Document'")):
        assert marker in (MODS / mod).read_text(), mod
