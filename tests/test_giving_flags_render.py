"""The Giving sheet's flag cell, drawer issues and renewals rule, rendered for real under node.

`node --check` cannot catch an undefined identifier — only running the function can. So these
load the real apps_script/modules/giving_view.js and call its renderers (Nov 2026 rework:
gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/GIVING-REVIEW-2026-11.md).
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"
_STUBS = ("function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;')"
          ".replace(/\"/g,'&quot;');}\n")


def _run(expr: str):
    js = (_STUBS + (MODS / "giving_view.js").read_text() + "\n" + (MODS / "giving_sheet.js").read_text()
          + f"\nprocess.stdout.write(JSON.stringify({expr}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    return json.loads(subprocess.run(["node", f.name], capture_output=True, text=True, check=True).stdout)


def _f(sev, label, fam="docs", rank=None):
    return {"severity": sev, "label": label, "family": fam, "detail": "d",
            "rank": rank or {"red": 3, "amber": 2, "info": 1}[sev]}


def test_worst_health_wins_across_a_grouped_row():
    assert _run("_worstHealth([{health:'ok'},{health:'red'},{health:'amber'}])") == "red"


def test_nothing_committed_shows_no_dot():
    assert "rounded-full" not in _run("_shFlagCell({health:'',flags:[]},0,'A',false)")


def test_the_row_is_a_dot_and_the_flags_wait_in_the_hover():
    """The sheet keeps a row to one line: the dot and a count; the flags are its hover."""
    g = json.dumps({"grant_id": "A", "health": "red", "flags": [
        _f("amber", "No MoU"), _f("red", "Q1 overdue", "reporting"), _f("amber", "No budget doc")]})
    html = _run(f"_shFlagCell({g},0,'A',false)")
    tip, shown = html.split('">', 1)
    assert "bg-rose-500" in html and ">3<" in shown
    assert "Q1 overdue" not in shown and "No MoU" not in shown       # not on the row
    assert tip.index("Q1 overdue") < tip.index("No MoU")             # worst first in the hover


def test_a_concern_is_labelled_as_the_donor_not_a_crm_fact():
    g = json.dumps({"grant_id": "A", "health": "red", "flags": [_f("red", "Tranche delayed", "concern")]})
    assert "Donor: Tranche delayed" in _run(f"_shFlagCell({g},0,'A',false)")


def test_utilised_rides_in_the_hover():
    g = json.dumps({"grant_id": "A", "health": "ok", "flags": [], "utilised_pct": 45, "utilised_as_of": "2026-11-30"})
    assert "Utilised 45% as of 2026-11-30" in _run(f"_shFlagCell({g},0,'A',false)")


def test_info_stays_out_of_the_row_but_shows_in_the_drawer():
    g = {"grant_id": "A", "health": "ok", "flags": [_f("info", "No reporting dates", "reporting")]}
    assert "No reporting dates" not in _run(f"_shFlagCell({json.dumps(g)},0,'A',false)")
    assert "No reporting dates" in _run(f"_issuesCell({json.dumps(g)})")


def test_open_needs_sit_in_a_fixed_slot_that_can_be_patched():
    html = _run("_shFlagCell({health:'ok',flags:[]},3,'ACC-1',true)")
    assert 'class="gneeds' in html and 'data-aid="ACC-1"' in html and "3 needs" in html
    assert "min-width:4.5rem" in html                          # reserved, so nothing moves
    assert 'class="gneeds' not in _run("_shFlagCell({health:'ok',flags:[]},3,'ACC-1',false)")  # once per account
    assert _run("_needsText(0)") == "" and _run("_needsText(1)") == "1 need"


def test_the_drawer_splits_the_channel_read_from_the_paperwork():
    g = {"grant_name": "G", "why": "No signed MoU on file. From the channel: Review meeting delayed"}
    html = _run(f"_whyBlock({json.dumps(g)})")
    assert "No signed MoU on file." in html and "From the channel (AI read)" in html
    assert html.index("No signed MoU") < html.index("Review meeting delayed")


def test_renewals_older_than_three_years_are_lapsed():
    cut = "2023-11-08"
    assert _run(f"_indLapsed({{last_date:'2011-05-01',ask_due:true}},'{cut}')") is True
    assert _run(f"_indLapsed({{last_date:'2025-05-01',ask_due:true}},'{cut}')") is False
    assert _run(f"_indLapsed({{last_date:'',ask_due:true}},'{cut}')") is False      # a first ask
    assert _run(f"_indLapsed({{last_date:'2011-05-01',grant_open:5}},'{cut}')") is False  # open grant


def test_needs_landing_patches_cells_instead_of_redrawing_the_page():
    """A redraw grew the page 459 px a second after load and closed an open drawer (P15)."""
    src = (MODS / "giving_load.js").read_text()
    assert "_dshPatchNeeds(c)" in src
    tail = src.split("runPF('getNeedsCounts'", 1)[1]   # prefetched at boot (Preview.html _prefetch)
    assert tail.count("_dashView(d)") == 1 and "CUR_NEEDS&&" in tail   # only under the needs filter
