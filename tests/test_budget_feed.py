"""budget_feed — the read-only AF-India grant feed for the budget tool.

Covers the three things the contract leans on: server-side filtering
(entity/status/archived), the join keys and the CRM-owned fields, and the
bearer-token gate's fail-closed semantics (mirrors _admin_ok).

The feed used to carry each grant's LINE ITEMS, read from the FR-authored
"Consolidated Budgets" sheet, and the budget app wrote them in as Committed. That
tab was locked on 31 Mar 2026, so a frozen snapshot was being shipped as a live
commitment. Line items belong to the budget app (CRM/budget contract rule 2) and
left this feed on 2026-09-16 — `test_the_feed_carries_no_line_items` is the guard
that they do not come back.
"""
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_BUDGET_LINES_DDL = (
    "CREATE TABLE budget_lines (donor_name TEXT, grant_name TEXT, grant_code TEXT, "
    "line_item_for_mis_reporting TEXT, personnel_non_personnel TEXT, budget_total REAL, "
    "budget_q1 REAL, budget_q2 REAL, budget_q3 REAL, budget_q4 REAL, "
    "budget_april REAL, budget_may REAL, budget_june REAL, budget_july REAL, "
    "budget_august REAL, budget_september REAL, budget_october REAL, budget_november REAL, "
    "budget_december REAL, budget_january REAL, budget_february REAL, budget_march REAL)"
)


@pytest.fixture
def feed_db(tmp_path, monkeypatch):
    import datastore
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()

    # An archived duplicate row sharing the live account's name, inserted FIRST —
    # it must never win the name→id join.
    webdb.insert("accounts", {"account_id": "ACC-OLDDUP", "account_name": "Example Foundation",
                              "type": "Foundation", "fc_nfc": "FC", "archived": "1"})
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLEFDN", "account_name": "Example Foundation",
                              "type": "Foundation", "fc_nfc": "NFC", "archived": ""})
    webdb.insert("accounts", {"account_id": "ACC-USONLY", "account_name": "US Donor",
                              "type": "Foundation", "fc_nfc": "FC", "archived": ""})

    # In the feed: AF India + Approved/Signed + not archived.
    webdb.insert("grants", {"grant_id": "GR-a1b2c3d4", "account": "Example Foundation",
                            "grant_name": "FY27 STEM", "status": "Approved",
                            "entity": "AF India", "currency": "INR",
                            "fy27_amount": "12,50,000", "archived": "0",  # stray "0" = NOT archived
                            "cost_centre": "JNV Pune CoE, Alumni Career Accelerator (incl. mentoring, placements)",
                            "fr_poc": "AS", "grant_code": "EXF-PUN",
                            "grant_type": "CSR", "start_date": "2026-04-01",
                            "end_date": "2027-03-31", "fy27_carry": "1,50,000",
                            "proposal_link": "https://p", "budget_link": "https://b"})
    # Out: wrong entity / non-committed status / archived.
    webdb.insert("grants", {"grant_id": "GR-usa", "account": "US Donor", "grant_name": "USA",
                            "status": "Approved", "entity": "AF USA", "currency": "USD",
                            "fy26_amount": "100", "archived": ""})
    webdb.insert("grants", {"grant_id": "GR-sent", "account": "Example Foundation",
                            "grant_name": "Pending ask", "status": "Sent",
                            "entity": "AF India", "currency": "INR", "archived": ""})
    webdb.insert("grants", {"grant_id": "GR-arch", "account": "Example Foundation",
                            "grant_name": "Old", "status": "Signed",
                            "entity": "AF India", "currency": "INR", "archived": "1"})

    # A CC name containing a comma — split_cost_centres must not shred it.
    webdb.insert("cost_centre_budgets",
                 {"fy": "2026-27",
                  "cost_centre": "Alumni Career Accelerator (incl. mentoring, placements)",
                  "budget_owner": "PS"})

    with sqlite3.connect(db) as c:
        c.execute(_BUDGET_LINES_DDL)
        c.execute("INSERT INTO budget_lines (donor_name, grant_name, grant_code, "
                  "line_item_for_mis_reporting, budget_total, budget_april, budget_may) "
                  "VALUES ('Example Foundation', 'FY27 STEM', 'EXF-PUN', "
                  "'Programme Manager salary', 1200, 100, 200)")
        c.execute("INSERT INTO budget_lines (donor_name, grant_name, grant_code, "
                  "line_item_for_mis_reporting, budget_total) "
                  "VALUES ('Example Foundation', 'FY27 STEM', 'EXF-PUN', "
                  "'Unphased line', 500)")
    return db


def test_feed_filters_and_shape(feed_db):
    import budget_feed

    out = budget_feed.grants_feed()
    assert out["entity"] == "AF India"
    assert [g["crm_grant_id"] for g in out["grants"]] == ["GR-a1b2c3d4"]

    g = out["grants"][0]
    assert g["crm_account_id"] == "ACC-EXAMPLEFDN"
    assert g["grant_code"] == "EXF-PUN"
    assert g["fc_nfc"] == "NFC"
    assert g["amounts"]["fy27"] == 1250000.0          # commas stripped, rupees
    assert g["grant_type"] == "CSR"
    assert (g["start_date"], g["end_date"]) == ("2026-04-01", "2027-03-31")
    assert g["carry_forward"] == 150000.0              # fy27_carry, rupees
    # comma-containing CC name survives whole
    assert g["cost_centres"] == [
        "Alumni Career Accelerator (incl. mentoring, placements)", "JNV Pune CoE"]


def test_the_feed_carries_no_line_items(feed_db):
    """Rule 2: the budget app owns line items. The frozen sheet's rows are still in
    budget_lines (the fixture loads two) and must not leave the CRM — the budget app's
    importer is insert-or-update with no delete, so what it already holds simply stays."""
    import budget_feed

    g = budget_feed.grants_feed()["grants"][0]
    assert "line_items" not in g
    assert set(g) >= {"grant_code", "amounts", "carry_forward", "cost_centres",
                      "grant_type", "status"}, "the CRM-owned fields still ship"


def test_split_cost_centres_longest_first():
    import budget_feed

    names = ["X (a, b)", "X (a, b) Phase 2"]
    assert budget_feed.split_cost_centres("X (a, b) Phase 2", names) == ["X (a, b) Phase 2"]
    assert budget_feed.split_cost_centres("X (a, b), Y", names) == ["X (a, b)", "Y"]


def test_feed_survives_missing_budget_lines(feed_db):
    """The feed no longer reads budget_lines at all, so dropping the table is a non-event."""
    import budget_feed

    with sqlite3.connect(feed_db) as c:
        c.execute("DROP TABLE budget_lines")
    out = budget_feed.grants_feed()
    assert out["grants"] and out["grants"][0]["grant_code"] == "EXF-PUN"


def test_token_ok_fail_closed(monkeypatch):
    import budget_feed

    monkeypatch.delenv("AVANTI_BUDGET_API_TOKEN", raising=False)
    assert budget_feed.token_ok(None, is_prod=False)          # open in dev/staging
    assert not budget_feed.token_ok(None, is_prod=True)       # fail closed in prod
    monkeypatch.setenv("AVANTI_BUDGET_API_TOKEN", "s3cret")
    assert budget_feed.token_ok("Bearer s3cret", is_prod=True)
    assert not budget_feed.token_ok("Bearer wrong", is_prod=True)
    assert not budget_feed.token_ok(None, is_prod=False)      # token set → always required


def test_route_gates_on_token(feed_db, monkeypatch):
    from fastapi.testclient import TestClient

    import server

    client = TestClient(server.app)
    monkeypatch.setenv("AVANTI_BUDGET_API_TOKEN", "s3cret")
    assert client.get("/api/budget/grants").status_code == 403
    r = client.get("/api/budget/grants", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200
    body = r.json()
    assert [g["crm_grant_id"] for g in body["grants"]] == ["GR-a1b2c3d4"]


def test_feed_carries_line_item_adherence_and_blank_means_not_set(feed_db):
    """The donor's line-item rule goes to the Budget app so finance knows which grants can
    move spend between lines (Oct 2026). Blank is "not set yet" — sent as "", never as No."""
    import budget_feed
    import webdb
    g = budget_feed.grants_feed()["grants"][0]
    assert g["line_item_adherence"] == ""
    webdb.update_fields("grants", "grant_id", "GR-a1b2c3d4", {"line_item_adherence": "Yes"})
    assert budget_feed.grants_feed()["grants"][0]["line_item_adherence"] == "Yes"


def test_line_item_adherence_is_inline_editable_and_validated(feed_db):
    import server
    import webdb
    assert "line_item_adherence" in server._INLINE_EDIT["grant"][2]
    assert "line_item_adherence" in {f["name"] for f in server.SCHEMA["Grants"]["fields"]}
    assert server.setInlineField("u", "grant", "GR-a1b2c3d4", "line_item_adherence", "No")["ok"]
    assert webdb.one("grants", "grant_id", "GR-a1b2c3d4")["line_item_adherence"] == "No"
    with pytest.raises(ValueError):
        server.setInlineField("u", "grant", "GR-a1b2c3d4", "line_item_adherence", "Maybe")
    # clearing back to "not set" is allowed
    assert server.setInlineField("u", "grant", "GR-a1b2c3d4", "line_item_adherence", "")["ok"]
