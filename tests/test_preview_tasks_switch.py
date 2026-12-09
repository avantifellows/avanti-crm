"""The Tasks page's "My tasks / Everyone's tasks" switch.

Two things this pins, both of which shipped broken:

  * The switch had **no button**. It was declared as an ordinary `type:'toggle'` filter, which
    the list engine renders as a checkbox inside the Filters popover — so the page's own subtitle
    ("flip on Everyone's tasks") pointed at a control nobody could see. It is now a `seg` toggle:
    a visible two-button segmented control in the toolbar, and NOT a popover row.
  * `_ownerIsMe` (what the default "My tasks" side filters on) compared only `ME.initials`, the
    ownership TOKEN. `getTodos` emits an owner in either shape — the token (`accounts.fr_poc`
    stamps `team_id`) or the display initials (`_mailbox_initials_map` returns `team.initials`) —
    so every task owned via someone's inbox was silently missing from their own task list.

The Python suite never executes the SPA, so the helpers are lifted out of Preview.html by name
and run under node.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile

import pytest

from conftest import PREVIEW_HTML as PREVIEW, preview_js  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_WANT = ("function esc(", "function _lvIsSeg(", "function _lvSegBtns(", "function _ownerIsMe(")


def _run(js: str) -> dict:
    src = preview_js(*_WANT) + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}\n--- source ---\n{src}"
    return json.loads(r.stdout)


def test_owner_is_me_matches_token_and_display_initials():
    """A task reaches "My tasks" whichever of the user's two names its owner carries."""
    out = _run("""
    var ME={initials:'TM-609183ea', handle:'AS'};   // token + display handle, as webBootstrap sends
    global.ME=ME; global.window={ME:ME};
    console.log(JSON.stringify({
      token:      _ownerIsMe({owner:'TM-609183ea'}),
      handle:     _ownerIsMe({owner:'AS'}),
      lower:      _ownerIsMe({owner:'as'}),
      in_list:    _ownerIsMe({owner:'SP, AS'}),
      other:      _ownerIsMe({owner:'SP'}),
      other_token:_ownerIsMe({owner:'TM-deadbeef'}),
      blank:      _ownerIsMe({owner:''}),
      prefix:     _ownerIsMe({owner:'ASH'})   // must not match on a prefix
    }));""")
    assert out == {"token": True, "handle": True, "lower": True, "in_list": True,
                   "other": False, "other_token": False, "blank": False, "prefix": False}


def test_owner_is_me_without_an_identity_matches_nothing():
    """No signed-in identity → no task is 'mine' (the Everyone's side still shows them all)."""
    out = _run("""
    global.window={}; global.ME={};
    console.log(JSON.stringify({none:_ownerIsMe({owner:'AS'})}));""")
    assert out == {"none": False}


def test_seg_renders_both_sides_and_lights_the_active_one():
    out = _run("""
    var F={id:'everyone', type:'toggle', seg:{off:'My tasks', on:'Everyone\\u2019s tasks'}};
    var off=_lvSegBtns('nd',F,false), on=_lvSegBtns('nd',F,true);
    var lit=function(h){var m=h.match(/aria-pressed="true"[^>]*>([^<]*)</);return m?m[1]:'';};
    console.log(JSON.stringify({
      is_seg:_lvIsSeg(F), not_seg:_lvIsSeg({id:'due',type:'toggle'}),
      both_off:/My tasks/.test(off)&&/Everyone/.test(off),
      lit_off:lit(off), lit_on:lit(on),
      // each side has to be clickable, and clicking sets the checkbox the engine reads
      sets:/_lvSegSet\\('nd','everyone',false\\)/.test(off)&&/_lvSegSet\\('nd','everyone',true\\)/.test(off)
    }));""")
    assert out["is_seg"] is True and out["not_seg"] is False
    assert out["both_off"] is True and out["sets"] is True
    assert out["lit_off"] == "My tasks"
    assert out["lit_on"] == "Everyone’s tasks"


def test_tasks_page_declares_the_switch_as_a_visible_control():
    """The regression itself: the everyone filter must carry `seg`, or it goes back to being an
    invisible checkbox in the Filters popover."""
    html = PREVIEW.read_text()
    i = html.find("{id:'everyone'")
    assert i > 0, "the Tasks page's everyone filter was renamed"
    decl = html[i:i + 400]
    assert "seg:{" in decl, "the everyone toggle must render as a segmented control, not a popover row"
    assert "whenOff:_ownerIsMe" in decl, "the default side must still filter to the signed-in user"


def test_engine_keeps_seg_toggles_out_of_the_popover_and_chips():
    """Belt-and-braces on the engine wiring: a seg toggle is rendered once, in the toolbar."""
    html = PREVIEW.read_text()
    assert "return f.seg?'':tbToggleRow(" in html, "the popover must skip seg toggles"
    assert re.search(r"var segHtml=F\.filter\(_lvIsSeg\)", html), "the toolbar must render seg toggles"
    for row in re.findall(r"tbRow\([^\n]*search\+multiPills", html):
        assert "segHtml+search" in row, f"a toolbar row drops the segmented control: {row}"
    assert "if(v&&!_lvIsSeg(f))" in html, "a seg toggle must not also emit a filter chip"
