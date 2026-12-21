"""The account page's "Given" (FR call, 21 Dec 2026).

It treated every AF India account's approved and signed grants as given ("granted = given"),
from when Indian receipts weren't tracked, so a prospect read "Given — (granted = given)".
Now: gifts received, else "Granted" (what the grants commit, said plainly), else "Not given yet".
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

MODS = Path(__file__).resolve().parent.parent / "apps_script" / "modules"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _given(o: dict) -> dict:
    src = (MODS / "account_given.js").read_text() + "\nconsole.log(JSON.stringify(_aGiven(" + json.dumps(o) + ")));"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_gifts_win_over_grants():
    g = _given({"gifts": ["₹5.0L", "$1,000"], "lastGift": "₹1.0L", "lastGiftDate": "2026-11-02",
                "committed": "₹40.0L", "lastYear": "₹20.0L"})
    assert (g["kind"], g["label"], g["big"], g["sub"]) == ("given", "Given", "₹5.0L", "$1,000")
    assert (g["lastLabel"], g["lastBig"], g["lastSub"]) == ("Last gift", "₹1.0L", "2026-11-02")


def test_no_gifts_falls_back_to_granted_and_says_so():
    g = _given({"gifts": [], "committed": "₹40.0L", "lastYear": "₹20.0L", "lastYearSub": "FY27 committed"})
    assert (g["kind"], g["label"], g["big"]) == ("granted", "Granted", "₹40.0L")
    assert g["cardLabel"] == "Committed by its grants"
    assert (g["lastLabel"], g["lastBig"], g["lastSub"]) == ("Last year committed", "₹20.0L", "FY27 committed")
    assert "No gifts" in g["note"]


def test_nothing_reads_not_given_yet():
    g = _given({"gifts": [], "committed": ""})
    assert (g["kind"], g["label"], g["lastBig"]) == ("none", "Not given yet", "—")


def test_the_stale_rule_is_gone():
    page = (MODS / "account_page.js").read_text()
    assert "granted = given" not in page
    assert "_aGiven(" in page
