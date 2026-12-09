"""Every Giving filter is multi-select (2026-09-10), and the Institution/account type
is one of them.

The state and the widget are the SHARED ones — `window._lvMulti_dsh_<field>` driven by
`_lvPill` / `_lvMsToggle`, the module `_renderListView` uses — so what is bespoke to Giving,
and what this pins, is the predicate over that state:

  * selections WITHIN one field are OR'd (Approved + Signed shows both),
  * fields are AND'd (…then + CSR narrows to the CSR ones),
  * a comma-joined cell (cost centre, reporting frequency) matches on a TOKEN,
  * and the fields the individual / no-grant-organisation rows also carry (`any:true`) filter
    those tables instead of emptying them.

Runs the shipped JS in node. `_DSH_GFIELDS` can't be pulled by `preview_js` (its array of
object literals defeats the brace scanner), so the harness supplies a stand-in — and the
regex guards below fail if the shipped list stops matching its shape.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile

import pytest

from conftest import PREVIEW_HTML as PREVIEW, preview_js

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# Stand-in for the shipped _DSH_GFIELDS — the fields these cases exercise. Guarded below.
HARNESS = """
var window=globalThis;                 // the shipped code reads state off window
var _DSH_GFIELDS=[{f:'status'},{f:'grant_type',any:true},{f:'type',any:true},
                  {f:'cost_centre',list:true}];
var _DSH_LIST={},_DSH_ANYROW={};
_DSH_GFIELDS.forEach(function(x){if(x.list)_DSH_LIST[x.f]=1;if(x.any)_DSH_ANYROW[x.f]=1;});
function _sel(f,vals){window['_lvMulti_dsh_'+f]=vals;}
"""

GRANTS = [
    {"grant_id": "A", "status": "Approved", "grant_type": "CSR", "type": "Corporate",
     "cost_centre": "JNV Cuttack, Flexible — CoEs"},
    {"grant_id": "B", "status": "Signed", "grant_type": "Foundation", "type": "Foundation",
     "cost_centre": "Scholarships"},
    {"grant_id": "C", "status": "Sent", "grant_type": "CSR", "type": "Corporate",
     "cost_centre": "Admin"},
]


def _run(body: str):
    src = (HARNESS + preview_js("function _dshSel(", "function _dshActive(",
                                "function _dshTokens(", "function _dshMatch(")
           + "\nvar GRANTS=" + json.dumps(GRANTS) + ";\n" + body)
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _ids(sels):
    body = "".join("_sel(%s,%s);" % (json.dumps(f), json.dumps(v)) for f, v in sels.items())
    return _run(body + "console.log(JSON.stringify(GRANTS.filter(_dshMatch).map(g=>g.grant_id)));")


@needs_node
def test_no_selection_matches_everything():
    assert _ids({}) == ["A", "B", "C"]


@needs_node
def test_values_within_one_field_are_ord():
    """The whole ask: one value used to be all you could pick."""
    assert _ids({"status": ["Approved"]}) == ["A"]
    assert _ids({"status": ["Approved", "Signed"]}) == ["A", "B"]


@needs_node
def test_fields_are_anded():
    assert _ids({"status": ["Approved", "Signed"], "grant_type": ["CSR"]}) == ["A"]


@needs_node
def test_a_selection_nothing_matches_empties_the_list():
    assert _ids({"status": ["Rejected"]}) == []


@needs_node
def test_a_comma_joined_cell_matches_on_a_token():
    """A grant spans several cost centres — picking one must match it, not require the whole cell."""
    assert _ids({"cost_centre": ["Flexible — CoEs"]}) == ["A"]
    assert _ids({"cost_centre": ["Flexible — CoEs", "Admin"]}) == ["A", "C"]


@needs_node
def test_the_account_type_filter_slices_on_the_accounts_own_type():
    assert _ids({"type": ["Corporate"]}) == ["A", "C"]
    assert _ids({"type": ["Foundation"]}) == ["B"]


# ---- guards on the shipped list, since the harness stands in for it ----

def test_the_shipped_field_list_has_the_account_type_filter():
    html = PREVIEW.read_text()
    block = html[html.index("var _DSH_GFIELDS=["):html.index("var _DSH_FLABEL=")]
    assert "{f:'type'," in block, "the Institution/account type filter is gone"
    assert "{f:'grant_type'," in block


def test_the_list_valued_fields_are_still_flagged_list():
    html = PREVIEW.read_text()
    block = html[html.index("var _DSH_GFIELDS=["):html.index("var _DSH_FLABEL=")]
    for f in ("cost_centre", "reporting_frequency"):
        assert re.search(r"\{f:'%s'.*?list:true" % f, block), f
    # the fields the non-grant tables carry — the rest empty those tables by design
    for f in ("fr_poc", "type", "grant_type"):
        assert re.search(r"\{f:'%s'.*?any:true" % f, block), f


def test_no_filter_is_left_single_select():
    """Each field must reach the multi-select pill; a stray tbSelect would be a lone
    single-select survivor."""
    html = (PREVIEW.parent / "modules" / "giving_view.js").read_text()
    block = html[html.index("// The shared pill widget reads"):html.index("h+=tbRow(dshSearch")]
    assert "_lvPill('dsh'" in block
    assert "tbSelect(" not in block, "a Giving parameter filter is still a single select"
