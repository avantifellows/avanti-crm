"""The grant page's Budget box, the account page's "available" and the priorities list follow the
date (issue 144): AF USA rolls on 1 January, AF India on 1 April.

All three had the year typed in. The Budget box was the harmful one: it also SAVES, so a 2027
budget typed in January would have replaced the 2026 one. Each test moves giving_export.today() to
either side of a roll-over, takes the server's real payload and draws the page's real JS with it.
"""
import datetime as dt
import json
import re
import shutil
import subprocess

import pytest

import budget_utilisation as bu
import giving_export
import webdb
from test_account_page_render import MODS, ORG, _box, _render
from test_giving_year_roll import USER, two_years  # noqa: F401  (fixture)

node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

DEC31, JAN1 = dt.date(2026, 12, 31), dt.date(2027, 1, 1)
MAR31, APR1 = dt.date(2027, 3, 31), dt.date(2027, 4, 1)

# Carry forward per grant and year, all different, so one read from the wrong year shows.
CARRY = {"G-USA": {26: 1000, 27: 2000}, "G-IND": {27: 300000, 28: 400000}}

# (day, grant, year column, label, that year's amount in two_years)
ROLLS = [(DEC31, "G-USA", 26, "2026", 100000), (JAN1, "G-USA", 27, "2027", 70000),
         (DEC31, "G-IND", 27, "FY27", 5000000), (JAN1, "G-IND", 27, "FY27", 5000000),
         (MAR31, "G-IND", 27, "FY27", 5000000), (APR1, "G-IND", 28, "FY28", 6000000),
         (APR1, "G-USA", 27, "2027", 70000)]


def _on(monkeypatch, day):
    monkeypatch.setattr(giving_export, "today", lambda: day)


@pytest.fixture
def carried(two_years):  # noqa: F811
    """two_years, with a carry forward on each grant's years."""
    for gid, by in CARRY.items():
        assert webdb.update_fields("grants", "grant_id", gid, {f"fy{nn}_carry": str(v) for nn, v in by.items()})
    return two_years


_STUBS = """
function esc(s){return String(s==null?'':s);}function aesc(s){return esc(s);}
function gnum(v){return parseFloat(v)||0;}function money(n,c){return c+' '+n;}
function _inlineText(k,id,f,v){return '<i data-f="'+f+'">'+v+'</i>';}function _inlineDate(){return '';}
function _gUtilPct(){return '';}function _canEdit(){return false;}function _yLabel(e,y){return 'CY'+y;}
"""


def _budget_box(page):
    """The Budget box, through grant_page.js's own _gBudgetBody."""
    js = _STUBS + "var window=globalThis;" + "".join(
        (MODS / f).read_text() + "\n" for f in ("fmt.js", "ui_table.js", "grant_budget.js"))
    src = (MODS / "grant_page.js").read_text()
    js += src[src.index("function _gBudgetBody("):src.index("// The Tasks box (PR 5)")]
    js += f"var P={json.dumps(page)};console.log(_gBudgetBody(P,P.grant));"
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


@node
@pytest.mark.parametrize("day,gid,nn,label,amount", ROLLS)
def test_budget_box_shows_and_saves_the_current_year(carried, monkeypatch, day, gid, nn, label, amount):
    _on(monkeypatch, day)
    box, carry = _budget_box(carried.getGrantFull(USER, gid)), CARRY[gid][nn]
    assert f"Budget and utilisation · {label}" in box
    assert re.findall(r'data-f="(fy\d\d_\w+)">([^<]*)', box) == [
        (f"fy{nn}_amount", str(amount)), (f"fy{nn}_carry", str(carry))]
    assert f" {amount + carry}</td>" in box, "Funds available = this year's budget + this year's carry"


@node
def test_a_budget_typed_in_january_leaves_2026_alone(two_years, monkeypatch):
    _on(monkeypatch, JAN1)
    field = re.search(r'data-f="(fy\d\d_amount)"', _budget_box(two_years.getGrantFull(USER, "G-USA")))[1]
    two_years.setInlineField(USER, "grant", "G-USA", field, "20000")
    g = webdb.one("grants", "grant_id", "G-USA")
    assert (float(g["fy26_amount"]), float(g["fy27_amount"])) == (100000, 20000)


# --- the Budget app's actuals beside the budget ---------------------------------------------------

@pytest.mark.parametrize("day,entity,matches", [
    (DEC31, "AF India", True), (MAR31, "AF India", True), (APR1, "AF India", False),
    (DEC31, "AF USA", False), (JAN1, "AF USA", False)])
def test_pull_year_matches_only_the_same_twelve_months(monkeypatch, day, entity, matches):
    _on(monkeypatch, day)
    assert bu.pull_year(entity, "2026-27") == {"label": "FY27", "matches": matches}


@node
@pytest.mark.parametrize("same", [True, False])
def test_actuals_of_another_year_are_named_and_not_measured(two_years, monkeypatch, same):
    """On the last day of the pull's year, then the day after. The dates come from budget_utilisation.FY
    and the answer is the server's own pull_year, so this holds after FY is bumped too."""
    nn = bu.fy_year()
    last = dt.date.fromisoformat(giving_export.year_bounds("AF India", nn)[1])
    _on(monkeypatch, last if same else last + dt.timedelta(days=1))
    webdb.update_fields("grants", "grant_id", "G-IND", {f"fy{nn}_amount": "5000000", f"fy{nn + 1}_amount": "6000000"})
    page = two_years.getGrantFull(USER, "G-IND")
    page["budget"] = {"found": True, "fy": bu.FY, "actuals_through": "2027-02", "months_closed": 11,
                      "funds": 5000000, "actuals": 7000000, "projection": 500000, "heads": [], "check": None,
                      "lines": [{"line": "Teachers", "funds": 5000000, "actuals": 7000000, "projection": 500000}]}
    box = _budget_box(page)
    summary, lines = box.split("Line items")
    assert "INR 7000000" in summary, "the figure itself always shows"
    assert ("utilised ·" in summary) is same and ("%" in summary) is same
    assert ("Projected to overspend" in summary) is same
    assert (f"Actuals to date (FY{nn})" in summary) is not same
    assert (f"still for FY{nn}, so they are not measured against the FY{nn + 1} budget" in summary) is not same
    assert lines.startswith(f" (FY{nn})") is not same and "50% over" in lines, "the table compares within the pull"


# --- the account page -----------------------------------------------------------------------------

def _account(server, acc, extra=()):
    """The account page drawn with the server's own grants for `acc` (and any `extra` accounts')."""
    grants = [g for a in (acc, *extra) for g in server.getDonorFull(USER, a)["grants"]]
    return _render(dict(ORG, grants=grants))["view"]


@node
@pytest.mark.parametrize("day,gid,nn,label,amount", ROLLS)
def test_account_page_available_is_this_years(carried, monkeypatch, day, gid, nn, label, amount):
    _on(monkeypatch, day)
    acc, cur = ("ACC-USAORG", "USD") if gid == "G-USA" else ("ACC-INDORG", "INR")
    v, amount = _account(carried, acc), amount + CARRY[gid][nn]
    assert f"{cur} {amount} available in {label}" in v and v.count("available in") == 1
    assert re.search(rf'data-label="{label} available"[^>]*>(<[^>]*>)*{cur} {amount}<', _box(v, "grants"))


@node
def test_an_account_with_both_entities_keeps_the_years_apart(two_years, monkeypatch):
    """USD converts to INR (83) on a mixed account, as before; the two years are not added up."""
    _on(monkeypatch, JAN1)
    v = _account(two_years, "ACC-INDORG", ["ACC-USAORG"])
    assert "INR 5000000 available in FY27" in v and f"INR {70000 * 83} available in 2027" in v
    grants = _box(v, "grants")
    assert 'data-label="Available this year"' in grants and "FY27 available" not in grants
    assert ">FY27</div>" in grants and ">2027</div>" in grants


# --- the priorities list --------------------------------------------------------------------------

@pytest.mark.parametrize("day,texts", [
    (DEC31, {"USA 2026", "India FY27"}), (JAN1, {"USA 2027", "India FY27"}), (APR1, {"USA 2027", "India FY28"})])
def test_priorities_pick_big_asks_by_the_grants_own_year(two_years, monkeypatch, day, texts):
    """One big ask per entity and year; only the current year's is listed, and it names the year."""
    import priorities
    for ent, cur, amt, years in (("AF USA", "USD", "200000", (26, 27)), ("AF India", "INR", "20000000", (27, 28))):
        for nn in years:
            name = f"{ent[3:]} {giving_export.year_label(ent, nn)}"
            webdb.insert("grants", {"grant_id": f"G-{ent[3:]}-{nn}", "account": "Example Foundation", "grant_name": name,
                                    "status": "Sent", f"fy{nn}_amount": amt, "currency": cur, "entity": ent,
                                    "created_by": "t", "created_at": webdb.now_iso()})
    _on(monkeypatch, day)
    items = [i["text"] for i in priorities._uncommitted_grants()]
    assert {re.search(r"\((.*)\)", t)[1] for t in items} == texts
    for t in items:
        year = re.search(r"(\w+)\)$", t)[1]          # the fake grant's name ends with its year
        assert f"uncommitted for {year} (" in t


def test_no_fixed_year_is_left_in_the_three_places():
    root = MODS.parent.parent
    for f in (MODS / "grant_page.js", MODS / "account_page.js", MODS / "grant_budget.js", root / "priorities.py"):
        src = "\n".join(l for l in f.read_text().splitlines() if not l.strip().startswith(("//", "#")))
        assert not re.search(r"fy2\d_(amount|carry)|\?26:27|in FY2\d|FY2\d available", src), f.name
