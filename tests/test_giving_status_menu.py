"""Clicking a grant's stage on the Giving sheet opens the status list, grouped by stage.

_shOpen kept its own fixed list of stages. When Prospecting became a stage (Dec 2026) that list did
not get it, so sorting Qualified lead into its group threw, and the list opened for no grant at all.
"""
from __future__ import annotations

import json
import shutil
import subprocess

import pytest

import grant_funnel
from conftest import preview_js
from test_giving_cell_click import SHEET

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

GROUPS = {
    "Committed": ["Approved", "Signed", "Grant Complete / Ended"],
    "Pipeline": ["Renewal due", "Sent", "Final stages of approval"],
    "Cultivation": ["In conversation", "Concept note"],
    "Prospecting": ["Qualified lead", "Outreach made"],
    "Off the sheet": ["Rejected", "Deprioritized", "On hold"],
}
STATUSES = [s for group in GROUPS.values() for s in group]

_DOM = r"""
var window=globalThis,document={createElement:function(){return {focus:function(){}};}};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
// Click the stage of a grant at `status`; the list that opens, as {groups:[[label,[values]]], selected}.
function menu(status){
  window._dashData={pipeline:{'AF India':{grants:[{grant_id:'G-TEST1',status:status}]}}};
  _shSetOpts('INR');
  var opened=null,at={'data-id':'G-TEST1','data-f':'status'};
  _shOpen({getAttribute:function(k){return at[k];},replaceWith:function(c){opened=c;}});
  var h=opened.innerHTML,groups=[],sel=/value="([^"]*)" selected/.exec(h);
  h.replace(/<optgroup label="([^"]*)">(.*?)<\/optgroup>/g,function(_,l,o){
    groups.push([l,(o.match(/value="[^"]*"/g)||[]).map(function(v){return v.slice(7,-1);})]);});
  return {groups:groups,selected:sel&&sel[1]};}
"""


def _node(tmp_path, js: str):
    f = tmp_path / "menu.js"
    f.write_text("\n".join([_DOM, preview_js("var _GF_FALLBACK=", "function _gfBucket("), SHEET.read_text(), js]))
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_these_are_all_the_statuses_a_grant_can_have():
    import server
    assert sorted(STATUSES) == sorted(server.ENUMS["grant_status"])
    assert {s.lower() for s in GROUPS["Prospecting"]} == grant_funnel.PROSPECTING


def test_the_list_opens_from_every_status_with_each_status_in_its_group(tmp_path):
    out = _node(tmp_path, f"console.log(JSON.stringify({json.dumps(STATUSES)}.map(menu)));")
    for status, m in zip(STATUSES, out, strict=True):
        assert m["selected"] == status
        assert [label for label, _ in m["groups"]] == list(GROUPS)
        assert {label: sorted(v) for label, v in m["groups"]} == {k: sorted(v) for k, v in GROUPS.items()}


def test_a_stage_the_list_does_not_know_still_shows(tmp_path):
    out = _node(tmp_path, """var real=_shLane;
      _shLane=function(g){return g.status==='Sent'?'brand_new':real(g);};
      console.log(JSON.stringify(menu('Sent')));""")
    assert out["groups"][-1] == ["brand_new", ["Sent"]]
    assert sorted(s for _, v in out["groups"] for s in v) == sorted(STATUSES)
    assert out["selected"] == "Sent"
