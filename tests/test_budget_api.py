"""Budget app → CRM: the live per-line projection pull (budget_api.py).

The projection used to reach the CRM only as a hand-exported CSV, which went stale
silently. These tests pin the three things that make the live pull safe to trust:

  1. **One loose column map** handles the CSV export headers, snake_case JSON and
     camelCase JSON, so a spelling difference budget-side isn't a code change.
  2. **It fails SAFE, never empty.** The ingest is a wholesale DELETE + INSERT per FY,
     so a shapeless or zeroed payload must be REFUSED (fall back to the dump, keep the
     previous projection) rather than wiping a working table.
  3. **The source is recorded and reported.** A fallback to the old dump must never come
     back looking like a successful live refresh — that is the whole failure mode the
     live pull exists to remove.

No network: requests.get is monkeypatched everywhere.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest
import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import budget_api  # noqa: E402

FY = "2026-27"

CSV_BODY = (
    "Cost Centre,Business Unit,Department,Budget Owner,Expense Type,Expense Head,"
    "Line Item,AF ID,Employee,Donor,Grant,DLI,FC/NFC,Donor Account,Annual (INR),"
    "Apr 2026,May 2026\n"
    'JNV Kohima -  CoE,Program,PMU,Asha,Personnel,Salaries - Teachers,Teacher,,,'
    'Acme,G-FWD,,,,"1,200",700,500\n')


class _Resp:
    """Minimal requests.Response stand-in."""

    def __init__(self, body, status=200, ctype="application/json"):
        self._body = body
        self.status_code = status
        self.headers = {"Content-Type": ctype}

    @property
    def ok(self):
        return self.status_code < 400

    @property
    def text(self):
        import json
        return self._body if isinstance(self._body, str) else json.dumps(self._body)

    def json(self):
        import json
        return self._body if not isinstance(self._body, str) else json.loads(self._body)


@pytest.fixture
def api_db(tmp_path, monkeypatch):
    """A schema'd empty DB + a configured token, so the API path is the live one."""
    import datastore
    import webdb
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "s3cret")
    return webdb


def _serve(monkeypatch, resp, capture=None):
    def fake_get(url, params=None, headers=None, timeout=None):
        if capture is not None:
            capture.update({"url": url, "params": params, "headers": headers})
        if isinstance(resp, Exception):
            raise resp
        return resp
    monkeypatch.setattr(requests, "get", fake_get)


# --- the column map: one map, three payload dialects -------------------------------

def test_normalise_reads_csv_export_headers():
    import csv
    import io
    rows = budget_api.normalise_rows(csv.DictReader(io.StringIO(CSV_BODY)))
    assert len(rows) == 1
    r = rows[0]
    assert r["cost_centre"] == "JNV Kohima -  CoE"
    assert r["grant_id"] == "G-FWD"
    assert r["expense_head"] == "Salaries - Teachers"
    assert r["amount_inr"] == "1200"          # annual total, thousands comma stripped
    # the 12 monthly columns have no consumer and must not leak into the row
    assert "apr_2026" not in r and "may_2026" not in r


def test_normalise_reads_snake_and_camel_json():
    rows = budget_api.normalise_rows([
        {"cost_centre": "Finance", "expense_head": "Consulting Expenses",
         "grant_code": "G-OK", "annual_inr": 5000},
        {"costCentre": "Tech", "expenseHead": "Salaries - Tech",
         "grantId": "G-TWO", "annual": "7,500"},
    ])
    assert [r["cost_centre"] for r in rows] == ["Finance", "Tech"]
    # grant_code / grantId / Grant all land in the one join key
    assert [r["grant_id"] for r in rows] == ["G-OK", "G-TWO"]
    assert [r["amount_inr"] for r in rows] == ["5000", "7500"]


def test_annual_wins_over_amount_and_rupee_sign_is_stripped():
    """A payload carrying both takes the ANNUAL figure — never a partial one."""
    rows = budget_api.normalise_rows([{"Cost Centre": "Tech", "Grant": "G",
                                       "Annual (INR)": "₹9,000", "Amount (INR)": "750"}])
    assert rows[0]["amount_inr"] == "9000"


def test_unknown_columns_are_dropped_not_fatal():
    rows = budget_api.normalise_rows([{"Cost Centre": "Tech", "Grant": "G",
                                       "Annual (INR)": "10", "Brand New Column": "x"}])
    assert rows[0]["cost_centre"] == "Tech"
    assert "brand_new_column" not in rows[0]


# --- fail safe, never empty --------------------------------------------------------

@pytest.mark.parametrize("rows,why", [
    ([], "no rows"),
    ([{"cost_centre": "", "grant_id": "G", "amount_inr": "1"}], "cost_centre"),
    ([{"cost_centre": "Tech", "grant_id": "", "amount_inr": "1"}], "grant"),
    ([{"cost_centre": "Tech", "grant_id": "G", "amount_inr": "0"}], "zero"),
])
def test_usable_refuses_shapeless_payloads(rows, why):
    assert why in budget_api._usable(rows)


def test_usable_accepts_a_real_payload():
    assert budget_api._usable([{"cost_centre": "Tech", "grant_id": "G",
                                "amount_inr": "1200"}]) == ""


def test_junk_payload_is_refused_and_the_previous_projection_survives(api_db, monkeypatch, tmp_path):
    """The nightly hook's worst case: the endpoint answers 200 with something useless.
    api-only must write NOTHING rather than blanking a good table."""
    api_db.replace_budget_projection(FY, [{"cost_centre": "Tech", "grant_id": "G-OLD",
                                           "amount_inr": 5000}], source="csv")
    _serve(monkeypatch, _Resp([{"unrelated": "shape"}]))
    n, source, note = budget_api.refresh_projection(FY, prefer="api-only")
    assert (n, source) == (0, "none")
    assert "rejected" in note
    kept = api_db.rows("budget_projection", "fy=?", (FY,))
    assert [r["grant_id"] for r in kept] == ["G-OLD"]


@pytest.mark.parametrize("resp", [
    _Resp({"error": "nope"}, status=500),
    _Resp("<html>login</html>", status=403, ctype="text/html"),
    requests.ConnectionError("dns"),
])
def test_a_failed_pull_reports_why_and_returns_no_rows(monkeypatch, resp):
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "s3cret")
    _serve(monkeypatch, resp)
    rows, note = budget_api.fetch_projection(FY)
    assert rows == []
    assert note


def test_no_token_means_no_network_call(monkeypatch):
    monkeypatch.delenv("AVANTI_BUDGET_READ_TOKEN", raising=False)
    monkeypatch.delenv("AVANTI_BUDGET_API_TOKEN", raising=False)

    def boom(*a, **k):
        raise AssertionError("must not call the budget app without a token")
    monkeypatch.setattr(requests, "get", boom)
    rows, note = budget_api.fetch_projection(FY)
    assert rows == [] and "no AVANTI_BUDGET_READ_TOKEN" in note


def test_the_outbound_token_is_never_used_for_reads(monkeypatch):
    """AVANTI_BUDGET_API_TOKEN gates OUR outbound feed; the budget app does not accept it
    for reads (the CTO, when the endpoints went live). An earlier version fell back to it,
    which could only ever have produced a 401 that looked like a misconfigured secret."""
    monkeypatch.delenv("AVANTI_BUDGET_READ_TOKEN", raising=False)
    monkeypatch.setenv("AVANTI_BUDGET_API_TOKEN", "outbound-secret")
    assert budget_api.token() == ""                      # no fallback
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "budget-app-key")
    assert budget_api.token() == "budget-app-key"


# --- the wire: auth header, params, response dialects ------------------------------

def test_pull_sends_a_bearer_token_and_the_fy(monkeypatch):
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "s3cret")
    seen = {}
    _serve(monkeypatch, _Resp([{"Cost Centre": "Tech", "Grant": "G", "Annual (INR)": "10"}]), seen)
    rows, _ = budget_api.fetch_projection(FY)
    assert len(rows) == 1
    assert seen["headers"]["Authorization"] == "Bearer s3cret"
    assert seen["params"] == {"fy": FY}


@pytest.mark.parametrize("body,ctype", [
    ([{"Cost Centre": "Tech", "Grant": "G", "Annual (INR)": "10"}], "application/json"),
    ({"lines": [{"Cost Centre": "Tech", "Grant": "G", "Annual (INR)": "10"}]}, "application/json"),
    ("Cost Centre,Grant,Annual (INR)\nTech,G,10\n", "text/csv"),
])
def test_json_list_json_wrapper_and_csv_bodies_all_parse(monkeypatch, body, ctype):
    """The contract is unconfirmed (ask #2 in the internal BUDGET-APP-INTEGRATION doc, not in this repo), so all three
    plausible response shapes are accepted rather than pinning one."""
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "s3cret")
    _serve(monkeypatch, _Resp(body, ctype=ctype))
    rows, note = budget_api.fetch_projection(FY)
    assert len(rows) == 1 and rows[0]["cost_centre"] == "Tech", note


def test_projection_url_is_overridable_without_a_code_change(monkeypatch):
    monkeypatch.setenv("AVANTI_BUDGET_PROJECTION_URL", "https://b.example/x/proj")
    assert budget_api.projection_url() == "https://b.example/x/proj"


def test_the_live_endpoint_paths_are_the_documented_ones():
    """budget_poc/docs/API.md, live 2026-09-08. The .csv suffix matters — the earlier
    guess omitted it and would have 404'd."""
    assert budget_api.PROJECTION_PATH == "/api/v1/projection.csv"
    assert budget_api.COST_CENTRES_PATH == "/api/v1/cost-centres.csv"
    assert budget_api.projection_url() == "https://budget.avantifellows.org/api/v1/projection.csv"
    assert budget_api.cost_centres_url() == "https://budget.avantifellows.org/api/v1/cost-centres.csv"


def test_a_staging_base_url_redirects_both_feeds(monkeypatch):
    """The budget app keeps staging copies; pointing at them must not need a code change."""
    monkeypatch.setattr(budget_api, "BASE_URL", "https://budget-staging.avantifellows.org")
    assert budget_api.projection_url().startswith("https://budget-staging.")
    assert budget_api.cost_centres_url().startswith("https://budget-staging.")


@pytest.mark.parametrize("status,phrase", [
    (401, "not the budget app's API key"),
    (400, "only has the current FY"),
])
def test_the_documented_failures_are_named_not_lumped(monkeypatch, status, phrase):
    """401 = wrong key, 400 = an fy it won't serve. Both are actionable, so neither should
    read as a generic "HTTP nnn"."""
    monkeypatch.setenv("AVANTI_BUDGET_READ_TOKEN", "k")
    _serve(monkeypatch, _Resp("nope", status=status, ctype="text/plain"))
    rows, note = budget_api.fetch_projection(FY)
    assert rows == [] and phrase in note


# --- source selection + provenance -------------------------------------------------

def test_live_pull_wins_and_is_recorded_as_api(api_db, monkeypatch):
    _serve(monkeypatch, _Resp([{"Cost Centre": "Tech", "Grant": "G-NEW",
                                "Annual (INR)": "4,000"}]))
    n, source, _ = budget_api.refresh_projection(FY, prefer="api")
    assert (n, source) == (1, "api")
    st = budget_api.projection_status(FY)
    assert st["source"] == "api" and st["rows"] == 1 and st["grants"] == 1
    assert st["updated_at"] and st["live_available"] is True


def test_a_dead_endpoint_falls_back_to_the_dump_and_says_so(api_db, monkeypatch, tmp_path):
    csv_path = tmp_path / "proj.csv"
    csv_path.write_text(CSV_BODY)
    _serve(monkeypatch, requests.ConnectionError("down"))
    n, source, note = budget_api.refresh_projection(FY, path=str(csv_path), prefer="api")
    assert (n, source) == (1, "csv")
    assert "api:" in note and "csv:" in note          # both attempts are on the record
    assert budget_api.projection_status(FY)["source"] == "csv"


def test_csv_mode_never_touches_the_network(api_db, monkeypatch, tmp_path):
    csv_path = tmp_path / "proj.csv"
    csv_path.write_text(CSV_BODY)

    def boom(*a, **k):
        raise AssertionError("boot/bootstrap must not wait on the budget app")
    monkeypatch.setattr(requests, "get", boom)
    n, source, _ = budget_api.refresh_projection(FY, path=str(csv_path), prefer="csv")
    assert (n, source) == (1, "csv")


def test_api_only_mode_does_not_restamp_the_stale_dump(api_db, monkeypatch, tmp_path):
    """The nightly hook re-ingesting an unchanged CSV would relabel a stale dump as
    fresh — the exact confusion the provenance line is there to prevent."""
    csv_path = tmp_path / "proj.csv"
    csv_path.write_text(CSV_BODY)
    _serve(monkeypatch, requests.ConnectionError("down"))
    n, source, _ = budget_api.refresh_projection(FY, path=str(csv_path), prefer="api-only")
    assert (n, source) == (0, "none")
    assert budget_api.projection_status(FY)["rows"] == 0


def test_missing_dump_and_dead_endpoint_write_nothing(api_db, monkeypatch, tmp_path):
    _serve(monkeypatch, requests.ConnectionError("down"))
    n, source, note = budget_api.refresh_projection(
        FY, path=str(tmp_path / "absent.csv"), prefer="api")
    assert (n, source) == (0, "none")
    assert "missing" in note


# --- the server seam still behaves ------------------------------------------------

def test_server_refresh_keeps_its_csv_signature(api_db, monkeypatch, tmp_path):
    """server.refresh_budget_projection(path=...) is called by the boot step and the
    existing projection tests; it must stay a row count over the CSV dump."""
    import server
    csv_path = tmp_path / "proj.csv"
    csv_path.write_text(CSV_BODY)
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    assert server.refresh_budget_projection(path=str(csv_path), prefer="csv") == 1
    n, source, _ = server.refresh_budget_projection_full(path=str(csv_path), prefer="csv")
    assert (n, source) == (1, "csv")


def test_refresh_rpc_reports_the_source_it_actually_got(api_db, monkeypatch, tmp_path):
    """The ↻ button's payload: a CSV fallback must not come back looking like a live pull."""
    import server
    csv_path = tmp_path / "proj.csv"
    csv_path.write_text(CSV_BODY)
    monkeypatch.setattr(budget_api, "CSV_PATH", str(csv_path), raising=False)
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    _serve(monkeypatch, requests.ConnectionError("down"))
    out = budget_api.refreshBudgetProjection("u")
    assert out["source"] == "csv" and out["rows"] == 1
    _serve(monkeypatch, _Resp([{"Cost Centre": "Tech", "Grant": "G-NEW",
                                "Annual (INR)": "4000"}]))
    out = budget_api.refreshBudgetProjection("u")
    assert out["source"] == "api" and out["grants"] == 1


def test_both_rpcs_are_registered_under_their_own_names():
    import server
    assert server.RPC["refreshBudgetProjection"] is budget_api.refreshBudgetProjection
    assert server.RPC["getProjectionStatus"] is budget_api.getProjectionStatus


def test_nightly_hook_pulls_both_live_feeds(api_db, monkeypatch):
    """The /admin/refresh hook covers the projection AND the annual cost-centre budgets —
    both endpoints are live, so both should refresh without a human."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)

    def by_url(url, params=None, headers=None, timeout=None):
        if "cost-centres" in url:
            return _Resp("cost_centre,business_unit,department,budget_owner,annual_budget\n"
                         "Tech,Product,Tech,Ravi,5000000\n", ctype="text/csv")
        return _Resp([{"Cost Centre": "Tech", "Grant": "G-NEW", "Annual (INR)": "4000"}])
    monkeypatch.setattr(requests, "get", by_url)
    assert budget_api.nightly_refresh() == {"budget_projection": 1, "cost_centre_budgets": 1}


def test_nightly_hook_reports_only_what_came_from_the_api(api_db, monkeypatch):
    """A feed that fell back to its dump must not be reported as refreshed, and one feed
    failing must not stop the other."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)

    def only_cc(url, params=None, headers=None, timeout=None):
        if "cost-centres" in url:
            return _Resp("cost_centre,annual_budget\nTech,5000000\n", ctype="text/csv")
        raise requests.ConnectionError("projection down")
    monkeypatch.setattr(requests, "get", only_cc)
    assert budget_api.nightly_refresh() == {"cost_centre_budgets": 1}


def test_nightly_hook_makes_no_call_without_a_token(monkeypatch):
    monkeypatch.delenv("AVANTI_BUDGET_READ_TOKEN", raising=False)
    monkeypatch.delenv("AVANTI_BUDGET_API_TOKEN", raising=False)

    def boom(*a, **k):
        raise AssertionError("no token ⇒ no budget-app call")
    monkeypatch.setattr(requests, "get", boom)
    assert budget_api.nightly_refresh() == {}


# --- boot must not downgrade a live pull to the dump --------------------------------
# The 2026-09-09 bug: boot_refresh ran prefer="csv" unconditionally and replace_* swaps
# the FY wholesale, so every restart put the 21 Jul dump back over the nightly api pull.

def _dump(tmp_path, grant="G-CSV", amount="1000"):
    p = tmp_path / "proj.csv"
    p.write_text(f"Cost Centre,Grant,Annual (INR)\nTech,{grant},{amount}\n")
    return str(p)


def test_stored_source_reads_what_is_in_the_table(api_db, monkeypatch):
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    assert budget_api.stored_source("budget_projection", FY) == ""
    api_db.replace_budget_projection(FY, [{"cost_centre": "Tech", "grant_id": "G1",
                                           "amount_inr": 5}], source="api")
    assert budget_api.stored_source("budget_projection", FY) == "api"


def test_boot_keeps_a_live_projection_instead_of_reloading_the_dump(api_db, tmp_path, monkeypatch):
    """A restart with api rows in the table must leave them alone — the dump is the
    fallback, and re-reading it here silently reverted prod to seven-week-old numbers."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    api_db.replace_budget_projection(FY, [{"cost_centre": "Tech", "grant_id": "G-LIVE",
                                           "amount_inr": 4000}], source="api")
    monkeypatch.setattr(budget_api, "CSV_PATH", _dump(tmp_path), raising=False)

    def boom(*a, **k):
        raise AssertionError("boot must stay offline — no budget-app call")
    monkeypatch.setattr(requests, "get", boom)

    out = budget_api.boot_refresh(FY)
    assert "kept" in out
    rows = api_db.rows("budget_projection", "fy=?", (FY,))
    assert [r["grant_id"] for r in rows] == ["G-LIVE"]
    assert budget_api.stored_source("budget_projection", FY) == "api"


def test_boot_still_reloads_the_dump_over_an_older_dump(api_db, tmp_path, monkeypatch):
    """The reload has to keep working for its real purpose: a dump deploy.sh just
    rsynced replacing the previous dump."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    api_db.replace_budget_projection(FY, [{"cost_centre": "Tech", "grant_id": "G-OLD",
                                           "amount_inr": 1}], source="csv")
    monkeypatch.setattr(budget_api, "CSV_PATH", _dump(tmp_path, grant="G-FRESH"), raising=False)
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("boot must stay offline")))

    budget_api.boot_refresh(FY)
    rows = api_db.rows("budget_projection", "fy=?", (FY,))
    assert [r["grant_id"] for r in rows] == ["G-FRESH"]
    assert budget_api.stored_source("budget_projection", FY) == "csv"


def test_boot_bootstraps_an_empty_table_from_the_dump(api_db, tmp_path, monkeypatch):
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    monkeypatch.setattr(budget_api, "CSV_PATH", _dump(tmp_path, grant="G-BOOT"), raising=False)
    budget_api.boot_refresh(FY)
    assert [r["grant_id"] for r in api_db.rows("budget_projection", "fy=?", (FY,))] == ["G-BOOT"]


def test_cost_centre_boot_reload_keeps_a_live_pull_too(api_db, monkeypatch):
    """Same downgrade existed on the second live feed."""
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    api_db.replace_cost_centre_budgets(FY, [{"cost_centre": "Tech", "annual_budget": 5000000}],
                                       source="api")
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("boot must stay offline")))
    assert "kept" in str(budget_api.boot_refresh_cost_centres(FY))
    assert budget_api.stored_source("cost_centre_budgets", FY) == "api"


def test_post_boot_refresh_pulls_the_live_feeds(api_db, monkeypatch):
    """What actually makes prod converge to the API after a restart, instead of waiting
    for the next nightly /admin/refresh."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)

    def by_url(url, params=None, headers=None, timeout=None):
        if "cost-centres" in url:
            return _Resp("cost_centre,annual_budget\nTech,5000000\n", ctype="text/csv")
        return _Resp([{"Cost Centre": "Tech", "Grant": "G-API", "Annual (INR)": "4000"}])
    monkeypatch.setattr(requests, "get", by_url)

    assert budget_api.post_boot_refresh(FY) == {"budget_projection": 1,
                                                "cost_centre_budgets": 1}
    assert budget_api.stored_source("budget_projection", FY) == "api"


# --- The budget app's documented contract, headers verbatim (budget_poc/docs/API.md) ---------
# Confirmed live 2026-09-09. Both endpoints grew a budget-side `cost_centre_id`; the
# loader must drop it rather than choke, and must still find the annual figure.

_CTO_CC_HEADERS = ("cost_centre_id,cost_centre,business_unit,department,budget_owner,"
                   "annual_budget,dash_allocated,dash_remaining,personnel,non_personnel,view,fy")


def test_projection_keeps_the_cost_centre_id_column(api_db, monkeypatch):
    """projection.csv carries `Cost Centre ID` as its last column, and we now KEEP it —
    it is the join key that replaces the >=6-char substring name match."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    body = ("Cost Centre,Grant,Expense Head,Annual (INR),Cost Centre ID\n"
            "Tech,EXF-ORG,Salaries - Tech,4000000,cc-17\n")
    _serve(monkeypatch, _Resp(body, ctype="text/csv"))
    rows, note = budget_api.fetch_projection(FY)
    assert len(rows) == 1, note
    assert rows[0]["grant_id"] == "EXF-ORG"
    assert rows[0]["cost_centre"] == "Tech"
    assert rows[0]["amount_inr"] == "4000000"
    assert rows[0]["cost_centre_id"] == "cc-17"


def test_projection_without_an_id_column_still_ingests(api_db, monkeypatch):
    """The dump in data/sources/ predates the id. A missing column must come through
    blank, not raise — the ingest replaces the FY wholesale, so a raise here would be a
    silent fallback to nothing."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    _serve(monkeypatch, _Resp("Cost Centre,Grant,Annual (INR)\nTech,G1,10\n",
                              ctype="text/csv"))
    rows, _ = budget_api.fetch_projection(FY)
    assert rows[0]["cost_centre_id"] == ""


def test_cost_centre_id_reaches_the_table(api_db, monkeypatch):
    """End to end: endpoint -> normalise -> replace_budget_projection -> SQLite column."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    _serve(monkeypatch, _Resp("Cost Centre,Grant,Annual (INR),Cost Centre ID\n"
                              "Tech,EXF-ORG,4000000,cc-17\n", ctype="text/csv"))
    n, source, note = budget_api.refresh_projection(FY, prefer="api-only")
    assert (n, source) == (1, "api"), note
    row = api_db.rows("budget_projection", "fy=?", (FY,))[0]
    assert row["cost_centre_id"] == "cc-17"
    assert row["grant_id"] == "EXF-ORG"


def test_cost_centres_reads_the_documented_header_row(api_db, monkeypatch):
    """The full header set the budget app documents, in its order — including the four extras
    (personnel, non_personnel, view, fy) and the leading cost_centre_id we drop."""
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    body = (_CTO_CC_HEADERS + "\n"
            "cc-17,Tech,Product,Tech,Ravi,5000000,4200000,800000,3000000,2000000,projection,2026-27\n")
    _serve(monkeypatch, _Resp(body, ctype="text/csv"))
    rows, note = budget_api.fetch_cost_centres(FY)
    assert len(rows) == 1, note
    r = rows[0]
    assert r["cost_centre"] == "Tech"
    assert r["budget_owner"] == "Ravi"
    assert int(r["annual_budget"]) == 5000000
    assert int(r["dash_remaining"]) == 800000
    assert r["cost_centre_id"] == "cc-17"
    for dropped in ("personnel", "non_personnel", "view", "fy"):
        assert dropped not in r


def test_the_pull_asks_for_the_documented_paths_and_sends_a_bearer(api_db, monkeypatch):
    """Path suffix, fy param and Authorization header pinned — a 404 or 401 here falls
    back to the dump silently, which is exactly how this went unnoticed for a day."""
    seen: dict = {}
    _serve(monkeypatch, _Resp("Cost Centre,Grant,Annual (INR)\nTech,G1,10\n",
                              ctype="text/csv"), capture=seen)
    budget_api.fetch_projection(FY)
    assert seen["url"].endswith("/api/v1/projection.csv")
    assert seen["url"].startswith("https://budget.avantifellows.org")
    assert seen["params"] == {"fy": FY}
    assert seen["headers"]["Authorization"] == "Bearer s3cret"


def test_a_wrong_fy_is_reported_not_swallowed(api_db, monkeypatch):
    """Any fy but the current one returns 400 rather than a wrong file — the note must
    say so instead of reading as a generic outage."""
    _serve(monkeypatch, _Resp("", status=400))
    rows, note = budget_api.fetch_projection("2025-26")
    assert rows == []
    assert "400" in note and "2025-26" in note


def test_the_base_url_can_point_at_budget_staging(monkeypatch):
    """The budget app keeps staging copies at budget-staging with a staging key; the loader must
    be testable against them without a code change."""
    monkeypatch.setenv("AVANTI_BUDGET_PROJECTION_URL",
                       "https://budget-staging.avantifellows.org/api/v1/projection.csv")
    assert budget_api.projection_url() == (
        "https://budget-staging.avantifellows.org/api/v1/projection.csv")


def test_cost_centre_id_reaches_the_cost_centre_table(api_db, monkeypatch):
    """Same round trip for Feed 1, where the id is the LEADING column."""
    import server
    monkeypatch.setattr(server, "_CC_BUDGET_CACHE", None, raising=False)
    _serve(monkeypatch, _Resp(_CTO_CC_HEADERS + "\n"
                              "cc-17,Tech,Product,Tech,Ravi,5000000,4200000,800000,"
                              "3000000,2000000,projection,2026-27\n", ctype="text/csv"))
    import server as srv
    n, source, note = srv.refresh_cost_centre_budgets_full(prefer="api-only")
    assert (n, source) == (1, "api"), note
    row = api_db.rows("cost_centre_budgets", "fy=?", (FY,))[0]
    assert row["cost_centre_id"] == "cc-17"
    assert row["cost_centre"] == "Tech"


def test_the_id_column_is_added_to_an_existing_prod_table(tmp_path, monkeypatch):
    """The path that actually runs on prod boot: the table already exists WITHOUT
    cost_centre_id, so _COLUMN_MIGRATIONS has to ALTER it in. A fresh-DB test never
    exercises this — HUMAN_DDL alone would look fine and prod would still 'no such
    column' on the first write."""
    import datastore
    import webdb
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)

    import sqlite3
    # The REAL pre-2026-09-09 DDL for both tables, i.e. today's minus cost_centre_id.
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE budget_projection ("
                  "fy TEXT, cost_centre TEXT, business_unit TEXT, department TEXT, "
                  "budget_owner TEXT, expense_type TEXT, expense_head TEXT, "
                  "line_item TEXT, employee TEXT, donor TEXT, grant_id TEXT, "
                  "amount_inr REAL DEFAULT 0, pct_line REAL DEFAULT 0, "
                  "source TEXT, updated_at TEXT)")
        c.execute("CREATE TABLE cost_centre_budgets ("
                  "fy TEXT, cost_centre TEXT, business_unit TEXT, department TEXT, "
                  "budget_owner TEXT, annual_budget INTEGER DEFAULT 0, "
                  "dash_allocated INTEGER DEFAULT 0, dash_remaining INTEGER DEFAULT 0, "
                  "source TEXT, updated_at TEXT, PRIMARY KEY(fy, cost_centre))")
        c.execute("INSERT INTO budget_projection(fy,cost_centre,grant_id,amount_inr,"
                  "source,updated_at) VALUES('2026-27','Tech','G1',10,'csv','x')")

    webdb.ensure_schema()

    for tbl in ("budget_projection", "cost_centre_budgets"):
        cols = {r["name"] for r in webdb.query(f'PRAGMA table_info("{tbl}")')} \
            if hasattr(webdb, "query") else None
        if cols is None:
            with sqlite3.connect(db) as c:
                cols = {r[1] for r in c.execute(f'PRAGMA table_info("{tbl}")')}
        assert "cost_centre_id" in cols, f"{tbl} was not migrated"

    # and the pre-existing row survived the ALTER with a NULL id, not a wipe
    rows = webdb.rows("budget_projection", "fy=?", ("2026-27",))
    assert len(rows) == 1 and rows[0]["grant_id"] == "G1"

    # the writers must work against the migrated table
    assert webdb.replace_budget_projection(
        "2026-27", [{"cost_centre": "Tech", "grant_id": "G2",
                     "cost_centre_id": "cc-9", "amount_inr": 5}], source="api") == 1
    assert webdb.rows("budget_projection", "fy=?", ("2026-27",))[0]["cost_centre_id"] == "cc-9"
    assert webdb.replace_cost_centre_budgets(
        "2026-27", [{"cost_centre": "Tech", "cost_centre_id": "cc-9",
                     "annual_budget": 100}], source="api") == 1
    assert webdb.rows("cost_centre_budgets", "fy=?", ("2026-27",))[0]["cost_centre_id"] == "cc-9"
