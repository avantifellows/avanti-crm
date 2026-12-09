"""Budget app → CRM feed 2: grant allocations (grant × line item × measure, monthly).

This is the export that carries the donor's own budget LINE ITEMS per grant, with three
measures each. The tests pin the things that would quietly corrupt money on the grant page:

  1. **The 12 monthly columns land in FISCAL order** (Apr→Mar), matched on the month name,
     so next April's export — whose headers carry a different calendar year — still reads
     correctly without a code change.
  2. **It never merges into `budget_lines`.** That table is the FR-authored Consolidated
     Budgets sheet, which the CRM owns and feeds OUTWARD; this export disagrees with it,
     so an ingest must leave it untouched.
  3. **It fails safe.** The ingest replaces the FY wholesale, so a shapeless export is
     refused and the previous allocations survive.
  4. **Reconciliation uses budget_feed's own filter** (live, AF India, Approved/Signed)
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
HDR = ("Donor,Donor Code,FC/NFC,Grant Code,Grant Name,Commitment Status,Carry Forward,"
       "Line Item,Measure,Annual (INR),Months Total (INR),"
       "Apr 2026 (INR),May 2026 (INR),Jun 2026 (INR),Jul 2026 (INR),Aug 2026 (INR),"
       "Sep 2026 (INR),Oct 2026 (INR),Nov 2026 (INR),Dec 2026 (INR),Jan 2027 (INR),"
       "Feb 2027 (INR),Mar 2027 (INR)\n")


def _row(code, line, measure, annual, months=None, donor="Acme Trust"):
    m = months or [0] * 12
    return (f'{donor},ACM,NFC,{code},{code} Programme,Committed,Full Utilisation,'
            f'"{line}",{measure},{annual},{sum(m)},' + ",".join(str(x) for x in m) + "\n")


def _csv(tmp_path, body, name="alloc.csv"):
    p = tmp_path / name
    p.write_text(HDR + body)
    return str(p)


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


# --- the monthly columns ----------------------------------------------------------

def test_months_land_in_fiscal_order(alloc_db, tmp_path):
    """April is month 0 and March is month 11 — the Indian fiscal year, matching
    budget_feed._MONTH_COLS and budget_lines' budget_april..budget_march."""
    months = [100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 1100, 1200]
    path = _csv(tmp_path, _row("G-1", "Teachers", "Committed", 7800, months))
    n, _ = budget_api.refresh_allocations(FY, path=path)
    assert n == 1
    got = budget_api.grant_allocations(FY, "G-1")["lines"][0]["measures"]["Committed"]
    assert got["months"] == [float(x) for x in months]      # Apr first, Mar last
    assert got["months_total"] == 7800.0


def test_a_later_export_year_still_reads(alloc_db, tmp_path):
    """Headers are matched on the month NAME, so FY27-28's 'Apr 2027 (INR)' works too."""
    hdr = HDR.replace("2026 (INR)", "2027 (INR)").replace("2027 (INR),Feb", "2028 (INR),Feb")
    p = tmp_path / "next.csv"
    p.write_text(hdr + _row("G-1", "Teachers", "Committed", 1200, [100] * 12))
    n, _ = budget_api.refresh_allocations("2027-28", path=str(p))
    assert n == 1
    assert budget_api.grant_allocations("2027-28", "G-1")["lines"][0]["measures"]["Committed"]["months"][0] == 100.0


def test_amounts_survive_commas_and_a_rupee_sign(alloc_db, tmp_path):
    body = ('Acme Trust,ACM,NFC,G-1,G-1 Programme,Committed,Full Utilisation,'
            '"Devices, books",Committed,"1,200.50","1,200.50",'
            + ",".join(["100.00"] * 11) + ",100.50\n")
    path = _csv(tmp_path, body)
    budget_api.refresh_allocations(FY, path=path)
    line = budget_api.grant_allocations(FY, "G-1")["lines"][0]
    assert line["line_item"] == "Devices, books"          # a comma inside the line item
    assert line["measures"]["Committed"]["annual"] == 1200.5


# --- three measures per line ------------------------------------------------------

def test_all_three_measures_hang_off_one_line_item(alloc_db, tmp_path):
    body = (_row("G-1", "Teachers", "Committed", 1000, [100] * 10)
            + _row("G-1", "Teachers", "Allocated - Budget", 800, [80] * 10)
            + _row("G-1", "Teachers", "Allocated - Projection", 750, [75] * 10))
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, body))
    out = budget_api.grant_allocations(FY, "G-1")
    assert len(out["lines"]) == 1                        # one line, three measures
    m = out["lines"][0]["measures"]
    assert (m["Committed"]["annual"], m["Allocated - Budget"]["annual"],
            m["Allocated - Projection"]["annual"]) == (1000.0, 800.0, 750.0)
    assert out["totals"] == {"Committed": 1000.0, "Allocated - Budget": 800.0,
                             "Allocated - Projection": 750.0}


def test_unspread_commitment_is_reported(alloc_db, tmp_path):
    """Annual > the 12-month split = committed money with no month against it. Real: 57 of
    342 committed lines on the 2026-27 export, ₹41.0M."""
    body = _row("G-1", "Teachers", "Committed", 1200, [50] * 12)   # 1200 annual, 600 spread
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, body))
    assert budget_api.grant_allocations(FY, "G-1")["unspread"] == 600.0


def test_grant_lookup_is_case_and_space_insensitive(alloc_db, tmp_path):
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("AFU-ITI-CoE", "Flex", "Committed", 10)))
    assert budget_api.grant_allocations(FY, " afu-iti-coe ")["lines"]
    assert budget_api.grant_allocations(FY, "NOPE")["lines"] == []


# --- separation from budget_lines -------------------------------------------------

def test_ingest_never_touches_budget_lines(alloc_db, tmp_path):
    """budget_lines is the CRM's own FR-authored sheet and the source of the OUTBOUND feed.
    The two disagree (26 of 38 shared codes matched on the 2026-27 export, 12 did not), so
    an allocations ingest must leave it exactly as it was."""
    with sqlite3.connect(alloc_db) as c:
        c.execute("CREATE TABLE IF NOT EXISTS budget_lines "
                  "(grant_code TEXT, line_item_for_mis_reporting TEXT, budget_total REAL)")
        c.execute("INSERT INTO budget_lines VALUES('G-1','Teachers',9999)")
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("G-1", "Teachers", "Committed", 1)))
    with sqlite3.connect(alloc_db) as c:
        assert c.execute("SELECT grant_code, budget_total FROM budget_lines").fetchall() \
            == [("G-1", 9999.0)]


# --- fail safe --------------------------------------------------------------------

@pytest.mark.parametrize("body,why", [
    ("", "no rows"),
    (_row("G-1", "Teachers", "Nonsense Measure", 100), "measure"),
    (_row("G-1", "Teachers", "Committed", 0), "zero"),
])
def test_a_shapeless_export_is_refused(alloc_db, tmp_path, body, why):
    ok = _csv(tmp_path, _row("G-OLD", "Kept", "Committed", 500), name="good.csv")
    budget_api.refresh_allocations(FY, path=ok)
    n, note = budget_api.refresh_allocations(FY, path=_csv(tmp_path, body, name="bad.csv"))
    assert n == 0 and why in note
    # the previous FY's allocations are still there
    assert budget_api.grant_allocations(FY, "G-OLD")["lines"]


def test_a_missing_file_writes_nothing(alloc_db, tmp_path):
    n, note = budget_api.refresh_allocations(FY, path=str(tmp_path / "absent.csv"))
    assert n == 0 and "missing" in note


def test_refresh_replaces_the_fy_wholesale(alloc_db, tmp_path):
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("G-1", "A", "Committed", 1), name="a.csv"))
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("G-2", "B", "Committed", 2), name="b.csv"))
    assert budget_api.grant_allocations(FY, "G-1")["lines"] == []      # gone, not doubled
    assert len(webdb.rows("grant_allocations", "fy=?", (FY,))) == 1


# --- reconciliation ---------------------------------------------------------------

def _grant(code, account, status="Approved", entity="AF India", fy27=1000, archived=""):
    webdb.insert("grants", {"grant_id": "GR-" + code, "grant_code": code, "account": account,
                            "grant_name": code + " grant", "status": status, "entity": entity,
                            "fy27_amount": fy27, "archived": archived, "currency": "INR",
                            "created_by": "t", "created_at": webdb.now_iso()})


def test_reconcile_names_the_grants_and_donors_the_budget_app_lacks(alloc_db, tmp_path):
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("HAVE-1", "Flex", "Committed", 500,
                                                                donor="Acme Trust")))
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


def test_reconcile_reports_a_budget_code_the_crm_does_not_have(alloc_db, tmp_path):
    """AIG-COE on the real export: a zero placeholder the CRM has never had."""
    budget_api.refresh_allocations(FY, path=_csv(
        tmp_path, _row("HAVE-1", "Flex", "Committed", 500) + _row("GHOST", "General", "Committed", 700)))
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
    al = budget_api.grant_allocations(FY, code)
    return {l["line_item"]: l["measures"] for l in al["lines"]}.get(line, {})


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
    assert "Committed" not in teachers                    # no endpoint carries it


def test_live_refresh_rewrites_allocated_and_keeps_the_exports_committed(alloc_db, tmp_path, monkeypatch):
    """The whole point: Committed (hand export) survives, the two Allocated measures are
    re-derived, and each measure reports its own provenance."""
    body = (_row("G1", "Rent", "Committed", 1000)
            + _row("G1", "Rent", "Allocated - Budget", 1)       # stale export figure
            + _row("G1", "Rent", "Allocated - Projection", 1)
            + _row("G1", "Utility Cost", "Committed", 300))    # nothing allocated to it
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, body))
    _serve_views(monkeypatch,
                 budget_body=_proj_row("G1", "Rent", 800),
                 projection_body=_proj_row("G1", "Rent", 750))
    budget_api.refresh_allocations_live(FY)

    rent = _measures("G1", "Rent")
    assert rent["Committed"]["annual"] == 1000
    assert rent["Allocated - Budget"]["annual"] == 800
    assert rent["Allocated - Projection"]["annual"] == 750
    # a committed line the budget app has not allocated to keeps showing, with nothing against it
    assert _measures("G1", "Utility Cost")["Committed"]["annual"] == 300
    assert "Allocated - Budget" not in _measures("G1", "Utility Cost")
    al = budget_api.grant_allocations(FY, "G1")
    assert al["sources"]["Committed"]["source"] == "csv"
    assert al["sources"]["Allocated - Budget"]["source"] == "api"
    assert al["totals"] == {"Committed": 1300, "Allocated - Budget": 800,
                            "Allocated - Projection": 750}
    # the export's grant-level header fields are carried onto the derived rows
    rows = webdb.rows("grant_allocations", "fy=? AND measure=?", (FY, "Allocated - Budget"))
    assert rows[0]["grant_name"] == "G1 Programme" and rows[0]["donor_code"] == "ACM"
    assert al["grant_name"] == "G1 Programme"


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


def test_one_view_failing_writes_neither_measure(alloc_db, tmp_path, monkeypatch):
    """Half a refresh would show a budget-vs-projection gap that is really a failed pull."""
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("G1", "Rent", "Allocated - Budget", 1)
                                                 + _row("G1", "Rent", "Allocated - Projection", 2)))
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


def test_boot_never_downgrades_a_table_that_is_part_live(alloc_db, tmp_path, monkeypatch):
    """grant_allocations is MIXED by design (csv Committed + api Allocated); the boot
    reload must treat that as live and leave it alone."""
    import server
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    budget_api.refresh_allocations(FY, path=_csv(tmp_path, _row("G1", "Rent", "Committed", 1000)))
    _serve_views(monkeypatch, budget_body=_proj_row("G1", "Rent", 800),
                 projection_body=_proj_row("G1", "Rent", 750))
    budget_api.refresh_allocations_live(FY)
    assert budget_api.stored_source("grant_allocations", FY) == "mixed"

    monkeypatch.setattr(budget_api, "ALLOC_CSV_PATH",
                        _csv(tmp_path, _row("G9", "Rent", "Committed", 5), name="new.csv"))
    monkeypatch.setattr(budget_api, "CSV_PATH", str(tmp_path / "missing.csv"))
    monkeypatch.setattr(requests, "get", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("boot must stay offline")))
    out = budget_api.boot_refresh(FY)
    assert "allocations kept" in out
    assert _measures("G1", "Rent")["Allocated - Budget"]["annual"] == 800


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


# --- Giving page freshness line + ↻ (budget_api.feed_status / refreshBudgetFeeds) --------

def test_feed_status_reports_the_live_and_committed_ages_separately(alloc_db):
    """Amount Mismatch reads Committed (hand export); No budget reads the live Allocated
    rows. One timestamp for both would let a fresh live pull vouch for a stale export."""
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


def test_refresh_button_is_the_nightly_pull_and_editor_only(alloc_db, monkeypatch):
    import server
    monkeypatch.setattr(budget_api, "nightly_refresh", lambda: {"grant_allocations": 2})
    out = budget_api.refreshBudgetFeeds("u")
    assert out["refreshed"] == {"grant_allocations": 2} and "live_at" in out["status"]
    assert server.RPC["refreshBudgetFeeds"] is budget_api.refreshBudgetFeeds
    assert "refreshBudgetFeeds" not in server._READ_OK       # rewrites three tables


def test_dashboard_payload_carries_the_feed_status(alloc_db, monkeypatch):
    import server
    monkeypatch.setattr(server, "getPipeline", lambda user, back=0: {})
    monkeypatch.setattr(server, "getNeedsCounts", lambda user: {})
    assert set(server.getDashboard("u")["budget_feed"]) >= {"live_at", "committed_at"}


def test_the_committed_export_lives_beside_the_db_not_in_git(monkeypatch):
    """The Committed export names individual donors against the amounts they gave, so it
    lives next to the live DB (/data/budget_exports/ on the VM) and never in the repo's
    data/sources/, which deploy.sh rsyncs and git tracks (moved 2026-09-24)."""
    import importlib
    import pathlib
    monkeypatch.delenv("AVANTI_ALLOCATIONS_CSV", raising=False)
    import budget_api as ba
    ba = importlib.reload(ba)
    p = pathlib.Path(ba.ALLOC_CSV_PATH)
    assert p.parent.name == "budget_exports"
    assert p.parent.parent == pathlib.Path(webdb.DB_PATH).resolve().parent
    assert "data/sources" not in p.as_posix()
    monkeypatch.setenv("AVANTI_ALLOCATIONS_CSV", "/elsewhere/x.csv")
    assert importlib.reload(ba).ALLOC_CSV_PATH == "/elsewhere/x.csv"
    monkeypatch.delenv("AVANTI_ALLOCATIONS_CSV")
    importlib.reload(ba)


# --- the hourly pickup of a dropped Committed export -----------------------------------

def test_pickup_loads_a_new_export_then_noops_until_it_changes(alloc_db, tmp_path, monkeypatch):
    """The Mac drops the export; the VM's hourly task loads it once, and an unchanged file
    costs a hash and writes nothing. A changed file loads again."""
    monkeypatch.setattr(budget_api, "refresh_allocations_live",
                        lambda fy: (0, "none", "no token in tests"))
    p = _csv(tmp_path, _row("G1", "Rent", "Committed", 1000))
    assert budget_api.pickup_allocations(FY, path=p)[0] == "loaded"
    assert _measures("G1", "Rent")["Committed"]["annual"] == 1000
    assert budget_api.pickup_allocations(FY, path=p)[0] == "unchanged"
    _csv(tmp_path, _row("G1", "Rent", "Committed", 2500))          # same path, new content
    assert budget_api.pickup_allocations(FY, path=p)[0] == "loaded"
    assert _measures("G1", "Rent")["Committed"]["annual"] == 2500


def test_pickup_refuses_a_bad_export_keeps_the_old_one_and_retries(alloc_db, tmp_path,
                                                                   monkeypatch):
    """A shapeless file must not wipe the allocations, and its md5 must NOT be recorded as
    loaded — the next tick retries, so the failure keeps showing in the log instead of being
    marked done."""
    import hashlib
    monkeypatch.setattr(budget_api, "refresh_allocations_live",
                        lambda fy: (0, "none", "no token in tests"))
    good = _csv(tmp_path, _row("G1", "Rent", "Committed", 1000))
    budget_api.pickup_allocations(FY, path=good)
    bad = tmp_path / "bad.csv"
    bad.write_text("not,a,real,export\n1,2,3,4\n")
    status, _ = budget_api.pickup_allocations(FY, path=str(bad))
    assert status == "refused"
    assert _measures("G1", "Rent")["Committed"]["annual"] == 1000
    assert webdb.config_get(budget_api._pickup_key(FY)) != hashlib.md5(bad.read_bytes()).hexdigest()
    assert budget_api.pickup_allocations(FY, path=str(bad))[0] == "refused"   # retried, not skipped


def test_pickup_is_a_noop_when_no_export_was_dropped(alloc_db, tmp_path):
    assert budget_api.pickup_allocations(FY, path=str(tmp_path / "absent.csv"))[0] == "missing"
