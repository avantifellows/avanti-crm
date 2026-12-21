"""✓ Done on a single task has to move the counts around it, and stay done.

The optimistic in-place removal only ever touched the DOM row. Everything the page can
re-render FROM still held the task:

  * the account page redraws from the cached `getDonorFull` payload, so a task ticked off came
    back on the next redraw ("the UI removes them but they come back when I toggle back"). It
    ticks through task_list.js now, which marks the cached row itself;
  * the card's "TASKS · 8 open" header was a rendered string — it kept saying 8 over an
    emptied list;
  * a list view re-renders from `window._lv_<key>` on the next keystroke or tab click, and
    its header total / tab counts are recomputed only there.

The Python suite never executes the SPA, so the helpers are lifted out of Preview.html by
name and run under node against fake DOM nodes.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile

import pytest

from conftest import PREVIEW_HTML as PREVIEW, preview_js  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_WANT = ("function _taskIsOpen(", "function _tcSync(", "function _lvDrop(")

# Enough of a DOM for the two helpers: a card that reports N .task-row children and hands
# back stub nodes for its count/body, and a row that "closes" to a given table.
_FAKE = """
var _TC_EMPTY='EMPTY-STATE';
function fakeCard(n){
  var count={textContent:'· 8 open'}, body={innerHTML:'rows'};
  return {count:count, body:body,
    querySelectorAll:function(){return {length:n};},
    querySelector:function(s){return s==='[data-tc-count]'?count:(s==='[data-tc-body]'?body:null);}};
}
function fakeRow(tableId){return {closest:function(s){return s==='table'?(tableId?{id:tableId}:null):null;}};}
"""


def _run(js: str) -> dict:
    src = preview_js(*_WANT) + "\n" + _FAKE + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}\n--- source ---\n{src}"
    return json.loads(r.stdout)


def test_task_is_open():
    out = _run("""console.log(JSON.stringify({
      blank:_taskIsOpen({}), open:_taskIsOpen({status:'open'}),
      done:_taskIsOpen({status:'done'}), cased:_taskIsOpen({status:'Done'}),
      dismissed:_taskIsOpen({status:'dismissed'})}));""")
    assert out == {"blank": True, "open": True, "done": False, "cased": False, "dismissed": False}


def test_card_count_follows_the_rows():
    out = _run("""
    var some=fakeCard(3), none=fakeCard(0);
    _tcSync(some); _tcSync(none); _tcSync(null);   // null = nothing to sync, must not throw
    console.log(JSON.stringify({
      some_count:some.count.textContent, some_body:some.body.innerHTML,
      none_count:none.count.textContent, none_body:none.body.innerHTML}));""")
    assert out["some_count"] == " · 3 open", "the header count must re-derive from the rows left"
    assert out["some_body"] == "rows"
    assert out["none_count"] == "", "an emptied card must not still claim N open"
    assert out["none_body"] == "EMPTY-STATE"


def test_lv_drop_flags_the_item_and_refilters():
    """The engine's stored row is FLAGGED, not spliced — `_uid` handlers index into that list."""
    out = _run("""
    var calls=0;
    global.window={_lv_nd:[{task_id:'T1',store:'tasks'},{task_id:'T2',store:'tasks'},
                           {task_id:'T1',store:'reporting'}],
                   _lvFilt_nd:function(){calls++;}};
    var mine=function(r){return r.task_id==='T1'&&r.store==='tasks';};
    var hit=_lvDrop(fakeRow('nd_tbl'),mine);
    var missed=_lvDrop(fakeRow('nd_tbl'),function(r){return r.task_id==='NOPE';});
    var offEngine=_lvDrop(fakeRow(null),mine);            // a card row, not a list view
    var unknownTable=_lvDrop(fakeRow('someDiv'),mine);    // a table that isn't an engine table
    console.log(JSON.stringify({
      hit:hit, missed:missed, offEngine:offEngine, unknownTable:unknownTable,
      calls:calls, gone:window._lv_nd.map(function(r){return r._lvGone?1:0;}),
      len:window._lv_nd.length}));""")
    assert out["hit"] is True and out["calls"] == 1, "a hit must re-filter exactly once"
    assert out["gone"] == [1, 0, 0], "only the ticked task is gone (store is part of its identity)"
    assert out["len"] == 3, "the item must be flagged, never spliced out of the list"
    assert out["missed"] is False and out["offEngine"] is False and out["unknownTable"] is False


def test_done_marks_the_cached_payload_and_the_engine_skips_gone_rows():
    """Static wiring: the pieces the node fakes can't reach."""
    html = PREVIEW.read_text()
    i = html.find("function _taskDone(")
    assert i > 0
    body = html[i:i + 2200]
    assert "_lvDrop(row,mine)" in body and "_tcSync(card)" in body
    assert "if(r._lvGone)return false;" in html, "the list engine must skip rows removed in place"
    # the card reads the same open-flag, or a done task returns on the next redraw
    j = html.find("function _tasksCard(")
    assert j > 0 and "filter(_taskIsOpen)" in html[j:j + 900]
    # The account page ticks through task_list.js (cleanup PR, Dec 2026). Its rows ARE the cached
    # getDonorFull todos, and a tick marks the row itself done, so a redraw keeps it closed.
    acct = (PREVIEW.parent / "modules" / "account_page.js").read_text()
    tl = (PREVIEW.parent / "modules" / "task_list.js").read_text()
    assert "taskList({key:'dTasks',items:acctT.items" in acct and "_aAccountTasks(todos," in acct
    assert "r.status='Done';_tlHide(key,i,true);" in tl
