"""Giving's ▸ drawer (Dec 2026): the viewed entity's grants only, four year columns ending one year
AFTER the viewed one, and each column read from the grant's own book.

AF India books fiscal years, AF USA calendar years, so AF India FY27 pairs with AF USA CY26 (the
pairing the page's year picker uses). The drawer used one shared year number, which put a USA
grant's CY27 money under FY27; and it listed every entity, so a donor on AF India showed its US
grants too. Rendered under node with the clock pinned to 9 Dec 2026 (FY27 / CY2026 current).
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess
import tempfile

import pytest

from conftest import preview_js

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

VIEW = pathlib.Path(__file__).parent.parent / "apps_script" / "modules" / "giving_view.js"

_STUBS = r"""
var _RealDate=Date; Date=function(){return new _RealDate('2026-12-09T12:00:00Z');}; Date.now=function(){return new _RealDate('2026-12-09T12:00:00Z').getTime();};
var window=globalThis; var _EL={};
function _mk(id){return _EL[id]=_EL[id]||{id:id,innerHTML:'',textContent:'',_h:true,hasAttribute:function(){return this._h;},setAttribute:function(){this._h=true;},removeAttribute:function(){this._h=false;}};}
var document={getElementById:_mk,querySelectorAll:function(){return [];}};
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function money(n,c){n=+n||0;return (c==='USD'?'$':'₹')+n;}
function _who(v){return v||'';}
function _gcodeTag(c){return '';}
function go(){}
var _PAYLOAD=null; function run(m,a,cb){cb(_PAYLOAD);}
"""

PAYLOAD = {"grants": [
    {"grant_id": "IN-1", "grant_name": "India grant", "entity": "AF India", "currency": "INR", "status": "Signed",
     "fy25_amount": "25", "fy26_amount": "26", "fy27_amount": "27", "fy28_amount": "28"},
    {"grant_id": "US-1", "grant_name": "USA grant", "entity": "AF USA", "currency": "USD", "status": "Signed",
     "fy25_amount": "125", "fy26_amount": "126", "fy27_amount": "127", "fy28_amount": "128"},
], "by_year": [], "totals_by_currency": []}


def _drawer(ent: str, back: int = 0) -> str:
    js = (_STUBS + preview_js("function _yLabel(", "function _fyLabel(", "function gnum(",
                              "var _GF_FALLBACK=", "function _gfBucket(", "function statusPill(")
          + "\n" + VIEW.read_text()
          + f"\n_PAYLOAD={json.dumps(PAYLOAD)};window.CUR_ENT={json.dumps(ent)};window.CUR_DSH_BACK={back};"
          + "_dshExpand('r1','ACC-CIT');process.stdout.write(JSON.stringify(_EL['bc_r1'].innerHTML));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _table(html: str):
    t = html[html.index("<thead>"):html.index("</table>")]
    heads = [re.sub(r"<[^>]+>", "", h).strip() for h in re.findall(r"<th[ >].*?</th>", t)]
    rows = [[re.sub(r"<[^>]+>", "", c).strip() for c in re.findall(r"<td[ >].*?</td>", r, re.S)]
            for r in re.findall(r"<tr[ >](?:(?!</tr>).)*?<td.*?</tr>", t, re.S)]
    return heads, rows


def test_india_view_shows_only_india_grants_and_one_year_ahead():
    heads, rows = _table(_drawer("AF India"))
    assert heads[-4:] == ["FY25", "FY26", "FY27", "FY28"]
    assert [r[0] for r in rows] == ["India grant →"]
    assert rows[0][-4:] == ["₹25", "₹26", "₹27", "₹28"]
    assert "AF India grants" in _drawer("AF India")


def test_usa_view_reads_the_calendar_year_book():
    heads, rows = _table(_drawer("AF USA"))
    # CY2026 is current for AF USA (it pairs with India's FY27); the forward year is 2027.
    assert heads[-4:] == ["CY24", "CY25", "CY26", "CY27"]
    assert [r[0] for r in rows] == ["USA grant →"]
    assert rows[0][-4:] == ["—", "$125", "$126", "$127"]


def test_next_year_view_steps_every_column_forward():
    heads, _ = _table(_drawer("AF India", back=-1))
    assert heads[-4:] == ["FY26", "FY27", "FY28", "FY29"]


def test_period_columns_pair_india_fy_with_usa_cy():
    js = (_STUBS + preview_js("function _yLabel(", "function _fyLabel(") + "\n" + VIEW.read_text()
          + "\nprocess.stdout.write(JSON.stringify(_dshPeriodCols(['AF India','AF USA'],0)));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    cols = json.loads(subprocess.run(["node", f.name], capture_output=True, text=True, check=True).stdout)
    assert cols == [{"AF India": 25, "AF USA": 24}, {"AF India": 26, "AF USA": 25},
                    {"AF India": 27, "AF USA": 26}, {"AF India": 28, "AF USA": 27}]
