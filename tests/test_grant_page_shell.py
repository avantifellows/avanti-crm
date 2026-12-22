"""Grant page redesign, PR 4: the page shell. box.js (a box per section, red when it has an open
flag, a grey line per switched-off flag), page_rail.js (the "On this page" rail and the Jump to
dropdown), flag_ui.js (Needs attention and the Don't flag dialog) and renderGrant itself
(grant_page.js), run for real under node with a stub DOM and the page's helpers stubbed.

The flag results are shaped as getGrantPage returns them (grant_view.py): `open` and
`switched_off` come from the server, the browser only draws them."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_DOM = r"""
var window=globalThis;
function _el(){return {style:{setProperty:function(){}},classList:{add:function(){},toggle:function(){}},
  appendChild:function(){},setAttribute:function(){},getAttribute:function(){return null;},hasAttribute:function(){return false;},
  querySelector:function(){return null;},querySelectorAll:function(){return [];}};}
var document={head:_el(),body:_el(),documentElement:_el(),createElement:function(){return _el();},
  getElementById:function(){return null;},querySelector:function(){return null;},querySelectorAll:function(){return [];}};
window.addEventListener=function(){};window.getComputedStyle=function(){return {getPropertyValue:function(){return '';}};};
window.MutationObserver=function(){this.observe=function(){};this.disconnect=function(){};};
window.setTimeout=function(){};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s).replace(/'/g,"\\'");}
function _cellAttr(k,i,f){return ' data-cell="'+k+'|'+i+'|'+f+'"';}
var CAN=true;function _canEdit(){return CAN;}
var ME={can_admin:false,lists:{},all_people:[]};
function _who(e){return {'fr@example.org':'Asha Example','ops@example.org':'Ravi Test','board@example.org':'Test Board'}[e]||'';}
var _GF={'sent':'pipeline','signed':'committed','approved':'committed'};
function _gfBucket(s){return _GF[String(s||'').toLowerCase()]||'';}
"""

_SRC = "".join((MODS / f).read_text() + "\n" for f in
               ("fmt.js", "status_ui.js", "ui_table.js", "box.js", "page_rail.js", "flag_ui.js", "task_list.js"))


def _run(expr: str, extra: str = ""):
    js = _DOM + _SRC + extra + f"\nprocess.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _flag(code, label, box, *, open_=True, off=None, severity="red", suppressible=True, item=""):
    return {"code": code, "label": label, "detail": "", "page_box": box, "severity": severity, "rank": 3,
            "state": "fired", "family": "docs", "item": item, "open": open_ and not off,
            "suppressible": suppressible, "switched_off": off}


OFF = {"source": "grant", "kind": "dont_flag", "note": "Signed in the US", "by": "fr@example.org",
       "by_name": "Asha Example", "at": "2026-12-20T10:00:00", "id": "SUP-1", "item": ""}


@needs_node
def test_a_box_with_an_open_flag_is_red_and_lists_it():
    r = _flag("DOC-MOU", "MoU missing", "documents")
    html = _run(f"(_boxStart(),box('documents','Documents','<p>body</p>',{{results:[{json.dumps(r)}],group:'delivery'}}))")
    assert 'id="gsec-documents"' in html and "gbox gbox-red" in html
    assert "Documents · 1 flag" in html and "MoU missing" in html
    assert "_flagDialog(" in html and "Don\u2019t flag" in html, "an editor can switch it off from the box"
    # A rule nobody may switch off (an overdue report) has no link; a viewer never sees one.
    assert "_flagDialog(" not in _run(
        f"(_boxStart(),box('reporting','Reporting','x',{{results:[{json.dumps(_flag('REP-OVERDUE', 'Report overdue', 'reporting', suppressible=False))}]}}))")
    assert "_flagDialog(" not in _run(f"(CAN=false,_boxStart(),box('documents','Documents','x',{{results:[{json.dumps(r)}]}}))")


@needs_node
def test_a_switched_off_flag_is_one_grey_line_and_the_box_is_not_red():
    r = _flag("DOC-MOU", "MoU missing", "documents", off=OFF)
    html = _run(f"(_boxStart(),box('documents','Documents','<p>body</p>',{{results:[{json.dumps(r)}]}}))")
    assert "gbox-red" not in html and "· 1 flag" not in html and "gbox-ban" not in html
    assert 'class="gbox-off"' in html
    assert "Not flagged: MoU missing." in html and "“Signed in the US”" in html and "Asha Example" in html
    assert "_flagUndo(" in html and ">edit<" in html
    nn = dict(OFF, kind="not_needed")
    assert "Not needed: MoU missing." in _run(f"_boxOffLine({json.dumps(dict(r, switched_off=nn))})")
    # A default for a kind of grant: only an admin may undo it.
    dflt = dict(OFF, source="default", default_for="AF USA · Foundation")
    line = _run(f"_boxOffLine({json.dumps(dict(r, switched_off=dflt))})")
    assert "Not needed (default for AF USA · Foundation)" in line and "_flagUndo(" not in line
    assert "_flagUndo(" in _run(f"(ME.can_admin=true,_boxOffLine({json.dumps(dict(r, switched_off=dflt))}))")


@needs_node
def test_an_empty_box_with_no_flags_is_left_out():
    assert _run("(_boxStart(),[box('ai','AI read','',{}),_boxList().length])") == ["", 0]


@needs_node
def test_the_rail_groups_boxes_and_marks_the_red_ones():
    got = _run("""(function(){_boxStart();
      var b=box('attention','Needs attention','x',{count:2,group:'top'})+
        box('tasks','Tasks','x',{count:3,group:'top'})+
        box('budget','Budget and utilisation','x',{group:'money',results:[%s]})+
        box('documents','Documents','x',{group:'delivery',results:[%s]})+
        box('notes','Notes','x',{group:'relationship'});
      return _pgShell(b);})()""" % (json.dumps(_flag("BUD-NONE", "No budget", "budget")),
                                    json.dumps(_flag("DOC-MOU", "MoU missing", "documents", off=OFF))))
    rail = got[got.index('<nav class="pg-rail"'):got.index("</nav>")]
    assert rail.index(">Money<") < rail.index("Budget and utilisation") < rail.index(">Delivery<") < rail.index("Documents") < rail.index(">Relationship<")
    assert 'data-rail="budget"' in rail and 'pg-dot red' in rail, "a red box gets a red dot"
    assert 'pg-dot off' in rail, "a box with only a switched-off flag gets a hollow dot"
    assert '<span class="pg-n red">2</span>' in rail and '<span class="pg-n">3</span>' in rail
    jump = got[got.index('class="pg-jump"'):]
    assert "Jump to" in jump and '<optgroup label="Money">' in jump and 'value="budget"' in jump
    assert 'id="gMain"' in got


@needs_node
def test_needs_attention_lists_open_flags_with_go_and_the_ones_off_on_purpose():
    p = {"attention": [_flag("BUD-NONE", "No budget", "budget")],
         "flags": {"budget": [_flag("BUD-NONE", "No budget", "budget")],
                   "documents": [_flag("DOC-MOU", "MoU missing", "documents", off=OFF)]}}
    got = _run(f"_attentionHtml({json.dumps(p)},{{budget:'Budget and utilisation',documents:'Documents'}})")
    assert "No budget" in got["html"] and "Go ↓" in got["html"] and "_pgJump(" in got["html"]
    assert "Budget and utilisation" in got["html"]
    # PR 5: "+ Task" on each open flag calls addFlagTask; once the grant has that flag's task it
    # reads "Task ↓" and jumps to the Tasks box instead.
    assert "+ Task" in got["html"] and "_flagTask(" in got["html"] and "BUD-NONE" in got["html"]
    linked = _run(f"_attentionHtml({json.dumps(p)},{{}})",
                  "window._GP={tasks:{items:[{flag_code:'BUD-NONE',flag_item:''}]}};")
    assert "Task ↓" in linked["html"] and "_flagTask(" not in linked["html"]
    CAN_RO = _run(f"_attentionHtml({json.dumps(p)},{{}})", "CAN=false;")
    assert "+ Task" not in CAN_RO["html"], "read-only users get no + Task"
    assert "Not flagged on purpose" in got["html"] and "MoU missing" in got["html"]
    assert got["sub"] == "1 box red"
    empty = _run("_attentionHtml({attention:[],flags:{}},{})")
    assert "Nothing needs attention" in empty["html"]


def test_dont_flag_dialog_needs_a_note_and_calls_the_switch_off_rpcs():
    src = (MODS / "flag_ui.js").read_text()
    save = src[src.index("q('[data-ok]').onclick=function(){"):src.index("function _flagUndo(")]
    assert save.index("if(!t){showErr(") < save.index("runF("), "an empty note never reaches the server"
    for rpc in ("'setNotNeeded'", "'dontFlag'", "'setFlagDefault'"):
        assert rpc in save, rpc
    undo = src[src.index("function _flagUndo("):]
    assert undo.index("if(!t){") < undo.index("runF('liftSuppression'")


def test_go_can_open_a_page_at_a_box():
    go = PREVIEW[PREVIEW.index("function go(where,arg,box){"):]
    go = go[:go.index("\n")]
    assert "window._goBox=" in go
    assert "window._goBox" in (MODS / "page_rail.js").read_text()


# renderGrant, drawn from a getGrantPage payload, with the page's other cards stubbed.
_PAGE_STUBS = r"""
var VIEW='';function setView(h){VIEW=h;}function busy(){}
var PAYLOAD=null;function run(m,a,cb){if(m!=='getGrantPage')throw new Error('only getGrantPage: '+m);cb(PAYLOAD);}
function runF(m){if(m!=='getGrantLog')throw new Error('after the page draws, only getGrantLog: '+m);}
function _inlineText(k,i,f,v,ph){return '<span data-f="'+f+'">'+esc(v||ph||'')+'</span>';}
function _inlineSelKV(k,i,f,v){return '<span data-f="'+f+'">'+esc(v)+'</span>';}
function _inlineDate(k,i,f,v){return esc(v||'');}function _inlineDateCell(k,i,f,v){return esc(v||'');}
function _inlineArea(k,i,f,v,ph){return '<div data-f="'+f+'">'+esc(v||ph||'')+'</div>';}
function dotChip(l,v){return '<div class="chip">'+l+': '+v+'</div>';}
function _archBadge(){return '';}function _arch(v){return v==='1';}function _grantArchiveBtn(){return '';}
function money(n,c){return c+' '+n;}function gnum(v){return +v||0;}function _yLabel(e,y){return 'FY'+y;}
function _ccDisplay(){return '';}function _grantRenewalCard(){return '<div id="gRenew"></div>';}
function _grantBudgetHtml(){return '<div class="card">budget</div>';}function _gMoneyHtml(){return '<div id="gMoney"></div>';}
function _reportingCard(){return '<div class="card">reporting</div>';}function _meetingsCard(){return '<div class="card">meetings</div>';}
function _commsPlanCard(){return '<div class="card">comms</div>';}function _summaryCard(){return '<div data-loaded></div>';}
function _taskIsOpen(r){var s=String((r&&r.status)||'').toLowerCase();return s!=='done'&&s!=='dismissed';}
"""


def _render(payload: dict, can: bool = True) -> str:
    js = (_DOM + _SRC + _PAGE_STUBS + "".join((MODS / f).read_text() + "\n" for f in
                                              ("issues.js", "grant_move.js", "grant_details.js", "grant_documents.js", "grant_log.js", "grant_page.js")) +
          f"\nCAN={json.dumps(can)};PAYLOAD={json.dumps(payload)};renderGrant('GR-EXF');process.stdout.write(JSON.stringify(VIEW));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _payload(**kw):
    p = {"grant": {"grant_id": "GR-EXF", "grant_name": "Example Labs", "status": "Signed", "grant_type": "Foundation",
                   "entity": "AF India", "currency": "INR", "grant_code": "EXF-ORG", "fy27_amount": "1000000",
                   "ops_poc": "ops@example.org"},
         "account_id": "ACC-EXAMPLE", "account_name": "Example Foundation", "fr_poc": "fr@example.org",
         "board_poc": "board@example.org", "bucket": "committed",
         "flags": {"budget": [_flag("BUD-NONE", "No budget", "budget")],
                   "documents": [_flag("DOC-MOU", "MoU missing", "documents", off=OFF)]},
         "attention": [_flag("BUD-NONE", "No budget", "budget")],
         "counts": {}, "switch_offs": [], "money": {},
         "tasks": {"items": [{"task_id": "TASK-MINE", "store": "tasks", "grant_id": "GR-EXF",
                              "text": "Send the Q3 report", "lane": "focus", "status": "Open"}]}}
    p.update(kw)
    # What getGrantPage adds since PR 7, worked out by the same server code.
    import field_stages
    import grant_documents
    p.setdefault("details", field_stages.layout(p["grant"], fr_poc=p["fr_poc"], board_poc=p["board_poc"]))
    p.setdefault("documents", grant_documents.view(p["grant"], {}))
    return p


@needs_node
def test_render_grant_draws_every_box_open_with_the_rail():
    h = _render(_payload())
    for k in ("attention", "tasks", "details", "money", "budget", "documents", "reporting", "mou",
              "meetings", "comms", "notes", "ai", "log"):
        assert f'id="gsec-{k}"' in h, k
    assert h.index('id="gsec-attention"') < h.index('id="gsec-tasks"') < h.index('id="gsec-details"')
    assert 'class="pg-rail"' in h and 'class="pg-jump"' in h
    assert "gchip" not in h and "_gSec" not in h and "gsec-collapsed" not in h, "no chip strip, nothing collapsed"
    budget = h[h.index('id="gsec-budget"'):h.index('id="gsec-documents"')]
    assert "gbox-red" in budget and "No budget" in budget
    docs = h[h.index('id="gsec-documents"'):h.index('id="gsec-reporting"')]
    assert "gbox-red" not in docs and "Not flagged: MoU missing." in docs
    assert "Send the Q3 report" in h[h.index('id="gsec-tasks"'):h.index('id="gsec-details"')]


@needs_node
def test_status_is_shown_once_and_board_poc_is_in_the_header():
    h = _render(_payload())
    assert h.count('aria-label="Grant status"') == 1, "one status control, in the header"
    head = h[:h.index('class="pg-wrap"')]
    assert 'aria-label="Grant status"' in head and "st-committed" in head
    assert "Board POC" in head and "Test Board" in head and "Asha Example" in head


@needs_node
def test_the_header_has_no_edit_form_and_details_holds_the_two_confirmed_changes():
    # "the edit grant button opens some fields that should actually be in the core view and editable
    # there" (Akshay, 22 Dec 2026): the button went, and what only its form could do sits in Details.
    h = _render(_payload())
    assert "Edit grant" not in h and "data-edit-grant" not in h and "openForm(" not in h
    assert "mergeGrantInto(" in h[:h.index('class="pg-wrap"')], "the other header buttons stay"
    assert "data-move-grant" in h and "data-change-code" in h
    seen = _render(_payload(), can=False)
    assert "data-move-grant" not in seen and "data-change-code" not in seen


_HOLD_DOM = r"""
var L={},T=[],seen=[],obs=null;
window.addEventListener=function(e,f){L[e]=f;};window.removeEventListener=function(e){delete L[e];};
window.setTimeout=function(f,ms){T.push([f,ms]);};
window.ResizeObserver=function(cb){obs=this;this.cb=cb;this.on=false;
  this.observe=function(){this.on=true;};this.disconnect=function(){this.on=false;};};
var SEC={style:{display:''},scrollIntoView:function(o){seen.push(o.block);}};
document.getElementById=function(id){return id==='gMain'?{}:id==='gsec-documents'?SEC:null;};
"""


@needs_node
def test_a_box_opened_from_elsewhere_stays_on_top_while_cards_above_it_load():
    """PR 8: an account-page issue opens the grant at its box. Cards above the box (the
    disbursement schedule, the AI read) load after the jump and push it down, so the page keeps
    it at the top while it settles, and lets go once the reader scrolls or after 4 seconds."""
    r = _run("{grew:seen.slice(), held:obs.on, events:Object.keys(L).sort(), timer:T.map(function(t){return t[1];}),"
             "after:(L.wheel(), obs.on), left:Object.keys(L).length}",
             _HOLD_DOM + "_pgHold('documents'); obs.cb(); obs.cb();")
    assert r["grew"] == ["start", "start"]
    assert r["held"] is True
    assert r["events"] == ["keydown", "mousedown", "touchstart", "wheel"]
    assert r["timer"] == [4000]
    assert r["after"] is False and r["left"] == 0


# The header's Renewal line (Akshay, 22 Dec 2026, on his phone: "why is the renewal status not showing").
_REN = "".join((MODS / f).read_text() + "\n" for f in ("committed_renewal.js", "grant_renewals.js"))


def _head(renewal: dict, can: bool = True) -> str:
    return _run(f"_grHead({json.dumps({'renewal': renewal})})", extra=_REN + f"\nfunction _shDate(d){{return d;}}CAN={json.dumps(can)};")


@needs_node
def test_the_header_shows_the_renewal_its_link_and_its_stage():
    f = {"grant_id": "GR-EXF", "state": "started", "end_date": "2027-03-31", "renewal_id": "GR-NEXT",
         "renewal_name": "Labs FY28", "renewal_status": "In conversation"}
    h = _head({"field": f, "renews": None})
    assert "Renewal grant created" in h and 'href="#grant/GR-NEXT"' in h and "Labs FY28" in h and "In conversation" in h
    assert "<span>Renewal</span>" not in h, "the status already says renewal"
    far = _head({"field": dict(f, state="not_started", end_date="2099-03-31", renewal_id=""), "renews": None})
    assert "<span>Renewal</span>" in far and "Due from" in far
    assert "_grHeadEdit" in h and "_grHeadEdit" not in _head({"field": f, "renews": None}, can=False)


@needs_node
def test_the_header_of_a_renewal_grant_links_back_and_a_new_ask_has_no_line():
    h = _head({"field": None, "renews": {"grant_id": "GR-OLD", "name": "Labs <FY27>", "status": "Signed"}})
    assert "Renews" in h and 'href="#grant/GR-OLD"' in h and "Labs &lt;FY27" in h
    assert _head({"field": None, "renews": None}) == "" and _run("_grHead({})", extra=_REN) == ""
    assert _head({"field": {"grant_id": "G", "state": "mirror"}, "renews": None}) == "", "the mirror is explained in Details"


@needs_node
def test_render_grant_puts_the_renewal_line_in_the_header():
    js_payload = _payload(renewal={"field": None, "renews": {"grant_id": "GR-OLD", "name": "Labs FY27", "status": "Signed"}})
    js = (_DOM + _SRC + _PAGE_STUBS + "".join((MODS / f).read_text() + "\n" for f in (
        "issues.js", "grant_move.js", "grant_details.js", "grant_documents.js", "grant_log.js",
        "committed_renewal.js", "grant_renewals.js", "grant_page.js")) +
        f"\nPAYLOAD={json.dumps(js_payload)};renderGrant('GR-EXF');process.stdout.write(JSON.stringify(VIEW));")
    out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True)   # stdin: Linux caps one argument at 128 KB
    assert out.returncode == 0, out.stderr
    h = json.loads(out.stdout)
    assert h.index("data-keyfacts") < h.index("data-renewal-line") < h.index('class="pg-wrap"')
