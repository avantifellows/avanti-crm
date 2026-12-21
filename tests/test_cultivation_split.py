"""Cultivation keeps qualified leads apart from accounts being worked (FR call, 21 Dec 2026).

The tile counted every Cultivation account as a "chase", leads nobody had contacted included.
"""
from __future__ import annotations

import copy
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.test_giving_view_render import DATA, G, _render_src

MODS = Path(__file__).resolve().parent.parent / "apps_script" / "modules"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _js(expr: str):
    src = (MODS / "cultivation_split.js").read_text() + "\nconsole.log(JSON.stringify(" + expr + "));"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


GR = [{"account_id": "A", "status": "Qualified lead"}, {"account_id": "A", "status": "In conversation"},
      {"account_id": "B", "status": "Qualified lead"}, {"account_id": "B", "status": "qualified lead "},
      {"account_id": "C", "status": "Concept note"}, {"account": "Sample Corp", "status": "Qualified lead"}]


def test_an_account_is_a_lead_only_when_every_ask_is_a_qualified_lead():
    assert _js(f"_cultSplit({json.dumps(GR)})") == {"worked": 2, "leads": 2}


def test_sheet_order_and_headings():
    accts = [{"n": "L1", "gs": [{"g": {"status": "Qualified lead"}}]},
             {"n": "W1", "gs": [{"g": {"status": "Outreach made"}}]},
             {"n": "L2", "gs": [{"g": {"status": "Qualified lead"}}]},
             {"n": "W2", "gs": [{"g": {"status": "Qualified lead"}}, {"g": {"status": "Concept note"}}]}]
    out = _js(f"(function(){{var cs=_cultOrder({json.dumps(accts)});return {{order:cs.accts.map(function(a){{return a.n;}}),"
              "w:cs.nWorked,l:cs.nLeads,h:[0,1,2,3].map(function(i){return _cultHead(cs,i,5).replace(/<[^>]*>/g,'');})};})()")
    assert out["order"] == ["W1", "W2", "L1", "L2"], "worked first, each group keeps its order"
    assert (out["w"], out["l"]) == (2, 2)
    assert out["h"] == ["Reached out · 2", "", "Qualified leads, no outreach yet · 2", ""]
    one_kind = _js("_cultHead(_cultOrder([{gs:[{g:{status:'Qualified lead'}}]}]),0,5)")
    assert one_kind == "", "no headings when the lane holds only one kind"


def test_giving_prospecting_tile_and_sheet_render_the_split():
    data = copy.deepcopy(DATA)
    data["pipeline"]["AF India"]["grants"].append(G(id="G9", status="Outreach made", acct="Zeta", amt=0))
    html = _render_src("prospecting", data)
    assert "2 accounts" in html and "1 reached out · 1 lead" in html
    assert " chases" not in html and " chase<" not in html
    t = html[html.index('class="modern no-sort gsheet"'):]
    assert t.index("Reached out · 1") < t.index("Zeta") < t.index("Qualified leads, no outreach yet · 1") \
        < t.index("Delta")
