"""The Tasks form's account → grant / contact cascade (FR call, 21 Dec 2026).

The old cascade read `sel.options.length` off pickers that are no longer <select>s, so every
Add / Edit Task threw a TypeError toast and the lists were never narrowed. The maps now carry
every account a name belongs to (form_cascade.py), and the cascade drives the search pickers
through their `_acSet` hook (modules/form_cascade.js).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

import form_cascade
from conftest import PREVIEW_HTML

MODULE = Path(__file__).resolve().parent.parent / "apps_script" / "modules" / "form_cascade.js"


def test_account_map_keeps_every_account_for_a_shared_name():
    rows = [{"grant_name": "Annual grant", "account": "Example Foundation"},
            {"grant_name": "Annual grant", "account": "Acme Trust"},
            {"grant_name": "Annual grant", "account": "Acme Trust"},
            {"grant_name": "Solo", "account": "Sample Corp"},
            {"grant_name": "", "account": "Sample Corp"}]
    assert form_cascade.account_map(rows, "grant_name") == {
        "Annual grant": "Example Foundation, Acme Trust", "Solo": "Sample Corp"}


def test_account_map_splits_a_contacts_account_list():
    rows = [{"full_name": "Asha Example", "account": "Example Foundation, Acme Trust"},
            {"full_name": "Ravi Test", "account": ""}]
    assert form_cascade.account_map(rows, "full_name") == {
        "Asha Example": "Example Foundation, Acme Trust", "Ravi Test": ""}


def test_old_select_cascade_is_gone():
    html = PREVIEW_HTML.read_text()
    assert "sel.options.length" not in html
    assert "_formCascade(cfg);" in html
    assert "wrap._acSet=" in html


def test_add_task_keeps_your_place_after_save():
    html = PREVIEW_HTML.read_text()
    assert "openForm('Tasks',null,function(){_routeKeep();})" in html
    assert "openForm('Tasks',it.task_id||'',function(){_routeKeep();})" in html
    assert "openForm('Tasks',null,function(){route();})" not in html


# --- the JS, under node against fake pickers -------------------------------------------------
_FAKE = """
function picker(){var w={calls:[],_acSet:function(list,clear){w.calls.push({list:list,clear:clear});}};return w;}
var gp=picker(), cp=picker(), listeners={};
var acc={value:'Acme Trust',addEventListener:function(ev,fn){listeners[ev]=fn;}};
var hid={grant:{parentElement:gp},contact:{parentElement:cp},account:acc};
var document={getElementById:function(){return {querySelector:function(s){
  var m=/data-name="(\\w+)"/.exec(s);return m?hid[m[1]]:null;}};}};
var cfg={grantAccounts:{'Annual grant':'Example Foundation, Acme Trust','Solo':'Sample Corp'},
  contactAccounts:{'Asha Example':'Acme Trust','Ravi Test':''},
  fields:[{name:'grant',options:['Annual grant','Solo']},{name:'contact',options:[{value:'Asha Example',label:'Asha'},'Ravi Test']}]};
"""


def _node(js: str) -> dict:
    src = MODULE.read_text() + "\n" + _FAKE + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_cascade_narrows_on_open_without_clearing_then_clears_on_change():
    out = _node("""
      _formCascade(cfg);
      var open={g:gp.calls[0],c:cp.calls[0]};
      acc.value='Sample Corp'; listeners.change();
      acc.value=''; listeners.change();
      console.log(JSON.stringify({open:open, changed:gp.calls[1], cleared:gp.calls[2], contact:cp.calls[1]}));""")
    assert out["open"]["g"] == {"list": ["Annual grant"], "clear": False}
    assert out["open"]["c"] == {"list": [{"value": "Asha Example", "label": "Asha"}], "clear": False}
    assert out["changed"] == {"list": ["Solo"], "clear": True}
    assert out["cleared"] == {"list": ["Annual grant", "Solo"], "clear": True}   # no account: all
    assert out["contact"] == {"list": [], "clear": True}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_cascade_is_a_no_op_on_forms_without_the_maps():
    out = _node("""
      _formCascade({fields:[]}); _formCascade(null);
      console.log(JSON.stringify({g:gp.calls.length}));""")
    assert out == {"g": 0}
