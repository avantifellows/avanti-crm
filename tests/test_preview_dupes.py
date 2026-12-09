"""The duplicates page: per-type tabs, and a bulk merge across groups.

All three record types used to be dumped on one page and merged one group at a time. With ~90
duplicate contact groups outstanding that is ~90 separate confirms, which is why the page went unused
and the duplicates stayed.

The property that matters most here is destructive: a merge DELETES records. So the bulk path must
merge into exactly the keeper each group's radio shows, must count the records it will delete rather
than the groups ticked, and must stop at the first failure instead of ploughing on through a list of
deletions. These run the real functions from Preview.html under node.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile

import pytest

from conftest import PREVIEW_HTML as PREVIEW, preview_js

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_WANT = ("var _DUPCFG=", "function tbTabs(", "function _dupLabel(", "function _dupMeta(",
         "function _dupRight(", "function _dupSel(", "function _dupToggle(", "function _dupBulkBar(",
         "function _dupPlan(")

# A DOM stub: _dupPlan reads each group's chosen keeper from its radio, which is the whole point —
# bulk must merge what the page shows, not a second guess at which record survives.
_STUB = """
var esc=function(s){return String(s==null?'':s);};
var aesc=esc, money=function(v,c){return (c||'')+String(v);};
var _radios={};                                  // name -> checked value (JSON, as in the markup)
var document={querySelector:function(sel){
  var m=sel.match(/name="([^"]+)"/); var v=m?_radios[m[1]]:null;
  return (v==null)?null:{value:v};
}, getElementById:function(){return null;}};   // no bulk-bar element → its own guard returns early
var window=this;
"""


def _run(js: str) -> dict:
    src = _STUB + preview_js(*_WANT) + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}\n--- source ---\n{src}"
    return json.loads(r.stdout)


# Two contact groups: one of three records, one of two.
_DATA = """
window._dupTab='contact';
window._dupData={account:[],grant:[],contact:[
  {signal:'email', key:'a@x.example.org', contacts:[{contact_id:'C1',full_name:'Ann One',primary_email:'a@x.example.org'},
                                            {contact_id:'C2',full_name:'Ann Two',primary_email:'a@x.example.org'},
                                            {contact_id:'C3',full_name:'Ann Three',primary_email:'a@x.example.org'}]},
  {signal:'name',  key:'bob',     contacts:[{contact_id:'C4',full_name:'Bob A'},
                                            {contact_id:'C5',full_name:'Bob B'}]}]};
window._dupSelAll={};
"""


def test_bulk_merges_into_the_keeper_each_group_selected():
    """Which record survives differs group by group, so there is no "keep the oldest" shortcut —
    the plan must come from the radios the user actually set."""
    got = _run(_DATA + """
      _radios['dupc0']='"C2"';       // group 0: keep the SECOND record
      _radios['dupc1']='"C5"';       // group 1: keep the second
      _dupToggle('contact',0,true); _dupToggle('contact',1,true);
      var p=_dupPlan();
      console.log(JSON.stringify({kind:p.kind, rpc:p.cf.rpc,
        plan:p.plan.map(function(x){return {keeper:x.keeper, name:x.keeperName, dups:x.dups};})}));""")
    assert got["kind"] == "contact" and got["rpc"] == "mergeContact"
    assert got["plan"] == [
        {"keeper": "C2", "name": "Ann Two", "dups": ["C1", "C3"]},
        {"keeper": "C5", "name": "Bob B", "dups": ["C4"]},
    ]


def test_an_unselected_group_is_not_touched():
    got = _run(_DATA + """
      _radios['dupc0']='"C1"'; _radios['dupc1']='"C4"';
      _dupToggle('contact',1,true);                 // only the second group
      var p=_dupPlan();
      console.log(JSON.stringify({n:p.plan.length, keeper:p.plan[0].keeper, dups:p.plan[0].dups}));""")
    assert got["n"] == 1 and got["keeper"] == "C4" and got["dups"] == ["C5"]


def test_the_first_record_is_the_keeper_when_no_radio_was_touched():
    """The markup checks the first radio, but the stub returns null for an untouched name — the plan
    must still be safe rather than merging into `undefined` and deleting everything."""
    got = _run(_DATA + """
      _dupToggle('contact',0,true);
      var p=_dupPlan();
      console.log(JSON.stringify({keeper:p.plan[0].keeper, dups:p.plan[0].dups}));""")
    assert got["keeper"] == "C1"
    assert got["dups"] == ["C2", "C3"]


def test_deselecting_removes_the_group_from_the_plan():
    got = _run(_DATA + """
      _radios['dupc0']='"C1"';
      _dupToggle('contact',0,true); _dupToggle('contact',1,true);
      _dupToggle('contact',1,false);
      console.log(JSON.stringify({n:_dupPlan().plan.length}));""")
    assert got["n"] == 1


def test_selection_is_per_type_so_switching_tabs_cannot_merge_the_wrong_records():
    """Accounts, contacts and grants each keep their own selection. A shared one would let a tick on
    the Contacts tab delete an account with the same group index."""
    got = _run(_DATA + """
      _dupToggle('contact',0,true);
      var acct=Object.keys(_dupSel('account')).length, cont=Object.keys(_dupSel('contact')).length;
      console.log(JSON.stringify({account_selected:acct, contact_selected:cont}));""")
    assert got["account_selected"] == 0
    assert got["contact_selected"] == 1


def test_the_group_label_and_meta_differ_per_type():
    got = _run("""
      console.log(JSON.stringify({
        acct:_dupLabel('account',{account_name:'Acme'}),
        cont:_dupLabel('contact',{full_name:'Ann One'}),
        grant:_dupLabel('grant',{grant_name:'',grant_id:'G-1'}),
        acct_meta:_dupMeta('account',{type:'Corporate',domain:'acme.org'}),
        cont_meta:_dupMeta('contact',{primary_email:'a@x.example.org',account:'Acme'}),
        acct_right:_dupRight('account',{donations:3,total:500}),
        cont_right:_dupRight('contact',{})}));""")
    assert got["acct"] == "Acme" and got["cont"] == "Ann One"
    assert got["grant"] == "G-1"                       # falls back to the id when unnamed
    assert "Corporate" in got["acct_meta"] and "acme.org" in got["acct_meta"]
    assert "a@x.example.org" in got["cont_meta"]
    assert got["acct_right"] == "3 don · 500"
    assert got["cont_right"] == ""                      # contacts have no right-hand figure


def test_the_tabs_show_a_count_and_mark_the_current_one():
    got = _run("""
      var h=tbTabs([{key:'account',label:'Accounts',count:2},{key:'contact',label:'Contacts',count:9}],'contact','_dupSetTab');
      console.log(JSON.stringify({
        has_counts:/· 2/.test(h)&&/· 9/.test(h),
        current_is_contact:/bg-teal-700 text-white[^>]*><span>Contacts/.test(h),
        account_not_current:/text-zinc-700[^>]*><span>Accounts/.test(h),
        wires_handler:/_dupSetTab\\('contact'\\)/.test(h)}));""")
    assert got["has_counts"] is True
    assert got["current_is_contact"] is True
    assert got["account_not_current"] is True
    assert got["wires_handler"] is True


def test_the_bulk_bar_counts_records_deleted_not_groups_ticked():
    """"2 groups selected" hides that four records are about to be deleted. The destructive number is
    the one that has to be on screen."""
    html = PREVIEW.read_text()
    i = html.find("function _dupBulkBar(")
    assert i > 0
    body = html[i:i + 1800]
    assert "willMerge" in body and "and deleted" in body
    # counted from the group's member list, less the keeper
    assert "length-1" in body.replace(" ", "")


def test_the_bulk_merge_is_sequential_and_stops_on_the_first_failure():
    """Every RPC runs on one event loop, so firing ~90 merges at once would block the app for
    everyone; and once a merge has failed, continuing would keep deleting records."""
    html = PREVIEW.read_text()
    i = html.find("function _dupBulkMerge(")
    assert i > 0
    body = html[i:i + 2200]
    assert "(function next(){" in body            # one at a time, not Promise.all / forEach(run)
    assert "res.error" in body and "return;" in body
    assert "_confirm(" in body                    # a destructive bulk must be confirmed
    assert "DELETES them" in body
