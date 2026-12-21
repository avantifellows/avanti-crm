"""Grant page redesign, PR 5: the task list (apps_script/modules/task_list.js) under node.

What it must do (docs/PLAN-grant-page-redesign.md, task_list.js): rows from ui_table.js so they
stack on a phone; a tick marks done with a 5-second Undo that puts the old status back; a
reporting row asks for its proof link; a task whose flag still fires asks before it is ticked;
Close… cannot be sent without a note; owner and due write through bulkTaskAction. The DOM is a
small stub: these tests check what the list sends to the server, not how it looks."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
SRC = (MODS / "ui_table.js").read_text() + "\n" + (MODS / "task_list.js").read_text()
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_PRELUDE = r"""
var window=globalThis;
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function aesc(s){return esc(s).replace(/"/g,'&quot;').replace(/'/g,'&#39;');}
var CAN=true;function _canEdit(){return CAN;}
function _who(v){return v==='AS'?'Alex Sample':v;}
window.ME={all_people:[{value:'AS',label:'Alex Sample'},{value:'RV',label:'Ravi Ops'}]};
var CALLS=[],TOASTS=[],PROOF=[],TIMERS=[],MODALS=[],OPENED=[];
function run(m,a,cb){CALLS.push([m,a]);if(cb)cb(m==='bulkTaskAction'?{ok:true,n:1}:{ok:true,status:'Done'});}
function runF(m,a,cb,f){CALLS.push([m,a]);if(cb)cb({ok:true,status:'Cancelled',close_note:'Not needed: x'});}
function _toast(m,e){TOASTS.push([m,!!e]);}
function _proofDone(id,f,cb){PROOF.push(id);if(cb)cb({ok:true});}
function openForm(t,id,cb){OPENED.push([t,id]);}
function go(){}
function setTimeout(fn,ms){TIMERS.push([fn,ms]);return TIMERS.length;}
function clearTimeout(i){if(TIMERS[i-1])TIMERS[i-1][0]=function(){};}
function el(){var e={hidden:false,checked:false,value:'',textContent:'',disabled:false,onclick:null,kids:[],attrs:{},
  setAttribute:function(k,v){e.attrs[k]=v;},remove:function(){e.removed=true;},appendChild:function(c){e.kids.push(c);},
  focus:function(){},querySelector:function(s){e.q=e.q||{};if(!e.q[s])e.q[s]=el();return e.q[s];},
  querySelectorAll:function(){return {forEach:function(){}};}};return e;}
// The list's root: rows 0..n, a count, an Undo box.
var ROWS={},ROOT={querySelector:function(s){var m=/data-tl-row="(\d+)"/.exec(s);if(m){ROWS[m[1]]=ROWS[m[1]]||el();return ROWS[m[1]];}
    ROOT.q=ROOT.q||{};if(!ROOT.q[s])ROOT.q[s]=el();return ROOT.q[s];},
  querySelectorAll:function(){return {forEach:function(f){Object.keys(ROWS).forEach(function(k){f(ROWS[k]);});}};}};
var document={querySelector:function(){return ROOT;},createElement:function(){var e=el();e.querySelector=function(){e.btn=e.btn||el();return e.btn;};return e;}};
// _modal: an overlay whose controls are stubs the test can fill in and click.
function _modal(title,body){var m=el();m.title=title;m.body=body;m.q={};
  m.querySelector=function(s){if(s==='input[name=tlReason]:checked')return {value:m.reason||'cancelled'};
    if(!m.q[s])m.q[s]=el();return m.q[s];};MODALS.push(m);return m;}
"""


def _run(body: str):
    js = _PRELUDE + SRC + "\n" + body
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


_ROWS = r"""
var items=[
  {store:'tasks',task_id:'TASK-a',text:'Get the MoU signed',owner:'AS',owner_name:'Alex Sample',deadline:'2027-01-10',status:'Open',flag_code:'DOC-MOU',flag_item:'mou_link'},
  {store:'tasks',task_id:'TASK-b',text:'Call Test Donor',owner:'RV',deadline:'',status:'Doing'},
  {store:'reporting',task_id:'RT-1',text:'Annual report due',owner:'AS',deadline:'2027-01-31',status:'open',grant_id:'GR-EXF'},
  {store:'tasks',task_id:'TASK-c',text:'Budget check',owner:'AS',status:'Open',flag_code:'BUD-NONE',check:true,close_note:'Flag cleared: check: the flag cleared'}];
var FIRING=null;
var html=taskList({key:'gT',items:items,done:[{store:'tasks',task_id:'TASK-d',text:'Old one',status:'Cancelled',close_note:'Cancelled: duplicate',closed_at:'2026-12-01 10:00'}],
  firing:function(c,i){return FIRING&&FIRING.code===c?FIRING:null;},dontFlag:function(c,i){CALLS.push(['dontFlagDialog',[c,i]]);},addTask:function(){}});
"""


def test_the_module_parses():
    if shutil.which("node") is None:
        pytest.skip("node not installed")
    r = subprocess.run(["node", "--check", str(MODS / "task_list.js")], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@needs_node
def test_rows_are_phone_ready_and_show_what_each_task_is():
    got = _run(_ROWS + "process.stdout.write(JSON.stringify(html));")
    assert 'class="modern uit"' in got and 'data-label="Owner"' in got and 'data-label="Due"' in got
    assert 'class="lead"' in got and 'class="mark"' in got and 'class="acts"' in got
    assert 'aria-label="Mark done"' in got and "4 open" in got
    assert "from the flag DOC-MOU" in got and "Flag cleared: check" in got
    assert "Open report" in got and got.count("Close…") == 3, "a reporting row has no Close…"
    assert "Show done (1)" in got and "Cancelled: duplicate" in got
    assert "+ Task on this grant" in got
    assert 'type="date"' in got and 'value="2027-01-10"' in got


@needs_node
def test_read_only_shows_no_controls():
    got = _run("CAN=false;" + _ROWS + "process.stdout.write(JSON.stringify(html));")
    assert "Close…" not in got and "<select" not in got and 'type="date"' not in got
    assert " disabled" in got and "+ Task on this grant" not in got


@needs_node
def test_tick_marks_done_and_undo_puts_the_old_status_back():
    got = _run(_ROWS + r"""
      _tlTick('gT',1,el());
      var afterTick=CALLS.slice();var hidden=ROWS['1'].hidden;
      var undo=ROOT.q['[data-tl-undo]'].kids[0];var ms=TIMERS[TIMERS.length-1][1];
      undo.btn.onclick();
      process.stdout.write(JSON.stringify({afterTick:afterTick,hidden:hidden,ms:ms,calls:CALLS,shown:!ROWS['1'].hidden}));""")
    assert got["afterTick"] == [["setTaskStatus", ["TASK-b", "Done"]]]
    assert got["hidden"] and got["ms"] == 5000
    assert got["calls"][-1] == ["setTaskStatus", ["TASK-b", "Doing"]], "Undo restores the old status"
    assert got["shown"]


@needs_node
def test_undo_after_five_seconds_does_nothing():
    got = _run(_ROWS + r"""
      _tlTick('gT',1,el());
      var undo=ROOT.q['[data-tl-undo]'].kids[0];
      TIMERS[TIMERS.length-1][0]();       // the 5 seconds pass
      undo.btn.onclick();
      process.stdout.write(JSON.stringify({calls:CALLS,gone:!!undo.removed}));""")
    assert got["calls"] == [["setTaskStatus", ["TASK-b", "Done"]]] and got["gone"]


@needs_node
def test_a_reporting_row_asks_for_its_proof():
    got = _run(_ROWS + "_tlTick('gT',2,el());process.stdout.write(JSON.stringify({p:PROOF,c:CALLS}));")
    assert got == {"p": ["RT-1"], "c": []}


@needs_node
def test_a_task_whose_flag_still_fires_asks_first():
    got = _run(_ROWS + r"""
      FIRING={code:'DOC-MOU',label:'No MoU',suppressible:true};
      _tlTick('gT',0,el());
      var before=CALLS.slice(),m=MODALS[0];
      m.q['[data-off]'].onclick();
      var off=CALLS.slice();
      _tlTick('gT',0,el());MODALS[1].q['[data-ok]'].onclick();
      process.stdout.write(JSON.stringify({before:before,title:m.title,off:off,after:CALLS}));""")
    assert got["before"] == [] and "still on" in got["title"]
    assert got["off"] == [["dontFlagDialog", ["DOC-MOU", "mou_link"]]]
    assert got["after"][-1] == ["setTaskStatus", ["TASK-a", "Done"]], "Mark done anyway"


@needs_node
def test_close_needs_a_note():
    got = _run(_ROWS + r"""
      var m=_tlClose('gT',0);m.reason='not_needed';
      m.q['[data-note]'].value='   ';m.q['[data-ok]'].onclick();
      var blank=CALLS.slice(),err=m.q['[data-err]'].textContent;
      m.q['[data-note]'].value='Donor waived it';m.q['[data-ok]'].onclick();
      process.stdout.write(JSON.stringify({blank:blank,err:err,calls:CALLS,hidden:ROWS['0'].hidden}));""")
    assert got["blank"] == [] and "note is required" in got["err"]
    assert got["calls"] == [["closeTask", ["TASK-a", "not_needed", "Donor waived it"]]]
    assert got["hidden"]


@needs_node
def test_owner_and_due_write_through_bulk_task_action():
    got = _run(_ROWS + r"""
      var s=el();s.value='RV';_tlOwner('gT',0,s);
      var d=el();d.value='2027-02-01';_tlDue('gT',2,d);
      _tlEdit('gT',1);
      process.stdout.write(JSON.stringify({calls:CALLS,opened:OPENED}));""")
    assert got["calls"] == [["bulkTaskAction", ["reassign", [{"store": "tasks", "id": "TASK-a"}], "RV"]],
                            ["bulkTaskAction", ["due", [{"store": "reporting", "id": "RT-1"}], "2027-02-01"]]]
    assert got["opened"] == [["Tasks", "TASK-b"]]


@needs_node
def test_a_meeting_or_deadline_row_has_no_tick_and_goes_to_its_box():
    got = _run(r"""
var it=[{store:'meeting',task_id:'MTG-1',text:'Quarterly call',deadline:'2027-01-05'},
        {store:'grant_deadline',task_id:'GD-GR-EXF',text:'Submit Example Labs',deadline:'2027-01-20'}];
var h=taskList({key:'gM',items:it,go:function(r){CALLS.push(['go',[r.store]]);},addTask:function(){},addLabel:'+ Task on this account'});
_tlGo('gM',0);
process.stdout.write(JSON.stringify({h:h,calls:CALLS}));""")
    assert 'aria-label="Mark done"' not in got["h"] and "Close…" not in got["h"] and "Edit" not in got["h"]
    assert got["h"].count("Go ↓") == 2 and "meeting" in got["h"] and "submission deadline" in got["h"]
    assert "+ Task on this account" in got["h"], "the account page (PR 8) names its own add link"
    assert ["go", ["meeting"]] in got["calls"]


@needs_node
def test_the_account_pages_own_stores_tick_through_their_own_rpcs():
    """Cleanup PR (Dec 2026): the account page lists getTodos rows, so a reconcile account task
    ticks through setAccountTaskStatus (its Undo puts the old status back), a follow-up through
    resolveQuestion and the concern through resolveConcern (neither can be undone). An ask has no
    tick: its row opens (o.go)."""
    got = _run(r"""
var items=[{store:'account_tasks',task_id:'AT-1',text:'Call Test Donor',status:'open'},
  {store:'followup',task_id:'Q-1',text:'Reply to Acme Trust',status:'open'},
  {store:'concern',task_id:'CN-1',text:'Donor: update asked',status:'open'},
  {store:'target_gift',task_id:'TG-1',text:'Annual ask',status:'open'}];
var GONE=[];var html=taskList({key:'aT',items:items,go:function(r){GONE.push(r.task_id);}});
_tlTick('aT',0,null);TIMERS.length=0;
var undo=ROOT.q['[data-tl-undo]'].kids[0];undo.querySelector('button').onclick();
_tlTick('aT',1,null);_tlTick('aT',2,null);_tlGo('aT',3);
process.stdout.write(JSON.stringify({calls:CALLS,ticks:(html.match(/Mark done/g)||[]).length,gone:GONE,
  undos:ROOT.q['[data-tl-undo]'].kids.length,toasts:TOASTS}));""")
    assert got["calls"] == [["setAccountTaskStatus", ["AT-1", "done"]], ["setAccountTaskStatus", ["AT-1", "open"]],
                            ["resolveQuestion", ["Q-1", ""]], ["resolveConcern", ["CN-1"]]]
    assert got["ticks"] == 3 and got["gone"] == ["TG-1"]
    assert got["undos"] == 1 and got["toasts"].count(["Done", False]) == 2
