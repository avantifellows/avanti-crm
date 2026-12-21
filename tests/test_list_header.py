"""A list page's title row keeps its buttons whole (docs/DESIGN.md, Area 3).

On Tasks a three-line subtitle squeezed the header's button group until "+ Task" broke onto two
lines inside a tall box (Akshay, 21 Dec 2026). The engine's header now keeps the buttons in a
group that never shrinks, lets it drop below the title on a narrow screen, and lets a page move
its long explanation into a tooltip and a Learn link. Runs the real _lvHead under node.
"""
import json
import re
import shutil
import subprocess
import tempfile

import pytest

from conftest import PREVIEW_HTML, preview_js  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _head(cfg: dict, key: str, right: str) -> str:
    js = (preview_js("function esc(", "function aesc(", "function _lvHead(")
          + f"\nprocess.stdout.write(JSON.stringify(_lvHead({json.dumps(cfg)},{json.dumps(key)},{json.dumps(right)})));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_button_group_never_shrinks_and_wraps_below_the_title():
    h = _head({"title": "Tasks", "subtitle": "x" * 300}, "nd", "<button>+ Task</button>")
    group = re.search(r'<div class="([^"]*)"><button>\+ Task', h).group(1)
    assert "shrink-0" in group
    assert "flex-wrap" in h.split(">", 1)[0], "the row must wrap so the buttons can drop below"
    assert 'id="nd_total"' in h, "the (count) slot the engine fills"


def test_subtitle_tip_and_learn_link():
    h = _head({"title": "Tasks", "subtitle": "Short line.", "subtitleTip": 'Long "detail"',
               "learn": "view-tasks"}, "nd", "")
    assert 'title="Long &quot;detail&quot;"' in h
    assert "go('learn','view-tasks')" in h and "How it works" in h
    assert "shrink-0" not in h, "no empty button group when a page has no buttons"


def test_the_add_button_and_tasks_controls_do_not_wrap_their_labels():
    src = PREVIEW_HTML.read_text()
    add = re.search(r"var addBtn = .*", src).group(0)
    assert "whitespace-nowrap" in add
    tasks = src[src.index("function renderNeedsPage("):src.index("function renderChangelog(")]
    assert "subtitleTip:" in tasks and "learn:'view-tasks'" in tasks
    sub = re.search(r"subtitle:'([^']*)'", tasks).group(1)
    assert len(sub) <= 120, "the Tasks subtitle is meant to fit one line beside its buttons"
