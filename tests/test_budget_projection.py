"""Budget-Dashboard projection ingest + per-grant reconciliation flags.

The projection is a monthly per-line allocation the Budget Dashboard exports, already
grant- and expense-head-tagged. We ingest it into `budget_projection` and cross-check each
grant against its CRM cost_centre tag (the CRM is source of truth). These tests pin the
flag logic on a small synthetic universe so it runs without the prod snapshot.

Flag rules under test (physical/program cost centres only — shared-service centres like
Finance/HR are excluded so the projection's spread of overhead doesn't flag everything):
  - absent   : grant has a budget_lines row but no projection allocation at all.
  - forward  : projection funds a physical centre the grant's CRM tag doesn't cover.
  - inverse  : grant is tagged to a physical centre with zero projection spend.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def proj_db(tmp_path, monkeypatch):
    import datastore
    import server
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    # reset the module caches so the fixture-fresh DB isn't shadowed across tests
    monkeypatch.setattr(server, "_PROJ_BUDGET_CACHE", None, raising=False)
    monkeypatch.setattr(server, "_EHM_CACHE", None, raising=False)

    now = webdb.now_iso()
    # Grants: each grant_id is also the projection "Grant" code.
    #  G-OK   : CRM-tagged to a physical centre the projection also funds → clean.
    #  G-FWD  : projection funds an EXTRA physical centre not in the CRM tag → forward flag.
    #  G-INV  : CRM-tagged to a physical centre with no projection spend → inverse flag.
    #  G-SHARE: projection funds only a shared-service centre (Finance) → NOT flagged.
    #  G-ABS  : in budget_lines but absent from the projection → absent flag.
    grants = [
        ("G-OK", "JNV Adilabad -  CoE"),
        ("G-FWD", "JNV Kohima -  CoE"),
        ("G-INV", "JNV Bundi -  CoE, JNV Cuttack -  CoE"),
        ("G-SHARE", "Finance"),
        ("G-ABS", "JNV Nagpur -  Nodal"),
    ]
    for gid, cc in grants:
        webdb.insert("grants", {"grant_id": gid, "account": "Acme", "grant_name": gid,
                                "status": "Approved", "cost_centre": cc, "currency": "INR",
                                "created_by": "t", "created_at": now})

    # budget_lines lives as a plain SQLite table in prod (pipeline-materialised); _rows
    # falls through to webdb.rows for it. Seed the four codes that HAVE donor budgets.
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE IF NOT EXISTS budget_lines "
                  "(donor_name TEXT, grant_name TEXT, grant_code TEXT, "
                  "line_item_for_mis_reporting TEXT, avanti_line_items TEXT, "
                  "personnel_non_personnel TEXT, budget_total REAL, budget_q1 REAL, "
                  "budget_q2 REAL, budget_q3 REAL, budget_q4 REAL)")
        # varied line items to exercise the fuzzy head mapping: a teacher line (→Salaries -
        # Teachers), a device line (→Student Devices), and an ambiguous one (→unmapped).
        lines = [("Centre teachers (6)", "Personnel", 120000),
                 ("Chromebooks", "Non-Personnel", 40000),
                 ("Admin overhead", "Non-Personnel", 10000)]
        for gid in ("G-OK", "G-FWD", "G-INV", "G-ABS"):
            for li, pnp, amt in lines:
                c.execute("INSERT INTO budget_lines(donor_name,grant_code,"
                          "line_item_for_mis_reporting,personnel_non_personnel,budget_total) "
                          "VALUES(?,?,?,?,?)", ("Acme", gid, li, pnp, amt))

    # Projection rows (the ingest-normalised shape replace_budget_projection expects).
    def row(cc, head, gid, amt):
        return {"cost_centre": cc, "expense_type": "Personnel", "expense_head": head,
                "line_item": head, "employee": "", "donor": "Acme", "grant_id": gid,
                "amount_inr": amt, "pct_line": 100}
    proj = [
        row("JNV Adilabad -  CoE", "Salaries - Teachers", "G-OK", 10000),
        row("Finance", "Salaries - Non Teaching", "G-OK", 500),      # shared → never a flag
        row("JNV Kohima -  CoE", "Salaries - Teachers", "G-FWD", 8000),
        row("JNV Wardha -  CoE", "Salaries - Teachers", "G-FWD", 3000),   # EXTRA physical → forward
        # G-INV: projection only funds a shared centre, none of its tagged CoEs → inverse
        row("Finance", "Salaries - Program Management", "G-INV", 2000),
        row("Finance", "Consulting Expenses", "G-SHARE", 1500),      # only shared → no flag
        # G-ABS: deliberately no projection rows.
    ]
    webdb.replace_budget_projection(server._CC_FY, proj)
    server._PROJ_BUDGET_CACHE = None
    server._PROJ_INDEX_CACHE = None
    return server


def test_ingest_roundtrip(proj_db):
    rows = proj_db._budget_projection()
    assert len(rows) == 6
    assert round(sum(float(r["amount_inr"]) for r in rows)) == 25000
    assert {r["grant_id"] for r in rows if r["grant_id"]} == {"G-OK", "G-FWD", "G-INV", "G-SHARE"}


def test_absent_flag(proj_db):
    idx = proj_db._projection_grant_index()
    assert idx["G-ABS"]["absent_from_projection"] is True
    assert idx["G-ABS"]["has_flags"] is True
    # grants present in the projection are never "absent"
    assert idx["G-OK"]["absent_from_projection"] is False


def test_forward_mismatch(proj_db):
    idx = proj_db._projection_grant_index()
    # G-FWD funds JNV Wardha CoE, which it isn't CRM-tagged to.
    assert idx["G-FWD"]["cc_forward_mismatch"] == ["JNV Wardha -  CoE"]
    # G-OK's only physical centre matches its tag → no forward flag.
    assert idx["G-OK"]["cc_forward_mismatch"] == []


def test_inverse_unallocated(proj_db):
    idx = proj_db._projection_grant_index()
    # G-INV is tagged to two CoEs, neither gets projection spend.
    assert idx["G-INV"]["cc_inverse_unallocated"] == ["JNV Bundi -  CoE", "JNV Cuttack -  CoE"]
    assert idx["G-INV"]["has_flags"] is True


def test_shared_service_centre_never_flags(proj_db):
    idx = proj_db._projection_grant_index()
    # G-SHARE's only allocation is to Finance (shared-service) → no flags at all.
    assert idx["G-SHARE"]["cc_forward_mismatch"] == []
    assert idx["G-SHARE"]["cc_inverse_unallocated"] == []
    assert idx["G-SHARE"]["has_flags"] is False


def test_get_grant_projection_breakdown(proj_db):
    gp = proj_db.getGrantProjection("u", "G-FWD")
    assert gp["in_projection"] is True
    assert gp["total"] == 11000
    heads = {h["expense_head"]: h["amount"] for h in gp["by_head"]}
    assert heads["Salaries - Teachers"] == 11000
    # a grant with no projection returns a zeroed shell, not an error
    shell = proj_db.getGrantProjection("u", "G-ABS")
    assert shell["absent_from_projection"] is True and shell["by_head"] == []


def test_list_budget_lines_carries_flags(proj_db):
    rows = proj_db.listBudgetLines("u")
    by_code = {}
    for r in rows:
        by_code.setdefault(r["grant_code"], r)
    assert by_code["G-ABS"]["proj_absent"] == "1"
    assert by_code["G-FWD"]["proj_cc_forward"] == "JNV Wardha -  CoE"
    assert by_code["G-INV"]["proj_cc_inverse"]
    assert by_code["G-OK"]["proj_flag"] == ""      # clean grant, no chip


def test_refresh_reads_annual_header(proj_db, tmp_path):
    """The projection export now emits 'Annual (INR)' + 12 monthly columns (older dumps used
    'Amount (INR)' + '% of Line Item'). refresh must read the annual total from either header,
    strip thousands commas, and ignore the monthly columns."""
    csv = tmp_path / "proj.csv"
    csv.write_text(
        "Cost Centre,Business Unit,Department,Budget Owner,Expense Type,Expense Head,"
        "Line Item,AF ID,Employee,Donor,Grant,DLI,FC/NFC,Donor Account,Annual (INR),"
        "Apr 2026,May 2026\n"
        'JNV Kohima -  CoE,Program,PMU,Asha,Personnel,Salaries - Teachers,Teacher,,,'
        'Acme,G-FWD,,,,"1,200",700,500\n')
    proj_db._PROJ_BUDGET_CACHE = None
    n = proj_db.refresh_budget_projection(path=str(csv))
    assert n == 1
    rows = proj_db._budget_projection()
    assert len(rows) == 1
    assert rows[0]["amount_inr"] == 1200.0          # annual total, comma stripped
    assert rows[0]["grant_id"] == "G-FWD"


# --- expense-head mapping (the editable line-item tag) --------------------------------

def test_fuzzy_seed_maps_lines_to_canonical_heads(proj_db):
    ehm = proj_db._expense_head_map()
    assert ehm["Centre teachers (6)"]["expense_head"] == "Salaries - Teachers"
    assert ehm["Centre teachers (6)"]["source"] == "fuzzy"
    assert ehm["Chromebooks"]["expense_head"] == "Student Devices"
    # "Admin overhead" (Non-Personnel, no keyword) stays unmapped for a human to tag
    assert ehm["Admin overhead"]["expense_head"] == ""


def test_list_budget_lines_carries_canonical_head(proj_db):
    rows = proj_db.listBudgetLines("u")
    teach = next(r for r in rows if r["line_item_for_mis_reporting"] == "Centre teachers (6)")
    assert teach["canonical_head"] == "Salaries - Teachers"
    assert teach["head_confidence"] == "high"


def test_tag_override_is_sticky(proj_db):
    proj_db.setExpenseHeadTag("u", "Admin overhead", "Consulting Expenses")
    ehm = proj_db._expense_head_map()
    assert ehm["Admin overhead"]["expense_head"] == "Consulting Expenses"
    assert ehm["Admin overhead"]["source"] == "manual"
    # a re-seed must NOT clobber the manual override
    proj_db._seed_expense_head_map()
    proj_db._EHM_CACHE = None
    assert proj_db._expense_head_map()["Admin overhead"]["source"] == "manual"


def test_set_invalid_head_rejected(proj_db):
    import pytest as _pt
    with _pt.raises(ValueError):
        proj_db.setExpenseHeadTag("u", "Chromebooks", "Not A Real Head")


def test_get_expense_heads(proj_db):
    heads = proj_db.getExpenseHeads("u")
    assert len(heads) == 24
    assert {"head": "Salaries - Teachers", "type": "Personnel"} in heads
    assert {"head": "Books and Materials", "type": "Non-Personnel"} in heads


# --- the monthly split (2026-09-16) ---------------------------------------------------
def test_the_twelve_monthly_columns_are_stored_and_summed(proj_db):
    """The feed always served them and budget_api always parsed them; until now they were
    dropped, so any window narrower than the year had to be pro-rated from the annual."""
    import server
    import webdb

    webdb.replace_budget_projection("2026-27", [dict(
        cost_centre="JNV PMU", grant_id="G-M", amount_inr=1200, pct_line=0,
        **{m: 100 for m in webdb.MONTH_COLS})], source="api")
    server._budget_projection.cache_clear() if hasattr(server._budget_projection, "cache_clear") else None
    e = server._projection_grant_index().get("G-M")
    assert e and e["total"] == 1200
    assert e["months"] == [100] * 12


def test_remaining_reads_the_split_instead_of_pro_rating(proj_db):
    import server
    import webdb

    entry = {"total": 1200, "months": [100] * 12}
    # From September (fiscal index 5) there are seven months left: Sep–Mar.
    r = server._proj_remaining(entry, from_index=5)
    assert r == {"from_month": "Sep", "months_ahead": 7, "amount": 700}


def test_remaining_is_none_when_the_months_are_not_there_to_read(proj_db):
    """Rows ingested before the columns existed carry zeros. A silent 0 would read as
    'nothing left to re-tag' — the opposite of the truth — so it returns None instead."""
    import server

    assert server._proj_remaining({"total": 1200, "months": [0] * 12}) is None
    assert server._proj_remaining({"total": 1200, "months": []}) is None
    # …and when the split doesn't reconcile to the annual figure, it is not trustworthy.
    assert server._proj_remaining({"total": 1200, "months": [10] * 12}) is None


def test_the_fiscal_month_index_starts_at_april():
    import datetime

    import server

    assert server._fiscal_month_index(datetime.date(2026, 4, 15)) == 0
    assert server._fiscal_month_index(datetime.date(2026, 9, 16)) == 5
    assert server._fiscal_month_index(datetime.date(2027, 3, 31)) == 11
