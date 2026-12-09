"""Cutting the locked Consolidated Budgets sheet out of the loop (2026-09-16).

The sheet tab was the FY2026-27 budgeting input and was **locked on 31 March 2026**. The
CRM went on re-reading it nightly into `budget_lines` and shipping those rows to the budget
app as each grant's Committed, so six months on a frozen March snapshot was presented as
the CRM's live assertion: 21 of 44 committed grants disagreed with the budget app and 13
carried ₹3.81 cr more Committed than the CRM had funds for.

Under rule 2 of the CRM/budget contract the budget app owns line items. So: the nightly
read is gone, the feed carries only CRM-owned fields, the table is stamped frozen, and the
committed-budget gate reads the budget app's own line items instead of the dead sheet.

The gate's fallback semantics are the subtle part and have their own tests below: a source
that cannot be READ disables the rule ("can't tell"), while an empty or absent one does not
("nothing is budgeted" — the gate must fire). Collapsing those two would switch the gate off
for everyone the first time an ingest produced no rows.
"""
import sqlite3

import pytest

import grant_guards as gg


@pytest.fixture()
def db(tmp_path, monkeypatch):
    import datastore
    import webdb

    path = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return webdb, path


def _budget_lines(path, codes):
    """budget_lines is pipeline-materialised, not in HUMAN_DDL, so a test that needs it
    makes it itself."""
    with sqlite3.connect(path) as c:
        c.execute("CREATE TABLE IF NOT EXISTS budget_lines (grant_code TEXT, donor_name TEXT)")
        c.executemany("INSERT INTO budget_lines (grant_code, donor_name) VALUES (?,?)",
                      [(x, "D") for x in codes])


def _allocations(path, codes):
    with sqlite3.connect(path) as c:
        c.executemany("INSERT INTO grant_allocations (fy, grant_code, line_item, measure) "
                      "VALUES ('FY2026-27', ?, 'Teachers', 'Committed')", [(x,) for x in codes])


# --- the feed carries only what the CRM owns ------------------------------------------
def test_the_outbound_feed_no_longer_ships_line_items(db):
    """Dropping the key is safe on the far side: af_budget_app's importer is
    insert-or-update with no delete, and recomputes committed_amount from the line items it
    already holds — so it keeps its own and the CRM stops overwriting them."""
    import budget_feed

    webdb, path = db
    webdb.insert("accounts", {"account_id": "ACC-X", "account_name": "Example Foundation",
                              "created_by": "t", "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-1", "grant_code": "EXF-PUN", "account":
                            "Example Foundation", "grant_name": "G", "status": "Approved",
                            "entity": "AF India", "fy27_amount": "1000000",
                            "created_by": "t", "created_at": webdb.now_iso()})
    _budget_lines(path, ["EXF-PUN"])
    g = budget_feed.grants_feed()["grants"][0]
    assert "line_items" not in g
    assert g["amounts"]["fy27"] == 1000000.0


def test_nothing_reads_the_locked_tab_any_more():
    """The nightly read is deleted, not disabled — there is deliberately no flag to
    switch it back on, because the tab it read has been locked since March."""
    import build_model

    assert not hasattr(build_model, "_load_budget_lines")
    assert not hasattr(build_model, "clean_budget_lines")
    assert not hasattr(build_model, "BUDGETS_CSV")


def test_the_frozen_rows_are_stamped_with_where_they_came_from(db):
    webdb, path = db
    _budget_lines(path, ["EXF-PUN", "ACM-SCH"])
    webdb._migrate_freeze_budget_lines()
    with sqlite3.connect(path) as c:
        got = c.execute("SELECT DISTINCT source FROM budget_lines").fetchall()
    assert got == [(webdb.BUDGET_LINES_FROZEN_SOURCE,)]


def test_the_freeze_stamp_is_idempotent(db):
    webdb, path = db
    _budget_lines(path, ["EXF-PUN"])
    webdb._migrate_freeze_budget_lines()
    webdb._migrate_freeze_budget_lines()
    with sqlite3.connect(path) as c:
        assert c.execute("SELECT COUNT(*) FROM budget_lines").fetchone()[0] == 1


# --- the gate reads the budget app --------------------------------------------------
def test_the_gate_reads_the_budget_apps_line_items(db):
    """Prod, 16 Sep: of 56 committed AF-India grants the frozen sheet knows 37 and the
    budget app knows 44. A grant budgeted after March can only ever satisfy the new source."""
    webdb, path = db
    _budget_lines(path, ["OLD-SHEET"])
    _allocations(path, ["NEW-COE"])
    codes = gg.budget_codes()
    assert codes == {"NEW-COE"}, "allocations win outright — the sheet is not merged in"


def test_it_falls_back_to_the_frozen_sheet_when_nothing_is_ingested(db):
    """A fresh clone or a local run has no allocations; gating on something real beats
    skipping the rule."""
    webdb, path = db
    _budget_lines(path, ["OLD-SHEET"])
    assert gg.budget_codes() == {"OLD-SHEET"}


def test_an_empty_source_still_gates(db):
    """Readable but empty means NOTHING is budgeted — the gate must fire. This is the
    distinction that keeps an ingest which produced no rows from silently disabling it."""
    webdb, path = db
    _budget_lines(path, [])
    codes = gg.budget_codes()
    assert codes == set() and codes is not None
    assert gg.budget_gap({"grant_code": "X-COE", "entity": "AF India"}, codes, "committed")


def test_a_read_FAULT_disables_the_rule(db, monkeypatch):
    """"Can't tell" is the only case that opens the gate: a source that cannot be READ is an
    environment fault, and failing closed would block every approval for the whole team.
    Note this is a read FAULT, not an absent table — `webdb.rows` returns [] for a table that
    is simply not there (see the test below), so absence reads as "nothing budgeted"."""
    import webdb as _w

    def _boom(table, *a, **k):
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(_w, "rows", _boom)
    assert gg.budget_codes() is None
    assert gg.budget_gap({"grant_code": "X-COE", "entity": "AF India"}, None, "committed") == ""


def test_both_tables_absent_gates_rather_than_skipping(db):
    """A fresh environment with neither table has budgeted nothing, so every committed move
    is blocked until something is ingested — the pre-existing behaviour, kept deliberately.
    `webdb.rows` returns [] for a missing table, so this is the empty case, not the fault one."""
    webdb, path = db
    with sqlite3.connect(path) as c:
        c.execute("DROP TABLE grant_allocations")
    codes = gg.budget_codes()
    assert codes == set()
    assert gg.budget_gap({"grant_code": "X-COE", "entity": "AF India"}, codes, "committed")


def test_the_message_points_at_the_budget_app_not_the_dead_sheet(db):
    gap = gg.budget_gap({"grant_code": "X-COE", "entity": "AF India"}, set(), "committed")
    assert "Budget app" in gap and "Consolidated Budgets" not in gap


# --- the CRM calls out an over-commitment (contract rule 4) ----------------------------
def test_committed_above_the_crms_funds_is_flagged(db):
    """TST-COE and TST-PMU, live on 16 Sep: the Budget app's Committed ran ₹7.5 L and
    ₹5.85 L above what the CRM has funds for, both because a line was entered twice
    ("Curriculum, Comtent…" beside "…Content…"; "Product" beside "Product (Per Student)").
    The CRM owns what the donor promised, so it says so rather than quietly picking a side."""
    import budget_api

    webdb, path = db
    _allocations(path, ["TST-COE"])                 # one Committed line of 0
    with sqlite3.connect(path) as c:
        c.execute("UPDATE grant_allocations SET annual_inr=52750000 WHERE grant_code='TST-COE'")
    al = budget_api.grant_allocations("FY2026-27", "TST-COE", crm_funds=52000000.0)
    assert al["committed_excess"] == 750000.0
    assert al["crm_funds"] == 52000000.0


def test_no_flag_when_the_two_agree_or_the_budget_app_is_under(db):
    import budget_api

    webdb, path = db
    _allocations(path, ["DEM-PUN"])
    with sqlite3.connect(path) as c:
        c.execute("UPDATE grant_allocations SET annual_inr=1000000 WHERE grant_code='DEM-PUN'")
    assert budget_api.grant_allocations("FY2026-27", "DEM-PUN", crm_funds=1000000.0)["committed_excess"] == 0.0
    # under-committed is a different question (the card's existing "not allocated" gap)
    assert budget_api.grant_allocations("FY2026-27", "DEM-PUN", crm_funds=5000000.0)["committed_excess"] == 0.0


def test_the_flag_stays_off_when_the_crm_figure_is_not_passed(db):
    """Callers that don't know the grant (the bare export view) get no half-made comparison."""
    import budget_api

    webdb, path = db
    _allocations(path, ["DEM-PUN"])
    assert budget_api.grant_allocations("FY2026-27", "DEM-PUN")["committed_excess"] == 0.0


def test_funds_available_is_budgeted_plus_carry_and_has_one_owner(db):
    """Six grants hold their whole FY27 balance as carry; a consumer that forgot to add it
    read them as ₹0. server._funds_available is the single definition."""
    import server

    assert server._funds_available({"fy27_amount": "4500000", "fy27_carry": "159770"}, 27) == 4659770.0
    assert server._funds_available({"fy27_carry": "13349871"}, 27) == 13349871.0
    assert server._funds_available({}, 27) == 0.0
