"""Ask #1, live 2026-09-08: annual rupees per cost centre, pulled from the budget app.

`GET /api/v1/cost-centres.csv?fy=…` returns one row per active cost centre, with headers
that are already the `cost_centre_budgets` column names. It replaces the hand-exported
`data/sources/cost_centre_budgets_fy2026-27.csv`, which was five weeks stale the last time
anyone measured — eight live cost centres were missing from the CRM entirely.

What these tests protect:
  - the endpoint's **extra** columns (cost_centre_id, personnel, non_personnel, view, fy)
    are dropped, not written, and its rupee formats survive `int()`;
  - the pull **fails safe**: the write replaces the FY wholesale, so a shapeless payload is
    refused and the funding page keeps the budgets it had;
  - a fallback to the dump is reported as `csv`, never as a live refresh.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import budget_api  # noqa: E402
import webdb  # noqa: E402

FY = "2026-27"
# exactly the headers the budget app documents, extras included
LIVE_CSV = (
    "cost_centre_id,cost_centre,business_unit,department,budget_owner,annual_budget,"
    "dash_allocated,dash_remaining,personnel,non_personnel,view,fy\n"
    "cc_001,JNV Bellary -  Nodal,Program,Physical Centres,Asha,5000000,4000000,1000000,"
    "3000000,2000000,projection,2026-27\n"
    "cc_002,Fundraising,Central,Fundraising,Asha,2500000,2000000,500000,"
    "1500000,1000000,projection,2026-27\n")


class _Resp:
    def __init__(self, body, status=200, ctype="text/csv"):
        self._body, self.status_code = body, status
        self.headers = {"Content-Type": ctype}

    @property
    def ok(self):
        return self.status_code < 400

    @property
    def text(self):
        return self._body


@pytest.fixture
def cc_db(tmp_path, monkeypatch):
    import datastore
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "budget-app-key")
    return db


def _serve(monkeypatch, resp, capture=None):
    def fake_get(url, params=None, headers=None, timeout=None):
        if capture is not None:
            capture.update({"url": url, "params": params, "headers": headers})
        if isinstance(resp, Exception):
            raise resp
        return resp
    monkeypatch.setattr(requests, "get", fake_get)


# --- the payload -------------------------------------------------------------------

def test_the_documented_headers_map_straight_onto_the_table(cc_db, monkeypatch):
    _serve(monkeypatch, _Resp(LIVE_CSV))
    rows, note = budget_api.fetch_cost_centres(FY)
    assert len(rows) == 2, note
    assert rows[0] == {"cost_centre": "JNV Bellary -  Nodal", "business_unit": "Program",
                       "department": "Physical Centres", "budget_owner": "Asha",
                       "cost_centre_id": "cc_001",
                       "annual_budget": "5000000", "dash_allocated": "4000000",
                       "dash_remaining": "1000000"}
    # cost_centre_id is STORED as of 2026-09-09 — it is the join key that replaces the
    # name match. The remaining extras still have no consumer and must not leak in.
    for extra in ("personnel", "non_personnel", "view", "fy"):
        assert extra not in rows[0]


@pytest.mark.parametrize("raw,want", [
    ("5000000", "5000000"),
    ('"5,000,000"', "5000000"),      # thousands separators
    ("5000000.00", "5000000"),       # whole rupees with a decimal tail — int() would raise
    ("₹5000000", "5000000"),
])
def test_rupee_formats_survive_the_int_cast(cc_db, monkeypatch, raw, want):
    """replace_cost_centre_budgets casts straight to int(), so anything it can't take has
    to be cleaned here or the whole refresh dies on one row."""
    _serve(monkeypatch, _Resp(f"cost_centre,annual_budget\nTech,{raw}\n"))
    rows, _ = budget_api.fetch_cost_centres(FY)
    assert rows[0]["annual_budget"] == want
    assert webdb.replace_cost_centre_budgets(FY, rows, source="api") == 1
    assert webdb.rows("cost_centre_budgets", "fy=?", (FY,))[0]["annual_budget"] == int(want)


def test_a_row_without_a_cost_centre_is_dropped(cc_db, monkeypatch):
    _serve(monkeypatch, _Resp("cost_centre,annual_budget\n,5000\nTech,6000\n"))
    rows, _ = budget_api.fetch_cost_centres(FY)
    assert [r["cost_centre"] for r in rows] == ["Tech"]


# --- fail safe ---------------------------------------------------------------------

@pytest.mark.parametrize("body,why", [
    ("cost_centre,annual_budget\n", "no rows"),
    ("cost_centre,annual_budget\nTech,0\n", "every annual_budget is zero"),
    ("cost_centre,annual_budget\nTech,not-a-number\n", "not a whole number"),
])
def test_a_shapeless_payload_is_refused(cc_db, monkeypatch, body, why):
    _serve(monkeypatch, _Resp(body))
    rows, note = budget_api.fetch_cost_centres(FY)
    assert rows == [] and why in note


def test_a_refused_payload_leaves_the_previous_budgets_alone(cc_db, monkeypatch):
    """api-only, as the nightly hook runs it: the funding page must not empty."""
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    webdb.replace_cost_centre_budgets(FY, [{"cost_centre": "Kept", "annual_budget": "77"}],
                                      source="csv")
    _serve(monkeypatch, _Resp("cost_centre,annual_budget\nTech,0\n"))
    n, source, note = server.refresh_cost_centre_budgets_full(prefer="api-only")
    assert (n, source) == (0, "none") and "rejected" in note
    kept = webdb.rows("cost_centre_budgets", "fy=?", (FY,))
    assert [r["cost_centre"] for r in kept] == ["Kept"]


@pytest.mark.parametrize("status,phrase", [
    (401, "not the budget app's API key"),
    (400, "only has the current FY"),
])
def test_the_documented_failures_are_named(cc_db, monkeypatch, status, phrase):
    _serve(monkeypatch, _Resp("nope", status=status, ctype="text/plain"))
    rows, note = budget_api.fetch_cost_centres(FY)
    assert rows == [] and phrase in note


# --- source selection -------------------------------------------------------------

def test_live_wins_and_is_recorded_as_api(cc_db, monkeypatch, tmp_path):
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    _serve(monkeypatch, _Resp(LIVE_CSV))
    n, source, _ = server.refresh_cost_centre_budgets_full(prefer="api")
    assert (n, source) == (2, "api")
    assert {r["source"] for r in webdb.rows("cost_centre_budgets", "fy=?", (FY,))} == {"api"}


def test_a_dead_endpoint_falls_back_to_the_dump_and_says_csv(cc_db, monkeypatch, tmp_path):
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    dump = tmp_path / "cc.csv"
    dump.write_text("cost_centre,business_unit,department,budget_owner,annual_budget\n"
                    "Tech,Product,Tech,Ravi,900\n")
    _serve(monkeypatch, requests.ConnectionError("down"))
    n, source, note = server.refresh_cost_centre_budgets_full(path=str(dump), prefer="api")
    assert (n, source) == (1, "csv")
    assert "api:" in note and "csv:" in note


def test_csv_mode_never_touches_the_network(cc_db, monkeypatch, tmp_path):
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    dump = tmp_path / "cc.csv"
    dump.write_text("cost_centre,annual_budget\nTech,900\n")

    def boom(*a, **k):
        raise AssertionError("boot must not wait on the budget app")
    monkeypatch.setattr(requests, "get", boom)
    assert server.refresh_cost_centre_budgets(path=str(dump), prefer="csv") == 1


def test_the_dump_format_still_loads(cc_db, monkeypatch, tmp_path):
    """The hand-exported dump is the fallback — its format must keep parsing through the new
    normaliser. The real dump is budget data and lives in GCS (data/sources/), not in git, so
    this uses a fake one with the dump's exact header."""
    import server
    dump = tmp_path / "cost_centre_budgets_fy2026-27.csv"
    dump.write_text(
        "cost_centre,business_unit,department,budget_owner,annual_budget,allocated,remaining\n"
        "CEO Office,HO,CEO Office,Asha,1000000,600000,400000\n"
        "Fundraising,HO,Fundraising,Ravi,2000000,1500000,500000\n"
        "JNV Example - Nodal,Program,Physical Centres,Ravi,3000000,0,3000000\n")
    monkeypatch.setattr(server, "_CC_CSV_PATH", str(dump))
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    n, source, note = server.refresh_cost_centre_budgets_full(prefer="csv")
    assert source == "csv" and n == 3, note
