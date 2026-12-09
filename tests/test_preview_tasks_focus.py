"""The Tasks page's My focus tab: which rows it holds and the order of its sections.

Lifted out of Preview.html by name and run under node, like test_preview_tasks_switch.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile

import pytest

from conftest import preview_js  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_WANT = ("function _ndLane(", "var _ND_SECTIONS=", "function _ndSection(")


def _run(js: str) -> dict:
    src = preview_js(*_WANT) + ";\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}\n--- source ---\n{src}"
    return json.loads(r.stdout)


def test_lane_is_the_servers_and_unknown_is_a_suggestion():
    """task_focus.py owns the focus/suggestion split; the page only reads `lane`."""
    out = _run("""console.log(JSON.stringify({
      focus: _ndLane({store:'account_tasks', lane:'focus'}),
      sugg: _ndLane({store:'reporting', lane:'suggestion'}),
      none: _ndLane({store:'reporting'})}));""")
    assert out == {"focus": "focus", "sugg": "suggestion", "none": "suggestion"}


def test_sections_are_reporting_then_actions_then_asks():
    out = _run("""var s=function(st){var g=_ndSection({store:st});return [g.order,g.label];};
      console.log(JSON.stringify({rep:s('reporting'), task:s('tasks'), mtg:s('meeting'),
        gd:s('grant_deadline'), ask:s('target_gift')}));""")
    assert out == {"rep": [0, "Reporting due"], "task": [1, "My action items"],
                   "mtg": [1, "My action items"], "gd": [1, "My action items"],
                   "ask": [2, "Asks due"]}
