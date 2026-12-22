"""The Giving sheet's issue counts, needs slot and renewals rule, rendered for real under node.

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
    js = (_STUBS + "function _taskIsOpen(){return true;}\n" + (MODS / "giving_view.js").read_text() + "\n" + (MODS / "giving_sheet.js").read_text() + "\n" + (MODS / "person_stage.js").read_text() + "\n" + (MODS / "giving_widths.js").read_text() + "\n" + (MODS / "table_sort.js").read_text() + "\n" + (MODS / "cultivation_split.js").read_text() + "\n" + (MODS / "committed_renewal.js").read_text() + "\n" + (MODS / "giving_status.js").read_text() + "\n" + (MODS / "giving_edit.js").read_text() + "\n" + (MODS / "issues.js").read_text()
          + f"\nprocess.stdout.write(JSON.stringify({expr}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    return json.loads(subprocess.run(["node", f.name], capture_output=True, text=True, check=True).stdout)


def _f(sev, label, fam="docs", rank=None):
    return {"severity": sev, "label": label, "family": fam, "detail": "d",
            "rank": rank or {"red": 3, "amber": 2, "info": 1}[sev]}


def _tag(grants):
    """What the server sends: each grant row with its Issues items (flag_engine.issue_items)."""
    import flag_engine
    return [dict(g, issues=flag_engine.issue_items(g)) for g in grants]


def _counts(grants) -> dict:
    return {k: len(v) for k, v in _run(f"_issSum({json.dumps(_tag(grants))})").items()}


def test_issues_fall_into_three_buckets():
    g = {"grant_id": "A", "flags": [_f("amber", "No MoU"), _f("amber", "No budget doc"),
                                    _f("red", "Q1 report overdue", "reporting"),
                                    _f("amber", "Q2 report due in 9d", "reporting"),
                                    _f("red", "No budget", "budget")]}
    assert _counts([g]) == {"docs": 2, "overdue": 1, "other": 2}


def test_info_flags_are_not_issues():
    g = {"grant_id": "A", "flags": [_f("info", "No reporting dates", "reporting")]}
    assert _counts([g]) == {"docs": 0, "overdue": 0, "other": 0}


def test_an_account_wide_flag_counts_once_not_once_per_grant():
    """A concern, or an overdue report not tied to a grant, rides on every committed grant."""
    c = _f("amber", "Tranche delayed", "concern")
    o = dict(_f("amber", "Annual report overdue", "reporting"), detail="Due 2026-11-01, still open (account-level — not tied to a grant).")
    gs = [{"grant_id": x, "account_id": "ACC-1", "flags": [c, o]} for x in ("A", "B", "C")]
    assert _counts(gs) == {"docs": 0, "overdue": 1, "other": 1}


def test_a_concern_is_labelled_as_the_donor_not_a_crm_fact():
    g = {"grant_id": "A", "flags": [_f("red", "Tranche delayed", "concern")]}
    assert "Donor: Tranche delayed" in _run(f"_gsCell({json.dumps([dict(g, health='red')])})")
    assert "AI read" in _run(f"_issueLines(_issSum({json.dumps(_tag([g]))}).other,false)")


def test_open_needs_sit_in_a_fixed_slot_that_opens_the_account():
    html = _run("_needsSlot('ACC-1',3)")
    assert 'class="gneeds' in html and 'data-aid="ACC-1"' in html and "3 needs" in html
    assert "min-width:4.5rem" in html and "go(\'donor\',\'ACC-1\')" in html
    assert _run("_needsText(0)") == "" and _run("_needsText(1)") == "1 need"


def test_a_gift_only_donor_stands_in_one_stage_a_year():
    lane = lambda by, **k: _run("_shPersonLane(" + json.dumps(dict(by_year=by, **k)) + ",27)")  # noqa: E731
    assert lane({"27": 5}) == "committed"
    assert lane({"26": 5}) == "renewals", "gave last year, not yet this year"
    assert lane({"26": 5}, no_renewal="1") == "lapsed", "marked Not renewing"
    assert lane({"25": 5}) == "lapsed" and lane({"24": 5}) == "lapsed", "missed one or two years"
    assert lane({"23": 5}) == "", "three years with no gift: off the page"
    assert lane({"25": 5}, elsewhere="1") == "", "gave to the other entity more recently"
    assert lane({"26": 5}, elsewhere="1") == "" and lane({"27": 5}, elsewhere="1") == "committed", "it renews them; money in still counts"
    assert lane({"26": 5}, pool="1") == "" and lane({"27": 5}, pool="1") == "committed", "anonymous gifts: nobody to ask"
    assert _run("_shPersonLane({cur_fy:0},27)") == "", "an older server sends no by_year"


def test_needs_landing_patches_cells_instead_of_redrawing_the_page():
    """A redraw grew the page 459 px a second after load and closed an open drawer (P15)."""
    src = (MODS / "giving_load.js").read_text()
    assert "_dshPatchNeeds(c)" in src
    tail = src.split("runPF('getNeedsCounts'", 1)[1]   # prefetched at boot (Preview.html _prefetch)
    assert tail.count("_dashView(d)") == 1 and "CUR_NEEDS&&" in tail   # only under the needs filter


def _run_with(extra: str, expr: str):
    js = (_STUBS + "function _taskIsOpen(r){var s=String((r&&r.status)||'').toLowerCase();return s!=='done';}\n" + extra + "\n"
          + (MODS / "giving_view.js").read_text() + "\n" + (MODS / "giving_sheet.js").read_text() + "\n" + (MODS / "person_stage.js").read_text() + "\n" + (MODS / "giving_widths.js").read_text() + "\n" + (MODS / "table_sort.js").read_text() + "\n" + (MODS / "cultivation_split.js").read_text() + "\n" + (MODS / "committed_renewal.js").read_text() + "\n" + (MODS / "giving_status.js").read_text() + "\n" + (MODS / "giving_edit.js").read_text() + "\n" + (MODS / "issues.js").read_text()
          + f"\nprocess.stdout.write(JSON.stringify({expr}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)
