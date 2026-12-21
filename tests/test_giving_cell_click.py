"""A click anywhere in an editable Giving cell edits it; it does not open the grant.

An empty editable value is a faint — of about 11×16 px in a cell several times that size. A click
on the rest of the cell fell through to the row's onclick, which opens the grant (or expands the
account), so "clicking the dash" seemed to open the grant instead of editing (FR call, 21 Dec
2026). Rows now ask _shCell first.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

SHEET = Path(__file__).resolve().parent.parent / "apps_script" / "modules" / "giving_sheet.js"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# Just enough DOM: a td with optional class / .she child / open editor; a target inside it.
_FAKE = """
function td(opts){var clicked=0;var she=opts.she?{click:function(){clicked++;}}:null;
  var t={classList:{contains:function(c){return c===opts.cls;}},
    querySelector:function(s){if(s==='.she')return she;if(s==='select,input,textarea')return opts.editor?{}:null;return null;},
    clicks:function(){return clicked;}};return t;}
function ev(cell){return {target:{closest:function(s){return s==='td'?cell:null;}}};}
"""


def _node(js: str) -> dict:
    src = SHEET.read_text() + "\n" + _FAKE + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_click_in_an_editable_cell_opens_its_editor():
    out = _node("""var c=td({she:true});var r=_shCell(ev(c));
      console.log(JSON.stringify({handled:r, clicks:c.clicks()}));""")
    assert out == {"handled": True, "clicks": 1}


def test_other_cells_still_open_the_row():
    out = _node("""
      var plain=td({}), name=td({cls:'gname',she:true});
      console.log(JSON.stringify({plain:_shCell(ev(plain)), name:_shCell(ev(name)), nameClicks:name.clicks(),
        none:_shCell({target:{closest:function(){return null;}}}), noev:_shCell(null)}));""")
    assert out == {"plain": False, "name": False, "nameClicks": 0, "none": False, "noev": False}


def test_a_cell_with_its_editor_open_keeps_the_page():
    out = _node("""var c=td({editor:true});
      console.log(JSON.stringify({handled:_shCell(ev(c)), clicks:c.clicks()}));""")
    assert out == {"handled": True, "clicks": 0}


def test_rows_ask_the_cell_first():
    js = SHEET.read_text()
    assert """onclick="if(!_shCell(event))'+to+'\"""" in js
    assert """onclick="if(!_shCell(event))go(\\'grant\\'""" in js
