"""The one number rule (grant page redesign, PR 1): apps_script/modules/fmt.js and its Python twin
formatting.fmt_money run the SAME table of cases (tests/fmt_money_cases.py), so the
page, a flag sentence and a Discord digest write an amount identically. The JS runs for real under
node, not as source text."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

import fmt_money_cases
import formatting
import grant_budget_flags

ROOT = pathlib.Path(__file__).resolve().parent.parent
FMT_JS = ROOT / "apps_script" / "modules" / "fmt.js"
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
CASES = {"money": [list(c) for c in fmt_money_cases.MONEY], "page_unit": [list(c) for c in fmt_money_cases.PAGE_UNIT]}
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def _node(expr: str):
    js = f"var F=require({json.dumps(str(FMT_JS))});process.stdout.write(JSON.stringify({expr}));"
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.mark.parametrize("n,cur,opts,want", CASES["money"], ids=lambda x: repr(x)[:24])
def test_python_twin(n, cur, opts, want):
    assert formatting.fmt_money(n, cur, **opts) == want


@needs_node
def test_js_runs_the_same_table():
    got = _node("A.map(function(c){return F.fmtMoney(c[0],c[1],c[2]);})".replace(
        "A", json.dumps(CASES["money"])))
    bad = [(c, g) for c, g in zip(CASES["money"], got) if g != c[3]]
    assert not bad, bad


@pytest.mark.parametrize("amounts,want", CASES["page_unit"])
def test_page_unit_python(amounts, want):
    assert formatting.page_unit(amounts) == want


@needs_node
def test_page_unit_js():
    got = _node(json.dumps(CASES["page_unit"]) + ".map(function(c){return F.pageUnit(c[0]);})")
    assert got == [c[1] for c in CASES["page_unit"]]


@needs_node
def test_pct_and_date():
    got = _node("[F.fmtPct(112.4),F.fmtPct(99.6),F.fmtPct(null),F.fmtDate('2026-12-21'),"
                "F.fmtDate('2026-04-01T23:30:00+05:30'),F.fmtDate(''),F.fmtDate('someday')]")
    assert "text-red-700" in got[0] and ">112%<" in got[0]
    assert "text-red-700" not in got[1] and ">100%<" in got[1], "100% exactly is not over"
    assert "—" in got[2]
    assert got[3:] == ["21 Dec 2026", "1 Apr 2026", "—", "someday"]


def test_rupees_never_in_k():
    """K is never used for rupees, at any size."""
    for n in (1000, 9999, 12000, 45000, 99999):
        assert "K" not in formatting.fmt_money(n, "INR")


def test_money_is_a_wrapper_over_fmt_money():
    """money() keeps its 82 callers working by handing straight to fmtMoney."""
    line = next(ln for ln in PREVIEW.splitlines() if ln.startswith("function money("))
    assert "return fmtMoney(" in line and line.count(";") <= 1


def test_discord_money_follows_the_rule():
    assert formatting.money(4500000) == "₹45.0L"
    assert formatting.money(45000) == "₹45,000"
    assert formatting.money(1326, "USD") == "$1.3K"
    assert formatting.money(None) == "—"


def test_flag_text_uses_the_twin():
    """grant_budget_flags.inr() is the twin, on the absolute amount (a flag says "₹6.6L over")."""
    assert grant_budget_flags.inr(660000) == "₹6.6L"
    assert grant_budget_flags.inr(-660000) == "₹6.6L"
    assert grant_budget_flags.inr(41500000) == "₹4.15Cr"
    assert grant_budget_flags.inr(66000) == "₹66,000"
    assert grant_budget_flags.inr(0) == "₹0"
