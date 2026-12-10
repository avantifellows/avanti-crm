"""Which grants a Giving year view lists (giving_export.in_view), shared by getPipeline and
exportGivingView:

  - money in the viewed year (Budgeted + Carry) → listed;
  - money only in other years → not listed. A grant whose first money is in FY28 used to sit
    in the FY27 Pipeline at Rs 0 because the current year listed every live grant;
  - no money in any year (a chase / Qualified lead, an unpriced ask) → current view, and the
    next year's view too while it is still an open ask, so a chase does not vanish when the
    picker moves to FY28. Never on a past year.
"""
import pytest

import giving_export

USER = "asha@example.org"


@pytest.fixture
def crm(tmp_path, monkeypatch):
    import datastore
    import server
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation",
                              "type": "Foundation", "created_by": "t", "created_at": now})
    base = {"account": "Example Foundation", "entity": "AF India",
            "currency": "INR", "created_by": "t", "created_at": now}
    for g in (
        # FY28-only money at Final stages: next year's view only.
        {"grant_id": "G-NEXT", "grant_name": "FY28 renewal", "status": "Final stages of approval",
         "fy28_amount": "3000"},
        # FY27 money: current view only.
        {"grant_id": "G-NOW", "grant_name": "FY27 grant", "status": "Signed", "fy27_amount": "900"},
        # FY27 money held entirely as carry forward still counts as FY27 money.
        {"grant_id": "G-CARRY", "grant_name": "FY27 carry", "status": "Signed", "fy27_carry": "400"},
        # A chase: no money anywhere, still an open ask.
        {"grant_id": "G-CHASE", "grant_name": "Chase", "status": "Qualified lead"},
        # An unpriced Sent proposal: also undated and open.
        {"grant_id": "G-ASK", "grant_name": "Unpriced ask", "status": "Sent"},
        # Undated but not an open ask: current view only, as before.
        {"grant_id": "G-DEAD", "grant_name": "Passed", "status": "Rejected"},
    ):
        webdb.insert("grants", dict(base, **g))
    return server


def _ids(server, back):
    return {g["grant_id"] for g in server.getPipeline(USER, back)["AF India"]["grants"]}


def _export_ids(server, back):
    return {r["grant_id"] for r in server.exportGivingView(USER, "AF India", back)["grants"]}


def test_current_year_drops_grants_whose_money_is_in_a_later_year(crm):
    cur = _ids(crm, 0)
    assert "G-NEXT" not in cur
    assert {"G-NOW", "G-CARRY", "G-CHASE", "G-ASK", "G-DEAD"} <= cur
    ind = crm.getPipeline(USER, 0)["AF India"]
    assert ind["Final"] == 0


def test_next_year_carries_chases_forward(crm):
    nxt = _ids(crm, giving_export.NEXT)
    assert nxt == {"G-NEXT", "G-CHASE", "G-ASK"}


def test_past_year_lists_only_money_that_year(crm):
    assert _ids(crm, 1) == set()


def test_export_scope_matches_the_screen(crm):
    for back in (0, giving_export.NEXT, 1):
        assert _export_ids(crm, back) == _ids(crm, back)


def test_in_view_rule():
    nxt = {"status": "Sent", "fy28_amount": "10"}
    assert not giving_export.in_view(nxt, 27, 0)
    assert giving_export.in_view(nxt, 28, giving_export.NEXT)
    chase = {"status": "Qualified lead"}
    assert giving_export.in_view(chase, 27, 0)
    assert giving_export.in_view(chase, 28, giving_export.NEXT)
    assert not giving_export.in_view(chase, 26, 1)
    assert not giving_export.in_view({"status": "Signed"}, 28, giving_export.NEXT)
