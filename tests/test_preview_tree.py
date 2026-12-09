"""The Donor Files TREE actually rendering.

Written because it did not. The search fix renamed `var q` to `var toks` in `_dfDrawTree` and left one
later use of `q` behind — `var open=q?' open':''` — which runs on EVERY render, not only when
searching. So the whole tree view threw `ReferenceError: q is not defined` and sat on "loading…"
forever. It shipped to prod because the list view was verified and the tree was not.

`node --check` cannot catch this: an undefined identifier is a runtime error, not a parse error. The
only thing that catches it is running the function. So this stubs the leaf helpers and the DOM, calls
`_dfDrawTree` for real, and asserts on the HTML it produces.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile

import pytest

from conftest import preview_js

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_WANT = ("var _LVHAY=new WeakMap();", "function _lvHay(", "function _lvMatchQ(", "function _lvTokens(",
         "function _dfGrantLabel(", "function _dfDrawTree(", "function _dfWatchOpen(",
         "function _dfRegroups(")

# Only the leaf rendering and the DOM are stubbed. Everything the test is about — the filtering, the
# donor → grant → type grouping, the branch labels, the open/closed state — is the real code.
_STUB = """
var esc=function(s){return String(s==null?'':s);};
var _captured='';
var setView=function(h){_captured=h;};
var busy=function(){};
var _DF_ISDUP=function(r){return (r&&r.review_status)==='Duplicate — delete';};
var _dfLeaf=function(r){return '<div class="leaf">'+esc(r.name)+'</div>';};
var _dfDupBtn=function(){return '';};
var _dfToggle=function(){return '';};
var _openEventInContacts=function(){};
// The search box MUST exist. A stub returning null hid a second dangling `q`: the focus-restore line
// reads `if(qi&&q)`, and with `qi` null the `&&` short-circuits before `q` is ever evaluated — so the
// tests passed while the tree still threw for a real user, who has the input on screen.
var _focused=0, _selRange=null;
var _dfTreeQ={value:'', focus:function(){_focused++;}, setSelectionRange:function(a,b){_selRange=[a,b];}};
// Branches the "DOM" holds after a render, so _dfWatchOpen has something real to read.
var _details=[];
var document={getElementById:function(id){return id==='dfTreeQ'?_dfTreeQ:null;},
              querySelector:function(){return null;},
              querySelectorAll:function(){return _details;}};
var window=this;
var _scrolledTo=null;
window.scrollY=0;
window.scrollTo=function(x,y){_scrolledTo=y;};
// Stand-in for the user opening a branch: mirrors what <details> does on click.
function _openBranch(k){
  var el={open:true, _k:k, getAttribute:function(){return this._k;}, addEventListener:function(){}};
  _details.push(el); if(typeof _dfWatchOpen==='function')_dfWatchOpen(); return el;
}
"""

_ROWS = """
window._dfRows=[
  {file_id:'F1', donor:'Northwind', name:'Phase 1 UC.pdf', type_section:'Utilization Certificate',
   grant_id:'NOR-G1', grant_name:'FY 2023-24 to FY 2024-25 - Gurukul Phase 1', match:'Matched'},
  {file_id:'F2', donor:'Northwind', name:'Phase 2 proposal.pdf', type_section:'Proposal & Budget',
   grant_id:'NOR-G2', grant_name:'FY 2025-26 to FY 2028-29 - Gurukul Phase 2', match:'Matched'},
  {file_id:'F3', donor:'Northwind', name:'A copy.pdf', type_section:'Photos',
   grant_id:'NOR-G2', grant_name:'FY 2025-26 to FY 2028-29 - Gurukul Phase 2', match:'Matched',
   review_status:'Duplicate — delete'},
  {file_id:'F4', donor:'Lakeview', name:'Mentorship deck.pdf', type_section:'Programme Materials',
   grant_id:'LKV-1', grant_name:'Inspire and Enable', match:'Matched'}];
"""


def _run(js: str) -> dict:
    src = _STUB + preview_js(*_WANT) + "\n" + _ROWS + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}"
    return json.loads(r.stdout)


def test_the_tree_renders_at_all():
    """The regression: this threw ReferenceError and the view stayed on "loading…" forever."""
    got = _run("""_dfDrawTree();
      console.log(JSON.stringify({len:_captured.length, has_donor:_captured.indexOf('Northwind')>=0}));""")
    assert got["len"] > 200
    assert got["has_donor"] is True


def test_grant_branches_carry_the_period_led_label():
    """The point of the period prefix: the branch text is what a person scans, and the tree sorts
    those labels, so Phase 1 must appear before Phase 2."""
    got = _run("""_dfDrawTree();
      var p1=_captured.indexOf('FY 2023-24 to FY 2024-25 - Gurukul Phase 1');
      var p2=_captured.indexOf('FY 2025-26 to FY 2028-29 - Gurukul Phase 2');
      console.log(JSON.stringify({p1:p1, p2:p2, in_order:p1>=0&&p2>=0&&p1<p2}));""")
    assert got["p1"] >= 0 and got["p2"] >= 0
    assert got["in_order"] is True


def test_a_search_matches_across_fields_and_opens_the_branches():
    """The tree had the same contiguous-match bug as the list: "northwind gurukul" spans the donor and
    the grant name, so it could never match. A search also expands the branches — that expansion is
    the line the rename broke."""
    got = _run("""
      window._dfQ='northwind gurukul'; _dfDrawTree();
      var multi=_captured;
      window._dfQ='"gurukul phase 1"'; _dfDrawTree();
      var phrase=_captured;
      window._dfQ='peanut'; _dfDrawTree();
      var none=_captured;
      window._dfQ=''; _dfDrawTree();
      console.log(JSON.stringify({
        multi_word_found:multi.indexOf('Phase 1 UC.pdf')>=0,
        branches_open:/<details[^>]* open/.test(multi),
        phrase_found:phrase.indexOf('Phase 1 UC.pdf')>=0,
        phrase_excludes_other:phrase.indexOf('Phase 2 proposal.pdf')<0,
        no_match_has_no_leaf:none.indexOf('Phase 1 UC.pdf')<0,
        blank_closed:!/<details[^>]* open/.test(_captured)}));""")
    assert got["multi_word_found"] is True
    assert got["branches_open"] is True
    assert got["phrase_found"] is True and got["phrase_excludes_other"] is True
    assert got["no_match_has_no_leaf"] is True
    assert got["blank_closed"] is True


def test_a_marked_duplicate_is_hidden_until_asked_for():
    got = _run("""
      window._dfQ=''; window._dfShowDup=false; _dfDrawTree();
      var hidden=_captured.indexOf('A copy.pdf')<0;
      window._dfShowDup=true; _dfDrawTree();
      var shown=_captured.indexOf('A copy.pdf')>=0;
      console.log(JSON.stringify({hidden:hidden, shown:shown}));""")
    assert got["hidden"] is True
    assert got["shown"] is True


def test_the_search_box_keeps_focus_and_the_caret_while_typing():
    """This line is why the first fix was incomplete. `if(qi&&q)` short-circuits when the input is
    absent, so a stub returning null let the tests pass while a real user — who HAS the box on screen —
    still hit `ReferenceError: q is not defined` on every render of the Donor Files tree."""
    got = _run("""
      window._dfQ='northwind'; _dfTreeQ.value='northwind'; _focused=0;
      _dfDrawTree();
      var searched={focused:_focused, caret:_selRange};
      window._dfQ=''; _dfTreeQ.value=''; _focused=0;
      _dfDrawTree();
      console.log(JSON.stringify({searched:searched, focused_when_blank:_focused}));""")
    # a full re-render replaces the input, so typing must not lose focus or jump the caret
    assert got["searched"]["focused"] == 1
    assert got["searched"]["caret"] == [9, 9]        # caret parked at the end of "northwind"
    assert got["focused_when_blank"] == 0            # nothing typed → don't steal focus


def test_a_superseded_revision_is_hidden_from_the_folder_by_default():
    """The whole point of marking an old draft is that the folder shows the final version, so it has
    to DROP OUT of the default listing rather than merely carry a label. One helper backs both the
    list filter and the tree, so this pins the real `_DF_ISDUP` — the tree tests above stub it out.
    """
    src = preview_js("var _DF_DUP_STATUS=", "var _DF_OLD_STATUS=", "function _DF_ISDUP(")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src + """
console.log(JSON.stringify({
  copy:      _DF_ISDUP({review_status:'Duplicate — delete'}),
  old:       _DF_ISDUP({review_status:'Deprecated version'}),
  keeper:    _DF_ISDUP({review_status:'Keep (canonical)'}),
  reviewed:  _DF_ISDUP({review_status:'Reviewed'}),
  untouched: _DF_ISDUP({review_status:''}),
  missing:   _DF_ISDUP({}) }));""")
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    got = json.loads(r.stdout)
    assert got["copy"] is True and got["old"] is True          # both hidden
    assert not any(got[k] for k in ("keeper", "reviewed", "untouched", "missing"))


def _run_plain(js: str, *decls: str) -> dict:
    src = preview_js(*decls) + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_folder_filter_reads_the_directory_not_the_file():
    got = _run_plain("""console.log(JSON.stringify({
        nested:_dfFolder({orig_path:'/ACME INS/Yr 2 (2021-22)/MoUs and FY docs/sign bills/71 invoice.pdf'}),
        top:_dfFolder({orig_path:'/Acme Corp/MoU.docx'}),
        trailing_slash:_dfFolder({orig_path:'/Acme Corp/Reports/'}),
        none:_dfFolder({}),
        blank:_dfFolder({orig_path:''})}));""", "function _dfFolder(")
    assert got["nested"] == "sign bills"
    assert got["top"] == "Acme Corp"
    assert got["trailing_slash"] == "Acme Corp"          # the trailing slash is not a folder name
    assert got["none"] == "" and got["blank"] == ""


def test_the_tag_filter_groups_the_id_carrying_tags():
    """`dup-of:<id>` and `superseded-by:<id>` are unique per file. Left ungrouped they would fill the
    filter with hundreds of one-file options instead of two useful ones."""
    got = _run_plain("""console.log(JSON.stringify({
        compound:_dfTags({tag:'dup-of:1AbC; model-disagreement'}),
        superseded:_dfTags({tag:'superseded-by:1XyZ'}),
        plain:_dfTags({tag:'pii-delete-from-drive'}),
        spacing:_dfTags({tag:'  low-confidence-promote ;  dup-of:9 '}),
        empty:_dfTags({tag:''}),
        missing:_dfTags({})}));""", "function _dfTags(")
    assert got["compound"] == ["dup-of", "model-disagreement"]
    assert got["superseded"] == ["superseded-by"]
    assert got["plain"] == ["pii-delete-from-drive"]
    assert got["spacing"] == ["low-confidence-promote", "dup-of"]
    assert got["empty"] == [] and got["missing"] == []


def _run_plain(js: str, *decls: str) -> dict:
    """Run named helpers straight from Preview.html, with no DOM and no fixture rows."""
    src = preview_js(*decls) + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_folder_filter_reads_the_directory_not_the_file():
    got = _run_plain("""console.log(JSON.stringify({
        nested:_dfFolder({orig_path:'/ACME INS/Yr 2 (2021-22)/MoUs and FY docs/sign bills/71 inv.pdf'}),
        top:_dfFolder({orig_path:'/Acme Corp/MoU.docx'}),
        trailing_slash:_dfFolder({orig_path:'/Acme Corp/Reports/'}),
        none:_dfFolder({}),
        blank:_dfFolder({orig_path:''})}));""", "function _dfFolder(")
    assert got["nested"] == "sign bills"
    assert got["top"] == "Acme Corp"
    assert got["trailing_slash"] == "Acme Corp"     # a trailing slash is not a folder name
    assert got["none"] == "" and got["blank"] == ""


def test_the_tag_filter_groups_the_id_carrying_tags():
    """`dup-of:<id>` and `superseded-by:<id>` are unique per file. Ungrouped they would fill the
    filter with hundreds of one-file options instead of two useful ones."""
    got = _run_plain("""console.log(JSON.stringify({
        compound:_dfTags({tag:'dup-of:1AbC; model-disagreement'}),
        superseded:_dfTags({tag:'superseded-by:1XyZ'}),
        plain:_dfTags({tag:'pii-delete-from-drive'}),
        spacing:_dfTags({tag:'  low-confidence-promote ;  dup-of:9 '}),
        empty:_dfTags({tag:''}),
        missing:_dfTags({})}));""", "function _dfTags(")
    assert got["compound"] == ["dup-of", "model-disagreement"]
    assert got["superseded"] == ["superseded-by"]
    assert got["plain"] == ["pii-delete-from-drive"]
    assert got["spacing"] == ["low-confidence-promote", "dup-of"]
    assert got["empty"] == [] and got["missing"] == []


def test_the_copies_toggle_reflects_its_own_state_in_list_mode():
    """The reported bug. The filter always worked — 6,686 rows became 6,747, exactly the 61 hidden
    files — but in list mode the button hardcoded its active state to false and nothing repainted the
    header, so it looked completely dead."""
    got = _run_plain("""
      var _checked=false;
      var document={getElementById:function(id){return id==='df_dup'?{checked:_checked}:null;}};
      var window={_dfShowDup:false};
      var _DF_DUP_STATUS='Duplicate — delete', _DF_OLD_STATUS='Deprecated version';
      var off=_dfDupBtn('list');
      _checked=true;
      var on=_dfDupBtn('list');
      window._dfShowDup=true;
      var treeOn=_dfDupBtn('tree');
      console.log(JSON.stringify({
        list_off_is_plain:off.indexOf('amber')<0,
        list_on_is_active:on.indexOf('amber')>=0,
        tree_on_is_active:treeOn.indexOf('amber')>=0,
        has_id:on.indexOf('id="dfDupBtn"')>=0,
        list_repaints:off.indexOf('_dfSyncDupBtn()')>=0}));""", "function _dfDupBtn(")
    assert got["list_off_is_plain"] is True
    assert got["list_on_is_active"] is True      # the whole bug: this was always false
    assert got["tree_on_is_active"] is True
    assert got["has_id"] is True                 # so it can repaint itself
    assert got["list_repaints"] is True


def test_an_open_branch_stays_open_across_a_redraw():
    """The AF USA ops lead's biggest daily friction: every <details> was rebuilt with `open` set only while a
    search was active, so marking ONE file Reviewed collapsed every donor/grant/type folder and she
    re-clicked the whole path — on every file."""
    got = _run("""
      _dfDrawTree();                                   // first paint: all shut
      var before=/<details[^>]* open/.test(_captured);
      _openBranch('Northwind');                        // she opens a donor
      _dfDrawTree();                                   // ...then edits a file
      console.log(JSON.stringify({
        shut_at_first_paint:before,
        northwind_reopened:/<details data-k="Northwind" open/.test(_captured),
        others_still_shut:!/<details data-k="Lakeview" open/.test(_captured)}));""")
    assert got["shut_at_first_paint"] is False
    assert got["northwind_reopened"] is True
    assert got["others_still_shut"] is True, "reopening must be per-branch, not open-everything"


def test_every_branch_carries_a_stable_key():
    """The key is what survives the rebuild; without it there is nothing to match a branch against."""
    got = _run("""_dfDrawTree();
      console.log(JSON.stringify({
        donor:_captured.indexOf('data-k="Northwind"')>=0,
        grant:_captured.indexOf('data-k="Northwind|FY 2023-24 to FY 2024-25 - Gurukul Phase 1"')>=0,
        type:_captured.indexOf('data-k="Northwind|FY 2023-24 to FY 2024-25 - Gurukul Phase 1|Utilization Certificate"')>=0}));""")
    assert got == {"donor": True, "grant": True, "type": True}


def test_a_closed_branch_does_not_come_back_open():
    """Closing must stick too, or the state is just 'everything I ever opened'."""
    got = _run("""
      var el=_openBranch('Northwind');
      _dfDrawTree();
      var opened=/<details data-k="Northwind" open/.test(_captured);
      el.open=false; _dfWatchOpen();                   // she closes it again
      _dfDrawTree();
      console.log(JSON.stringify({opened:opened,
        closed_stays_closed:!/<details data-k="Northwind" open/.test(_captured)}));""")
    assert got["opened"] is True and got["closed_stays_closed"] is True


def test_a_search_still_opens_everything():
    """The pre-existing behaviour the fix must not trample."""
    got = _run("""window._dfQ='northwind'; _dfDrawTree();
      console.log(JSON.stringify({open:/<details[^>]*data-k="Northwind" open/.test(_captured)}));""")
    assert got["open"] is True


def test_only_a_grant_or_type_change_moves_a_row_between_branches():
    """Which is why everything else — Reviewed above all — patches the one row instead of redrawing.
    The tree groups donor → grant → type; nothing else can change where a row belongs."""
    got = _run("""console.log(JSON.stringify({
        grant:_dfRegroups('grant_id'), type:_dfRegroups('type_section'),
        review:_dfRegroups('review_status'), subtype:_dfRegroups('sub_type'),
        fy:_dfRegroups('fy'), notes:_dfRegroups('notes'), tag:_dfRegroups('tag')}));""")
    assert got["grant"] is True and got["type"] is True
    assert not any(got[k] for k in ("review", "subtype", "fy", "notes", "tag"))


def test_the_file_name_column_has_a_real_width():
    """It was `flex-1 min-w-0` — "whatever is left over" — so every control added to the row stole
    from it, until Acme Inc.'s only file rendered with no visible name at all. A fixed width means
    the row scrolls sideways instead of crushing the one column people actually read."""
    import pathlib
    import re
    html = (pathlib.Path(__file__).resolve().parent.parent / "apps_script" / "Preview.html").read_text()
    leaf = html[html.index("function _dfLeaf("):]
    leaf = leaf[:leaf.index("\nfunction ")]
    # the CLASS, not the word — the comment above the row explains the old bug by name
    assert 'class="flex-1 min-w-0' not in leaf, "the name must not be the leftover column again"
    m = re.search(r"w-\[(\d+)rem\] shrink-0 break-words", leaf)
    assert m, "the name span needs a fixed width, and must wrap rather than truncate"
    assert int(m.group(1)) >= 20, "about 50 characters at text-sm — 22rem"
    assert "truncate" not in leaf.split("+link+")[0].split("<span")[-1], \
        "the end of a filename carries the year and the version — do not hide it"
    # the header must use the SAME width or the columns stop lining up
    assert html.count('w-[%srem]' % m.group(1)) >= 2


def test_the_tree_scrolls_rather_than_squeezing():
    """A 44rem name plus the controls is wider than a laptop, so the pane scrolls — and the header
    scrolls WITH the rows, or the columns drift apart as you go sideways."""
    import pathlib
    html = (pathlib.Path(__file__).resolve().parent.parent / "apps_script" / "Preview.html").read_text()
    i = html.index("setView(head+'<div class=\"overflow-x-auto")
    block = html[i:i + 400]
    assert "cols" in block and "w-max min-w-full" in block


def test_a_grant_id_with_no_grant_behind_it_says_so():
    """74 files still point at AFU-EXF, a mirror grant that no longer exists. Showing the bare code
    reads as "the name is missing" — it is what prompted the question — when the real story is that
    the grant is gone."""
    got = _run("""
      window._dfRows=[{file_id:'X', donor:'D', name:'a.pdf', grant_id:'AFU-EXF', grant_name:'',
                       type_section:'Report / Update', match:'Matched'}];
      _dfDrawTree();
      console.log(JSON.stringify({has_note:_captured.indexOf('AFU-EXF — no such grant in the CRM')>=0}));""")
    assert got["has_note"] is True


def test_a_named_grant_is_unaffected():
    got = _run("""
      window._dfRows=[{file_id:'X', donor:'D', name:'a.pdf', grant_id:'G1',
                       grant_name:'FY 2025-26 - Real Grant', type_section:'Report / Update', match:'Matched'}];
      _dfDrawTree();
      console.log(JSON.stringify({name:_captured.indexOf('FY 2025-26 - Real Grant')>=0,
                                  no_note:_captured.indexOf('no such grant')<0}));""")
    assert got["name"] is True and got["no_note"] is True
