"""The daily Budget connector pull -> the grant page's Budget section (budget_utilisation.py).

The file is copied out of a connector answer by a model on the maintainer's Mac, so the loader's
job is to refuse anything that is not exactly what the connector said: every section carries the
connector's own row count and md5, and a mismatch keeps the previous snapshot. Fake data only.
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import budget_utilisation as bu  # noqa: E402
import webdb  # noqa: E402

GRANTS = ["EXF-ORG|EXF-ORG-BA|0|1000000|400000|350000", "ACT-SCH|ACT-SCH|0|500000|100000|50000"]
LINES = ["EXF-ORG-BA|Teachers|600000|300000|250000", "EXF-ORG-BA|Travel|400000|100000|100000"]
HEADS = ["EXF-ORG-BA|staff|actual|300000", "EXF-ORG-BA|staff|projection|250000",
         "EXF-ORG-BA|travel|actual|100000", "EXF-ORG-BA|travel|projection|100000"]


def _section(name, rows, md5=None, n=None):
    body = "\n".join(rows)
    md5 = md5 or hashlib.md5(body.encode()).hexdigest()
    return f"@{name} n={len(rows) if n is None else n} md5={md5}\n{body}\n"


def _file(**over):
    head = over.pop("head", "#budget-utilisation fy=2026-27 actuals=actuals_apr_oct "
                              "projection=projection_nov_mar pulled=2026-12-18T08:06")
    secs = {"grants": GRANTS, "lines": LINES, "heads": HEADS}
    out = head + "\n"
    for k, rows in secs.items():
        if k in over and over[k] is None:
            continue
        out += _section(k, rows, **over.get(k, {}))
    return out


@pytest.fixture
def db(tmp_path, monkeypatch):
    import datastore
    path = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return tmp_path


def test_cutoff_comes_from_the_connector_column_name():
    assert bu.actuals_through("actuals_apr_oct") == ("2026-10", 7)
    assert bu.actuals_through("actuals_apr_dec") == ("2026-12", 9)
    assert bu.actuals_through("actuals_apr_feb") == ("2027-02", 11)
    with pytest.raises(ValueError):
        bu.actuals_through("actuals_to_date")


def test_parse_reads_every_section_and_the_cutoff():
    snap = bu.parse(_file())
    assert snap["actuals_through"] == "2026-10" and snap["months_closed"] == 7
    assert len(snap["grants"]) == 2 and len(snap["lines"]) == 2 and len(snap["heads"]) == 4
    assert snap["grants"][0]["actuals"] == 400000


@pytest.mark.parametrize("bad, why", [
    ({"lines": {"md5": "0" * 32}}, "md5"),          # a row mis-copied
    ({"heads": {"n": 5}}, "rows"),                   # a row dropped
    ({"lines": None}, "missing"),                    # a section left out
    ({"head": "#budget-utilisation fy=2026-27 actuals=actuals_to_date"}, "cut-off"),
])
def test_anything_off_is_refused(bad, why):
    with pytest.raises(ValueError, match=why):
        bu.parse(_file(**bad))


def test_pickup_loads_once_and_a_bad_file_keeps_the_previous_snapshot(db):
    p = db / "util.txt"
    p.write_text(_file())
    assert bu.pickup(str(p))[0] == "loaded"
    assert bu.pickup(str(p))[0] == "unchanged"
    p.write_text(_file(lines={"md5": "0" * 32}))
    assert bu.pickup(str(p))[0] == "refused"
    assert bu.snapshot()["lines"][0]["line"] == "Teachers"           # previous one kept
    assert bu.pickup(str(db / "absent.txt"))[0] == "missing"


def test_for_grant_matches_the_crm_code_and_rolls_up_expense_heads(db):
    bu.load(_file())
    b = bu.for_grant(" exf-org ")
    assert b["found"] and b["budget_app_code"] == "EXF-ORG-BA"
    assert (b["actuals"], b["projection"]) == (400000, 350000)
    assert [l["line"] for l in b["lines"]] == ["Teachers", "Travel"]
    assert b["heads"][0] == {"category": "staff", "actual": 300000, "projection": 250000}
    assert bu.for_grant("NOPE")["found"] is False and bu.for_grant("")["found"] is False


def test_grant_page_reads_it_and_the_rpc_is_a_read():
    import server
    assert server.RPC["getGrantBudget"] is bu.getGrantBudget and "getGrantBudget" in server._READ_OK
    page = (ROOT / "apps_script" / "modules" / "grant_page.js").read_text()
    assert "_grantBudgetHtml(p.budget" in page and "_grantAllocCard" not in page


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node not installed")
def test_over_budget_flag_follows_the_rounded_percent():
    """A line a few rupees over its budget shows 100% and must not be red; 101% is."""
    import json
    import subprocess
    js = (ROOT / "apps_script" / "modules" / "grant_budget.js").read_text()
    probe = js + "\nconsole.log(JSON.stringify([_gbOver(530004,530000),_gbOver(535400,530000),_gbOver(8700,0),_gbPct(1,0)]));"
    out = subprocess.run(["node", "-e", probe], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [False, True, False, None]


_LINES_STUBS = """
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function aesc(s){return esc(s).replace(/"/g,'&quot;');}
function gnum(v){return parseFloat(v)||0;}
function money(n,c){return fmtMoney(n,c);}
function _inlineText(){return '';}
function _canEdit(){return false;}
"""


def _line_table(lines, as_html=False, **over):
    """The Line items table drawn by the real fmt.js, ui_table.js and grant_budget.js:
    ([(heading, second line)], [[(cell text, sort value, is red)] per row, the Total row last])."""
    import json
    import re
    import subprocess
    mods = ROOT / "apps_script" / "modules"
    b = dict({"found": True, "fy": "2026-27", "actuals_through": "2026-10", "months_closed": 7, "pulled_at": "2026-12-18",
              "funds": sum(l[1] for l in lines), "actuals": sum(l[2] for l in lines),
              "projection": sum(l[3] for l in lines), "heads": [], "check": None,
              "lines": [dict(zip(("line", "funds", "actuals", "projection"), l)) for l in lines]}, **over)
    js = _LINES_STUBS + "".join((mods / f).read_text() + "\n" for f in ("fmt.js", "ui_table.js", "grant_budget.js"))
    js += ("console.log(_grantBudgetHtml(" + json.dumps(b) + ",{g:{fy27_amount:'1000000'},id:'GR-EXF',cur:'INR',"
           "year:{nn:27,label:'FY27'},pull:{label:'FY27',matches:true}}));")
    html = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    if as_html:
        return html
    t = html[html.index("gb-lines"):]
    t = t[:t.index("</table>")]
    heads = [(re.sub(r"<div.*", "", h), "".join(re.findall(r'uit-sub">([^<]*)', h))) for h in re.findall(r"<th\b[^>]*>(.*?)</th>", t)]
    rows = [[(re.sub(r"<[^>]*>", "", body), "".join(re.findall(r'data-sort="([^"]*)"', attrs)), "text-red-700" in body)
             for attrs, body in re.findall(r"<td([^>]*)>(.*?)</td>", r)] for r in re.findall(r"<tr[^>]*>(.*?)</tr>", t.split("<tbody>")[1])]
    return heads, rows


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node not installed")
def test_line_items_columns():
    """Akshay's columns (22 Dec 2026). The month and the period come from the pull, and the red and
    the words of the last column follow one rule (_gbOver), so they cannot disagree."""
    heads, rows = _line_table([("Teachers", 600000, 400000, 272000), ("Travel", 400000, 268000, 100000),
                               ("Books", 500000, 300000, 200000), ("Rent", 530000, 300000, 230004),
                               ("(grant level)", 0, 100000, 0)])
    assert heads == [("Line item", ""), ("Committed Budget", ""), ("Actuals (till Oct 2026)", "7 of 12 months, FY27"),
                     ("Projections", ""), ("Actuals + Projections", ""), ("Actuals + Projections - Committed Budget", ""),
                     ("% Overspend / Underspend", "")]
    assert [c[0] for c in rows[0]] == ["Teachers", "₹6.0L", "₹4.0L", "₹2.7L", "₹6.7L", "+₹72,000", "12% over"]
    assert [r[5:] for r in rows] == [
        [("+₹72,000", "72000", True), ("12% over", "12", True)],
        [("−₹32,000", "-32000", False), ("8% under", "-8", False)],
        [("₹0", "0", False), ("On budget", "0", False)],
        [("+₹4", "4", False), ("On budget", "0", False)],          # 100% once rounded: not red, not "over"
        [("+₹1.0L", "100000", False), ("—", "", False)],           # no committed budget: nothing to be a % of
        [("+₹1.4L", "", True), ("7% over", "", True)]]                 # the Total row
    assert not any(c[2] for r in rows for c in r[:5])


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node not installed")
def test_line_items_total_is_the_grants_own_figure():
    """Akshay, 22 Dec 2026: a total row. It is the pull's grant total, the figure the summary above the
    table shows. The Budget app can list the spend tied to no line on two rows, each with all of it,
    so the rows can add up to more than the grant spent; the box then says so."""
    lines = [("Teachers", 600000, 300000, 200000), ("Travel", 400000, 100000, 100000)]
    total = [("Total", False), ("₹10.0L", False), ("₹4.0L", False), ("₹3.0L", False), ("₹7.0L", False),
             ("−₹3.0L", False), ("30% under", False)]
    assert [(c[0], c[2]) for c in _line_table(lines)[1][-1]] == total
    assert "not the Total" not in _line_table(lines, as_html=True)
    twice = lines + [("(grant level) Actuals", 0, 50000, 0), ("(grant level) Projection", 0, 50000, 0)]
    own = dict(funds=1000000, actuals=450000, projection=300000)
    assert [c[0] for c in _line_table(twice, **own)[1][-1]][2:5] == ["₹4.5L", "₹3.0L", "₹7.5L"], "counted once"
    assert "₹8.0L actuals + projections, not the Total" in _line_table(twice, as_html=True, **own)
    html = _line_table(lines, as_html=True)
    assert html.index("</tbody>") < html.index("<tfoot>") < html.index("Total</td>"), "outside the sorted rows"


@pytest.mark.skipif(__import__("shutil").which("node") is None, reason="node not installed")
def test_line_items_heading_follows_the_pull():
    line = [("Teachers", 600000, 400000, 200000)]
    assert _line_table(line, actuals_through="2027-01", months_closed=10)[0][2] == ("Actuals (till Jan 2027)", "10 of 12 months, FY27")
    assert _line_table(line, actuals_through="", months_closed=0)[0][2] == ("Actuals", "")


# --- Committed: the donor line budgets, written to grant_allocations on load (18 Dec 2026) ---

def _file_with(lines):
    head = "#budget-utilisation fy=2026-27 actuals=actuals_apr_oct projection=projection_nov_mar pulled=2026-12-18T08:06"
    return head + "\n" + _section("grants", GRANTS) + _section("lines", lines) + _section("heads", HEADS)


def _committed():
    return {(r["grant_code"], r["line_item"]): (float(r["annual_inr"]), r["source"])
            for r in webdb.rows("grant_allocations", "fy=? AND measure=?", (bu.FY, "Committed"))}


def test_load_writes_the_line_budgets_as_committed_on_the_crm_code(db):
    """Keyed on the CRM code (EXF-ORG), not the Budget app's (EXF-ORG-BA): Giving's mismatch flag
    compares against the CRM grant. A line with no funds promises nothing and is left out."""
    webdb.replace_grant_allocations(bu.FY, [{"grant_code": "EXF-ORG", "line_item": "Old line", "measure": "Committed",
                                             "annual_inr": 9}], source="csv", measures=["Committed"])
    webdb.replace_grant_allocations(bu.FY, [{"grant_code": "EXF-ORG-BA", "line_item": "Teachers",
                                             "measure": "Allocated - Budget", "annual_inr": 5}],
                                    source="api", measures=["Allocated - Budget"])
    bu.load(_file_with(LINES + ["EXF-ORG-BA|Books|0|5000|0"]))
    assert _committed() == {("EXF-ORG", "Teachers"): (600000.0, "connector"),
                            ("EXF-ORG", "Travel"): (400000.0, "connector")}     # the old export row is gone
    assert len(webdb.rows("grant_allocations", "measure=?", ("Allocated - Budget",))) == 1   # left alone


def test_a_pull_with_no_line_funds_is_refused_and_keeps_committed(db):
    bu.load(_file_with(LINES))
    with pytest.raises(ValueError, match="no donor line"):
        bu.load(_file_with(["EXF-ORG-BA|Teachers|0|1|1"]))
    assert len(_committed()) == 2


# --- FR's check against the MoU or grant document ------------------------------------------

def _grant(code="EXF-ORG", gid="GR-EXF"):
    webdb.insert("grants", {"grant_id": gid, "grant_code": code, "account": "Example Foundation",
                            "grant_name": "Example grant", "status": "Signed", "entity": "AF India",
                            "currency": "INR", "archived": "", "created_by": "t", "created_at": webdb.now_iso()})


def test_check_is_unchecked_then_stored_then_goes_stale_when_the_lines_change(db):
    bu.load(_file_with(LINES))
    _grant()
    assert bu.for_grant("EXF-ORG", grant_id="GR-EXF")["check"] == {"state": "unchecked", "total": 1000000}
    out = bu.setGrantBudgetCheck("fr@example.org", "GR-EXF", "matches")
    assert out["check"]["state"] == "matches" and out["check"]["by"] == "fr@example.org"
    bu.load(_file_with(["EXF-ORG-BA|Teachers|650000|300000|250000", LINES[1]]))
    c = bu.for_grant("EXF-ORG", grant_id="GR-EXF")["check"]
    assert c["state"] == "changed" and c["checked_total"] == 1000000 and c["total"] == 1050000
    assert bu.setGrantBudgetCheck("fr@example.org", "GR-EXF", "")["check"]["state"] == "unchecked"


def test_check_rules(db):
    bu.load(_file_with(LINES))
    _grant()
    _grant("ACT-SCH", "GR-ACT")                      # in the pull, but with no line budgets
    with pytest.raises(ValueError, match="say what differs"):
        bu.setGrantBudgetCheck("u", "GR-EXF", "differs")
    with pytest.raises(ValueError, match="invalid verdict"):
        bu.setGrantBudgetCheck("u", "GR-EXF", "looks fine")
    with pytest.raises(ValueError, match="nothing to check"):
        bu.setGrantBudgetCheck("u", "GR-ACT", "matches")
    assert bu.for_grant("ACT-SCH", grant_id="GR-ACT")["check"] is None
    assert bu.setGrantBudgetCheck("u", "GR-EXF", "no_document")["check"]["state"] == "no_document"


def test_the_check_reaches_the_grant_flags(db):
    import compliance
    bu.load(_file_with(LINES))
    _grant()
    g = webdb.one("grants", "grant_id", "GR-EXF")
    labels = lambda: {f["label"]: f for f in compliance.flags(g, [], compliance.health_context())}  # noqa: E731
    assert labels()["Line budget not checked"]["severity"] == "info"
    bu.setGrantBudgetCheck("u", "GR-EXF", "differs", "MoU has Travel at Rs 3,00,000")
    f = labels()["Line budget differs from MoU"]
    assert f["severity"] == "amber" and "Travel" in f["detail"]
    bu.setGrantBudgetCheck("u", "GR-EXF", "matches")
    assert not any(k.startswith("Line budget") for k in labels())


def test_the_check_is_not_open_to_the_chat_connector():
    import agent_permissions
    assert "setGrantBudgetCheck" in agent_permissions.NEVER


# --- Giving's Utilised reads the pull, as the grant page does (19 Dec 2026) -----------------

def _fa(g, year):
    return float(g.get(f"fy{year}_amount") or 0) + float(g.get(f"fy{year}_carry") or 0)


def test_utilised_is_the_pulls_actuals_over_funds_available(db):
    bu.load(_file())
    ctx = bu.utilised_context()
    g = {"grant_code": " exf-org ", "fy27_amount": "800000", "fy27_carry": "200000",
         "utilised_amount": "900000", "utilised_as_of": "2026-11-30"}   # hand figure is ignored
    assert bu.utilised(g, _fa, ctx) == {
        "utilised_source": "budget_app", "utilised_spent": 400000, "utilised_through": "2026-10",
        "utilised_year": 27, "utilised_base": 1000000.0, "utilised_pct": 40}
    # Halves round up, like the grant page's Math.round (Python's round(62.5) would say 62).
    assert bu._pct(625, 1000) == 63 and bu._pct(1, 0) == ""
    assert bu.utilised({"grant_code": "EXF-ORG"}, _fa, ctx)["utilised_pct"] == ""   # no funds that year


def test_a_grant_the_pull_does_not_carry_keeps_the_hand_figure(db):
    bu.load(_file())
    ctx = bu.utilised_context()
    hand = {"grant_code": "AFU-EXAMPLE", "entity": "AF India", "fy27_amount": "600000",
            "utilised_amount": "450000", "utilised_as_of": "2026-11-30"}
    u = bu.utilised(hand, _fa, ctx)
    assert (u["utilised_source"], u["utilised_spent"], u["utilised_through"], u["utilised_pct"]) == (
        "hand", 450000.0, "2026-11-30", 75)
    nocode = dict(hand, grant_code="")                 # no grant code: never matched to the pull
    assert bu.utilised(nocode, _fa, ctx)["utilised_source"] == "hand"
    blank = bu.utilised({"grant_code": "AFU-EXAMPLE"}, _fa, ctx)
    assert blank["utilised_source"] == "" and blank["utilised_pct"] == "" and blank["utilised_spent"] == ""
    # Before the first pull every grant falls back.
    assert bu.utilised(dict(hand, grant_code="EXF-ORG"), _fa, {})["utilised_source"] == "hand"


def test_giving_rows_carry_it_and_read_the_snapshot_once(db, monkeypatch):
    import server
    bu.load(_file())
    webdb.insert("accounts", {"account_id": "ACC-EXF", "account_name": "Example Foundation", "archived": ""})
    for gid, code in (("GR-EXF", "EXF-ORG"), ("GR-ACME", "ACM-ORG")):
        webdb.insert("grants", {"grant_id": gid, "grant_code": code, "account": "Example Foundation",
                                "grant_name": "Example grant", "status": "Signed",
                                "entity": "AF India", "currency": "INR", "archived": "",
                                "fy27_amount": "800000", "fy27_carry": "200000",
                                "utilised_amount": "900000", "utilised_as_of": "2026-11-30"})
    reads = []
    real = bu.snapshot
    monkeypatch.setattr(bu, "snapshot", lambda fy=bu.FY: reads.append(fy) or real(fy))
    rows = {g["grant_id"]: g for g in server.getPipeline("u")["AF India"]["grants"]}
    per_request = len(reads)
    reads.clear()
    _three = dict(webdb.one("grants", "grant_id", "GR-ACME"), grant_id="GR-THREE")
    webdb.insert("grants", _three)
    server.getPipeline("u")
    assert len(reads) == per_request <= 2       # one more row, no more reads: built once, not per row
    assert (rows["GR-EXF"]["utilised_source"], rows["GR-EXF"]["utilised_pct"]) == ("budget_app", 40)
    assert (rows["GR-ACME"]["utilised_source"], rows["GR-ACME"]["utilised_pct"]) == ("hand", 90)
    assert rows["GR-EXF"]["utilised_amount"] == "900000"            # the editable field rides as it was


def test_get_grant_projection_is_gone():
    import server
    assert not hasattr(server, "getGrantProjection") and "getGrantProjection" not in server.RPC
