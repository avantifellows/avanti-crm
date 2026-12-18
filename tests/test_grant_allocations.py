"""Budget app → CRM: grant allocations (grant × line item × measure, monthly).

The donor's budget LINE ITEMS per grant, three measures each. Since 18 Dec 2026 Committed comes
from the daily Budget connector pull (tests/test_budget_utilisation.py); the two Allocated
measures are derived live from the projection's two views (here). Pinned:

  1. **Each feed rewrites only its own measures**: a live refresh leaves Committed alone.
  2. **It fails safe**: one view failing, or a payload without DLI, writes nothing.
  3. **Reconciliation uses budget_feed's own filter** (live, AF India, Approved/Signed)
     rather than re-deriving what "committed" means.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import budget_api  # noqa: E402
import webdb  # noqa: E402

FY = "2026-27"


@pytest.fixture
def alloc_db(tmp_path, monkeypatch):
    import datastore
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return db


# --- reconciliation ---------------------------------------------------------------

def _committed(rows):
    """Seed Committed the way budget_utilisation.load() writes it."""
    webdb.replace_grant_allocations(FY, [{"grant_code": c, "line_item": l, "measure": "Committed",
                                          "annual_inr": a, "donor": d} for c, l, a, d in rows],
                                    source="connector", measures=["Committed"])


def _grant(code, account, status="Approved", entity="AF India", fy27=1000, archived=""):
    webdb.insert("grants", {"grant_id": "GR-" + code, "grant_code": code, "account": account,
                            "grant_name": code + " grant", "status": status, "entity": entity,
                            "fy27_amount": fy27, "archived": archived, "currency": "INR",
                            "created_by": "t", "created_at": webdb.now_iso()})


def test_reconcile_names_the_grants_and_donors_the_budget_app_lacks(alloc_db):
    _committed([("HAVE-1", "Flex", 500, "Acme Trust")])
    _grant("HAVE-1", "Acme Trust")                    # in both → not reported
    _grant("MISS-1", "Acme Trust", fy27=26200000)     # donor known budget-side
    _grant("MISS-2", "New Funder Ltd", fy27=594000)   # donor unknown → must be created
    _grant("NOPE-USA", "Acme Trust", entity="AF USA")         # not AF India → out of scope
    _grant("NOPE-SENT", "Acme Trust", status="Sent")          # not committed → out of scope
    _grant("NOPE-ARCH", "Acme Trust", archived="1")           # archived → out of scope

    r = budget_api.reconcile_allocations(FY)
    assert [m["grant_code"] for m in r["missing_from_budget"]] == ["MISS-1", "MISS-2"]
    assert r["missing_from_budget"][0]["fy_amount"] == 26200000.0     # fy27_amount for 2026-27
    assert r["missing_from_budget"][0]["donor_in_budget"] is True
    assert r["missing_from_budget"][1]["donor_in_budget"] is False
    assert [d["account"] for d in r["donors_to_create"]] == ["New Funder Ltd"]


def test_reconcile_reports_a_budget_code_the_crm_does_not_have(alloc_db):
    """AIG-COE on the real export: a zero placeholder the CRM has never had."""
    _committed([("HAVE-1", "Flex", 500, "Acme Trust"), ("GHOST", "General", 700, "Acme Trust")])
    _grant("HAVE-1", "Acme Trust")
    r = budget_api.reconcile_allocations(FY)
    assert [e["grant_code"] for e in r["extra_in_budget"]] == ["GHOST"]
    assert r["extra_in_budget"][0]["committed"] == 700.0


# --- the two Allocated measures, derived LIVE from the projection's two views -----------
# Since 2026-09-15: every grant-tagged projection row carries its donor line item (DLI), so
# ?view=budget summed by grant x DLI is "Allocated - Budget" and ?view=projection is
# "Allocated - Projection". Committed has no endpoint and stays the export's.

import requests  # noqa: E402

PROJ_HDR = ("Cost Centre,Business Unit,Department,Budget Owner,Expense Type,Expense Head,"
            "Line Item,AF ID,Employee,Donor,Grant,DLI,FC/NFC,Donor Account,Annual (INR),"
            "Apr 2026 (INR),May 2026 (INR),Jun 2026 (INR),Jul 2026 (INR),Aug 2026 (INR),"
            "Sep 2026 (INR),Oct 2026 (INR),Nov 2026 (INR),Dec 2026 (INR),Jan 2027 (INR),"
            "Feb 2027 (INR),Mar 2027 (INR),Cost Centre ID\n")


def _proj_row(grant, dli, annual, months=None, cc="Tech", donor="Acme Trust", emp="A"):
    m = months or [0] * 12
    return (f"{cc},Product,{cc},Ravi,Personnel,Salaries - Tech,{emp},AF1,{emp},{donor},"
            f"{grant},\"{dli}\",FC,ICICI,{annual}," + ",".join(str(x) for x in m) + ",7\n")


class _Resp:
    def __init__(self, text, status=200):
        self.text, self.status_code = text, status
        self.headers = {"Content-Type": "text/csv"}

    @property
    def ok(self):
        return self.status_code < 400


def _serve_views(monkeypatch, budget_body, projection_body):
    """One fake budget app: the projection endpoint answering both views."""
    seen = []

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.append(dict(params or {}))
        if isinstance(budget_body, Exception) and params.get("view") == "budget":
            raise budget_body
        body = budget_body if params.get("view") == "budget" else projection_body
        return _Resp(PROJ_HDR + body)
    monkeypatch.setattr(requests, "get", fake_get)
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "budget-app-key")
    return seen


def _measures(code, line):
    """{measure: {annual, months_total, months, source}} for one grant x line, read off the table."""
    out = {}
    for r in webdb.rows("grant_allocations", "fy=?", (FY,)):
        if r["grant_code"] == code and r["line_item"] == line:
            out[r["measure"]] = {"annual": float(r["annual_inr"] or 0),
                                 "months_total": float(r["months_total_inr"] or 0),
                                 "months": [float(r[c] or 0) for c in webdb.ALLOC_MONTH_COLS],
                                 "source": r["source"]}
    return out


def test_two_views_sum_by_grant_and_dli_into_the_two_allocated_measures(alloc_db, monkeypatch):
    """Two employees booked against the same donor line add up; a second line stays apart;
    the months come through in fiscal order and months_total is their sum."""
    m1 = [100] * 12
    m2 = [50] * 11 + [55]
    _serve_views(monkeypatch,
                 budget_body=_proj_row("G1", "Centre teachers (3)", 1200, m1, emp="A")
                 + _proj_row("G1", "Centre teachers (3)", 655, m2, emp="B")
                 + _proj_row("G1", "Rent", 400),
                 projection_body=_proj_row("G1", "Centre teachers (3)", 900, [75] * 12))
    n, source, _ = budget_api.refresh_allocations_live(FY)
    assert (n, source) == (3, "api")
    teachers = _measures("G1", "Centre teachers (3)")
    assert teachers["Allocated - Budget"]["annual"] == 1855
    assert teachers["Allocated - Budget"]["months"] == [150] * 11 + [155]
    assert teachers["Allocated - Budget"]["months_total"] == 1805
    assert teachers["Allocated - Projection"]["annual"] == 900
    assert _measures("G1", "Rent")["Allocated - Budget"]["annual"] == 400
    assert "Committed" not in teachers                    # the connector pull carries it, not the API


def test_live_refresh_rewrites_allocated_and_keeps_the_connectors_committed(alloc_db, monkeypatch):
    """Committed (the connector pull's) survives, the two Allocated measures are re-derived,
    and each keeps its own source."""
    _committed([("G1", "Rent", 1000, ""), ("G1", "Utility Cost", 300, "")])   # nothing allocated to Utility
    webdb.replace_grant_allocations(FY, [{"grant_code": "G1", "line_item": "Rent", "measure": m,
                                          "annual_inr": 1} for m in ("Allocated - Budget", "Allocated - Projection")],
                                    source="api", measures=["Allocated - Budget", "Allocated - Projection"])
    _serve_views(monkeypatch,
                 budget_body=_proj_row("G1", "Rent", 800),
                 projection_body=_proj_row("G1", "Rent", 750))
    budget_api.refresh_allocations_live(FY)

    rent = _measures("G1", "Rent")
    assert rent["Committed"]["annual"] == 1000 and rent["Committed"]["source"] == "connector"
    assert rent["Allocated - Budget"]["annual"] == 800 and rent["Allocated - Budget"]["source"] == "api"
    assert rent["Allocated - Projection"]["annual"] == 750
    assert _measures("G1", "Utility Cost").keys() == {"Committed"}
    assert budget_api.stored_source("grant_allocations", FY) == "mixed"


def test_a_grant_with_no_dli_lands_under_one_named_line(alloc_db, monkeypatch):
    _serve_views(monkeypatch, budget_body=_proj_row("G2", "", 500),
                 projection_body=_proj_row("G2", "Rent", 10))
    budget_api.refresh_allocations_live(FY)
    assert _measures("G2", budget_api._UNASSIGNED_LINE)["Allocated - Budget"]["annual"] == 500


def test_untagged_projection_rows_are_not_allocations(alloc_db, monkeypatch):
    _serve_views(monkeypatch, budget_body=_proj_row("", "Rent", 500) + _proj_row("G3", "Rent", 5),
                 projection_body=_proj_row("G3", "Rent", 5))
    n, _, _ = budget_api.refresh_allocations_live(FY)
    assert n == 2
    assert {r["grant_code"] for r in webdb.rows("grant_allocations", "fy=?", (FY,))} == {"G3"}


def test_one_view_failing_writes_neither_measure(alloc_db, monkeypatch):
    """Half a refresh would show a budget-vs-projection gap that is really a failed pull."""
    for m, v in (("Allocated - Budget", 1), ("Allocated - Projection", 2)):
        webdb.replace_grant_allocations(FY, [{"grant_code": "G1", "line_item": "Rent", "measure": m,
                                              "annual_inr": v}], source="api", measures=[m])
    _serve_views(monkeypatch, budget_body=requests.ConnectionError("down"),
                 projection_body=_proj_row("G1", "Rent", 750))
    n, source, note = budget_api.refresh_allocations_live(FY)
    assert (n, source) == (0, "none") and "view=budget" in note
    rent = _measures("G1", "Rent")
    assert rent["Allocated - Budget"]["annual"] == 1 and rent["Allocated - Projection"]["annual"] == 2


def test_a_payload_without_the_dli_column_is_refused(alloc_db, monkeypatch):
    """If the budget app ever drops DLI, every grant would collapse into one line — refuse."""
    hdr_no_dli = PROJ_HDR.replace("DLI,", "")
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "k")
    monkeypatch.setattr(requests, "get", lambda *a, **k: _Resp(
        hdr_no_dli + "Tech,Product,Tech,V,Personnel,Head,Line,AF1,A,Acme,G1,FC,ICICI,100,"
        + ",".join(["0"] * 12) + ",7\n"))
    n, source, note = budget_api.refresh_allocations_live(FY)
    assert n == 0 and "DLI" in note


def test_replace_by_measure_refuses_rows_outside_the_set(alloc_db):
    with pytest.raises(ValueError):
        webdb.replace_grant_allocations(FY, [{"grant_code": "G", "line_item": "x",
                                              "measure": "Committed"}],
                                        source="api", measures=["Allocated - Budget"])


def test_nightly_hook_includes_the_derived_allocations(alloc_db, monkeypatch):
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "k")

    def by_url(url, params=None, headers=None, timeout=None):
        if "cost-centres" in url:
            return _Resp("cost_centre,business_unit,department,budget_owner,annual_budget\n"
                         "Tech,Product,Tech,Ravi,5000000\n")
        return _Resp(PROJ_HDR + _proj_row("G1", "Rent", 800))
    monkeypatch.setattr(requests, "get", by_url)
    assert budget_api.nightly_refresh() == {"budget_projection": 1, "cost_centre_budgets": 1,
                                            "grant_allocations": 2}
    assert webdb.rows("budget_projection", "fy=?", (FY,))[0]["dli"] == "Rent"


# --- Giving page freshness line (budget_api.feed_status) --------

def test_feed_status_reports_the_live_and_committed_ages_separately(alloc_db):
    """Budget mismatch reads Committed (the connector pull); No budget reads the live Allocated
    rows. One timestamp for both would let a fresh API pull vouch for an old connector load."""
    webdb.replace_grant_allocations(FY, [{"grant_code": "G1", "line_item": "Rent",
                                          "measure": "Committed", "annual_inr": 100}], source="csv")
    with webdb._conn() as c:
        c.execute("UPDATE grant_allocations SET updated_at='2026-09-16 10:55'")
    webdb.replace_grant_allocations(FY, [{"grant_code": "G1", "line_item": "Rent",
                                          "measure": "Allocated - Budget", "annual_inr": 80}],
                                    source="api", measures=["Allocated - Budget"])
    st = budget_api.feed_status(FY)
    assert st["committed_at"] == "2026-09-16T10:55:00Z"      # UTC, marked as such
    assert st["live_at"].endswith("Z") and st["live_at"] > st["committed_at"]


def test_feed_status_on_an_empty_table_is_blank_not_an_error(alloc_db):
    st = budget_api.feed_status(FY)
    assert (st["live_at"], st["committed_at"]) == ("", "")


def test_dashboard_payload_carries_the_feed_status(alloc_db, monkeypatch):
    import server
    monkeypatch.setattr(server, "getPipeline", lambda user, back=0: {})
    monkeypatch.setattr(server, "getNeedsCounts", lambda user: {})
    assert set(server.getDashboard("u")["budget_feed"]) >= {"live_at", "committed_at"}
