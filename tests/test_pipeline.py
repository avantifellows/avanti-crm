import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pipeline as P


def test_steps_have_unique_ids():
    ids = [s.id for s in P.STEPS]
    assert len(ids) == len(set(ids)), "duplicate step ids"
    # Floor sanity check (the CSV-build + Discord-reply steps, and the team
    # "Today's priorities" channel post, were retired in the 2026-06 CRM
    # cutover — morning output is now one per-owner DM; 7b, 8' and 8e/9 went in Nov 2026).
    assert len(P.STEPS) >= 22
    assert not {"7b", "8'", "8e/9"} & set(ids), "retired steps must stay retired"


def test_every_referenced_module_exists():
    """Each _call_main("X") / _call_async("X") must point at a real X.py."""
    src = (ROOT / "pipeline.py").read_text()
    mods = set(re.findall(r'_call_(?:main_argv|async_fn|main|async|fn)\(\s*"([a-z_]+)"', src))
    assert mods, "no step modules found — regex drifted?"
    missing = [m for m in mods if not (ROOT / f"{m}.py").exists()]
    assert not missing, f"pipeline references missing modules: {missing}"


def test_required_steps_are_callable():
    for s in P.STEPS:
        assert callable(s.fn)


def test_select_only_and_from():
    only = P._select(P.STEPS, "7,7a3", None)
    assert {s.id for s in only} == {"7", "7a3"}
    frm = P._select(P.STEPS, None, "7")
    assert frm[0].id == "7" and len(frm) < len(P.STEPS)


def test_skip_flag(monkeypatch):
    monkeypatch.setenv("SKIP_GMAIL", "1")
    assert P._skip("GMAIL") is True
    monkeypatch.delenv("SKIP_GMAIL", raising=False)
    assert P._skip("GMAIL") is False
