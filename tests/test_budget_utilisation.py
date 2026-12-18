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
