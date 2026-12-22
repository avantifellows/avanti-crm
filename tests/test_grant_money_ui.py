"""Grant page redesign, PR 6: the "Committed and received" box (grant_money.js), drawn under node
with the real fmt.js and ui_table.js from a grant_money.view payload. The browser adds nothing up:
every figure on the box is one the server sent."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

from conftest import preview_js

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_STUBS = r"""
var window=globalThis;
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s).replace(/'/g,"\\'");}
var CAN=true;function _canEdit(){return CAN;}
function _who(){return '';}function gnum(v){return +(String(v==null?'':v).replace(/[^0-9.\-]/g,''))||0;}function _yLabel(e,y){return 'FY'+y;}
function _inlineText(k,i,f,v){return '<span data-f="'+f+'">'+esc(v)+'</span>';}
"""


def _render(m: dict, g: dict, can: bool = True) -> str:
    js = (_STUBS + (MODS / "fmt.js").read_text() + "\n" + (MODS / "ui_table.js").read_text() + "\n" +
          (MODS / "grant_money.js").read_text() +
          f"\nCAN={json.dumps(can)};process.stdout.write(JSON.stringify(_gMoneyHtml({json.dumps(m)},{json.dumps(g)})));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _money():
    return {"grant_id": "GR-EXF", "entity": "AF India",
            "summary": {"currency": "INR", "committed": 1000000, "received": 400000, "received_by_currency": {"INR": 400000},
                        "gifts": 1, "approx": False, "on_way": 0, "pending": 600000, "overdue": 100000,
                        "unscheduled": 0, "no_payout": 0, "over_scheduled": 0, "scheduled": 1000000, "payouts": 2, "current_year": 27,
                        "current_year_funds": 1000000},
            "by_year": [{"year": 27, "budgeted": 1000000, "carry": 0, "funds": 1000000}],
            "rows": [{"kind": "payout", "disb_id": "DISB-1", "date": "2026-05-01", "amount": 400000, "currency": "INR",
                      "status": "received", "covered": 400000, "note": "on signing"},
                     {"kind": "gift", "donation_id": "DON-EX1", "date": "2026-05-03", "amount": 400000, "currency": "INR",
                      "value": 400000, "approx": False, "state": "received", "via": "Bank", "receipt_no": "",
                      "has_receipt": False, "has_link": False},
                     {"kind": "payout", "disb_id": "DISB-2", "date": "2026-10-01", "amount": 600000, "currency": "INR",
                      "status": "due", "covered": 0, "note": "after the Q2 report"}],
            "linkable": [{"donation_id": "DON-EX2", "date": "2026-11-01", "amount": 600000, "currency": "INR", "via": "Bank"}]}


@needs_node
def test_box_shows_the_four_figures_and_one_table():
    h = _render(_money(), {"grant_id": "GR-EXF", "currency": "INR", "fy27_amount": "1000000"})
    assert 'id="gMoney"' in h and 'id="gmTbl"' in h
    for lbl in ("Committed", "Received to date", "Pending", "Scheduled"):
        assert lbl in h, lbl
    assert "overdue" in h, "an overdue payout shows under Pending"
    # Payout, gift, payout: in the server's order.
    assert h.index("on signing") < h.index("DON-EX1") < h.index("after the Q2 report")
    assert "Link a receipt" in h and "Link a gift" in h and "+ Add payout" in h
    assert 'id="gmY_fy27_amount"' in h and 'value="10,00,000"' in h, "the year's amount is an open box"
    assert h.index("Amounts by year") < h.index("Payouts and gifts") < h.index('id="gmTbl"')
    assert "unlinked-gifts" in h


@needs_node
def test_viewer_sees_no_editing():
    h = _render(_money(), {"grant_id": "GR-EXF", "currency": "INR"}, can=False)
    assert "+ Add payout" not in h and "Link a receipt" not in h and "Link a gift" not in h and "<input" not in h
    assert "No receipt" in h
    assert "Amounts by year" in h and "₹10.0L" in h and "+ Add FY" not in h


@needs_node
def test_a_grant_with_no_payouts_can_still_link_a_gift():
    """Most grants have no payouts entered: the button cannot live on a payout row alone."""
    m = {"grant_id": "GR-EXF", "summary": {"currency": "INR"}, "rows": [], "by_year": [],
         "linkable": _money()["linkable"]}
    g = {"grant_id": "GR-EXF", "currency": "INR"}
    h = _render(m, g)
    assert "Link a gift" in h and "1 gift on this account tied to no grant" in h
    assert h.index("Link a gift") < h.index('id="gmTbl"') < h.index("+ Add payout"), "add payout sits under the table"
    assert "Link a gift" not in _render(m, g, can=False)
    assert "Link a gift" not in _render({**m, "linkable": []}, g), "nothing to link, no button"


@needs_node
def test_a_linked_gift_can_be_taken_off():
    g = {"grant_id": "GR-EXF", "currency": "INR"}
    assert "_gmUnlinkGift(" in _render(_money(), g)
    assert "_gmUnlinkGift(" not in _render(_money(), g, can=False)


@needs_node
def test_empty_grant():
    h = _render({"grant_id": "GR-EXF", "summary": {"currency": "INR"}, "rows": [], "by_year": []},
                {"grant_id": "GR-EXF", "currency": "INR"})
    assert "No payouts scheduled and no gifts linked yet" in h and "+ Add payout" in h


@needs_node
def test_years_with_money_show_and_any_other_can_be_added():
    g = {"grant_id": "GR-EXF", "currency": "INR", "entity": "AF India", "fy25_amount": "500000", "fy27_amount": "1000000"}
    h = _render(_money(), g)
    assert 'data-y="25"' in h and 'data-y="27"' in h and 'data-y="26"' not in h
    assert "not kept" in h and 'id="gmY_fy25_carry"' not in h and 'id="gmY_fy27_carry"' in h, "no carry forward before FY26"
    opts = h[h.index('id="gmAddYear"'):h.index("</select>")]
    assert opts.count("<option") == 13, "FY21 to FY32, and the prompt"
    assert '<option value="27" disabled>' in opts and '<option value="26">' in opts
    empty = _render({"grant_id": "GR-EXF", "summary": {"currency": "INR", "current_year": 27}, "rows": [], "by_year": []},
                    {"grant_id": "GR-EXF", "currency": "INR"})
    assert 'data-y="27"' in empty and empty.count("data-y=") == 1, "nothing entered yet: this year, ready to type in"


@needs_node
def test_the_payouts_say_what_they_leave_uncovered():
    g = {"grant_id": "GR-EXF", "currency": "INR"}
    m = _money()
    assert "add up to the full amount" in _render(m, g)
    m["summary"].update(no_payout=250000, scheduled=750000)
    h = _render(m, g)
    assert "₹2.5L of ₹10.0L has no payout yet" in h
    assert 'data-amount="2,50,000"' in h, "+ Add payout starts from the amount left"
    m["summary"].update(no_payout=0, over_scheduled=50000)
    assert "more than the" in _render(m, g)


# ── A yearly amount saved in place (Akshay, 22 Dec 2026: "the amount should refresh when i change
# the values"). The page is a handful of fake elements; the server is `answers`. ──
_PAGE = r"""
var ELS={},CELLS=[],CALLS=[],PENDING=[];
function el(id,attrs){return ELS[id]={id:id,innerHTML:'',attrs:attrs||{},getAttribute:function(k){return this.attrs[k];},
  setAttribute:function(k,v){this.attrs[k]=v;},contains:function(x){return x&&x.inside===id;},querySelectorAll:function(){return this.typed||[];}};}
var document={activeElement:null,head:null,getElementById:function(i){return ELS[i]||null;},
  querySelectorAll:function(){return CELLS;},querySelector:function(q){return q==='#gsec-budget .gbox-body'?ELS.budget:null;}};
function run(m,a,cb){CALLS.push(m);PENDING.push({m:m,cb:cb});}
function answer(m,v){for(var i=0;i<PENDING.length;i++)if(PENDING[i].m===m){PENDING.splice(i,1)[0].cb(v);return;}throw new Error('no call to '+m);}
function money(n,c){return c+' '+n;}
function _gBudgetBody(p,g){return 'budget '+g.fy27_amount+' utilised '+(p.utilised||{}).utilised_pct;}
function mon(n){return {grant_id:'GR-EXF',entity:'AF India',summary:{currency:'INR',committed:n,pending:n,payouts:1,scheduled:100000},by_year:[{year:27,funds:n}],rows:[{kind:'gift',date:'2026-05-01',amount:1,currency:'INR'}]};}
function page(){window._dGrantRaw={grant_id:'GR-EXF',entity:'AF India',currency:'INR',fy27_amount:'5000000'};window._GP={};
  el('gMoney',{'data-grant':'GR-EXF'});['gmFigs','gmF27','gmRows','gmYears','gmOf','gHeadTotal','budget','gmY_fy27_amount'].forEach(function(i){el(i);});
  ELS.gmYears.innerHTML='EDITOR';ELS.gmRows.innerHTML='ROWS';
  CELLS=['fy27_amount','fy27_amount','fy28_amount'].map(function(f,i){var c=el('c'+i,{'data-cell':'grant|GR-EXF|'+f,'data-money':'INR'});c.innerHTML='old';return c;});}
page();
"""


def _page(script: str) -> dict:
    js = (_STUBS + (MODS / "fmt.js").read_text() + "\n" + (MODS / "ui_table.js").read_text() + "\n" +
          (MODS / "grant_money.js").read_text() + "\n" + (MODS / "grant_page.js").read_text() + "\n" + _PAGE + "var out={};" + script + ";process.stdout.write(JSON.stringify(out));")
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@needs_node
def test_a_saved_year_updates_every_place_that_shows_it():
    o = _page("""_gmAmountSaved('GR-EXF','fy27_amount','2500000');out.head=ELS.gHeadTotal.innerHTML;
      answer('getGrantMoney',mon(2500000));answer('getGrantUtilised',{utilised_pct:40});
      out.figs=ELS.gmFigs.innerHTML;out.by=ELS.gmF27.innerHTML;out.box=ELS.gmY_fy27_amount.value;out.rows=ELS.gmRows.innerHTML;out.budget=ELS.budget.innerHTML;
      out.cells=CELLS.map(function(c){return c.innerHTML;});out.raw=CELLS[1].attrs['data-raw'];out.editor=ELS.gmYears.innerHTML;
      out.grant=window._dGrantRaw.fy27_amount""")
    assert "INR 2500000 in FY27" in o["head"]
    assert "₹25.0L" in o["figs"] and "₹25.0L" in o["by"] and "of ₹25.0L" in o["rows"]
    assert o["cells"] == ["₹25.0L", "₹25.0L", "old"], "both cells of that year, and only that year"
    assert o["raw"] == 2500000 and o["grant"] == "2500000", "a later redraw must not bring the old amount back"
    assert o["budget"] == "budget 2500000 utilised 40"
    assert o["editor"] == "EDITOR", "the year boxes stay: the cursor may be in the next one"
    assert o["box"] == "25,00,000", "a change made in the Budget box reaches the year's box here"


@needs_node
def test_typing_in_the_payouts_survives_a_refresh_and_a_late_answer_is_dropped():
    o = _page("""var LATER=[];globalThis.setTimeout=function(f){LATER.push(f);};
      document.activeElement={tagName:'INPUT',inside:'gmRows'};_gmAmountSaved('GR-EXF','fy27_amount','2500000');
      answer('getGrantMoney',mon(2500000));out.rows=ELS.gmRows.innerHTML;out.of=ELS.gmOf.innerHTML;out.figs=ELS.gmFigs.innerHTML;
      document.activeElement=null;LATER.splice(0).forEach(function(f){f();});out.after=ELS.gmRows.innerHTML;
      _gmLoad('GR-EXF');_gmLoad('GR-EXF');answer('getGrantMoney',mon(100000));out.first=ELS.gmFigs.innerHTML;
      answer('getGrantMoney',mon(4000000));out.second=ELS.gmFigs.innerHTML""")
    assert o["rows"] == "ROWS" and o["of"] == "of ₹25.0L" and "₹25.0L" in o["figs"]
    assert "of ₹25.0L" in o["after"], "the table catches up once nobody is in it"
    assert "₹25.0L" in o["first"], "the older request's answer is ignored"
    assert "₹40.0L" in o["second"]


@needs_node
def test_a_year_box_saves_on_leaving_and_puts_back_a_refused_amount():
    o = _page("""var SAVED=[],THEN,BAD;runF=function(m,a,ok,bad){SAVED.push(a);THEN=ok;BAD=bad;};
      var TOLD=[];_lvPatchCache=function(k,i,f,v){TOLD.push([f,v]);};_toast=function(){};
      function box(v){return {value:v,attrs:{'data-old':'50,00,000'},getAttribute:function(k){return this.attrs[k];},setAttribute:function(k,x){this.attrs[k]=x;}};}
      var a=box('5000000');_gmYearSave('GR-EXF','fy27_amount','INR',a);out.same=[SAVED.length,a.value];
      var b=box('60,00,000');_gmYearSave('GR-EXF','fy27_amount','INR',b);out.sent=SAVED[0];THEN({ok:true,value:'6000000'});out.told=TOLD;
      var c=box('abc');_gmYearSave('GR-EXF','fy27_amount','INR',c);BAD();out.bad=[c.value,c.attrs['data-old']];
      var d=box('');_gmYearSave('GR-EXF','fy27_amount','INR',d);out.clear=SAVED[2][3]""")
    assert o["same"] == [0, "50,00,000"], "the same amount typed without commas is not a change"
    assert o["sent"] == ["grant", "GR-EXF", "fy27_amount", "60,00,000"] and o["told"] == [["fy27_amount", "6000000"]]
    assert o["bad"] == ["50,00,000", "50,00,000"]
    assert o["clear"] == "", "an emptied box clears the year"


@needs_node
def test_a_half_typed_year_in_a_payout_date_is_not_saved():
    o = _page("""var SAVED=[];runF=function(m,a){SAVED.push(a);};var MSG=[];_toast=function(m){MSG.push(m);};
      function box(v){return {type:'date',value:v,attrs:{'data-old':''},getAttribute:function(k){return this.attrs[k];},setAttribute:function(k,x){this.attrs[k]=x;}};}
      var a=box('0202-04-01');_gmSave('GR-EXF','DISB-1','due_date',a);out.v=a.value;out.n=SAVED.length;out.msg=MSG;
      _gmSave('GR-EXF','DISB-1','due_date',box('2026-04-01'));out.n2=SAVED.length""")
    assert o["n"] == 0 and o["v"] == "" and "year" in o["msg"][0] and o["n2"] == 1


@needs_node
def test_other_fields_grants_and_pages_are_left_alone():
    o = _page("""_gmAmountSaved('GR-EXF','grant_name','x');_gmAmountSaved('GR-OTHER','fy27_amount','1');
      delete ELS.gMoney;_gmAmountSaved('GR-EXF','fy27_amount','1');out.calls=CALLS;out.g=window._dGrantRaw.fy27_amount""")
    assert o["calls"] == [] and o["g"] == "5000000"


@needs_node
def test_inline_edit_puts_back_a_refused_value_and_skips_no_change():
    js = _STUBS + r"""
    var INP,LOG=[],TOAST=[];
    var document={createElement:function(){return INP={style:{},setAttribute:function(){},focus:function(){},select:function(){},replaceWith:function(){}};}};
    function _toast(m,e){TOAST.push(!!e);}function _lvPatchCache(k,i,f,v){LOG.push(['patched',v]);}
    var fmtMoney=function(n){return '$'+n;};
    function span(){return {innerHTML:'$50',a:{'data-money':'USD','data-raw':'50'},hasAttribute:function(k){return k in this.a;},getAttribute:function(k){return this.a[k];},
      setAttribute:function(k,v){this.a[k]=v;},replaceWith:function(){}};}
    var MODE,THEN;function runF(m,a,ok,bad){LOG.push(['save',a[3]]);THEN=function(){if(MODE==='refuse')bad();else ok({ok:true,value:'25'});};}
    """ + preview_js("function _inlineTextEdit(") + r"""
    function go(v,mode){MODE=mode;LOG=[];THEN=function(){};var s=span();_inlineTextEdit(s,'grant','GR-EXF','fy26_amount');INP.value=v;INP.onblur();THEN();return {html:s.innerHTML,raw:s.a['data-raw'],log:LOG};}
    process.stdout.write(JSON.stringify({bad:go('abc','refuse'),same:go('50'),good:go('$25')}));"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    o = json.loads(r.stdout)
    assert o["bad"]["html"] == "$50" and o["bad"]["raw"] == "50"
    assert o["same"]["log"] == [], "no change, no save"
    assert o["good"]["log"] == [["save", "$25"], ["patched", "25"]], "the stored value, not what was typed"
