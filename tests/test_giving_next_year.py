"""The Giving view can look ONE year ahead (back = giving_export.NEXT = -1).

Gifts committed for next year — a US family pledging toward a centre that opens in 2028 —
sat on the grant in next year's column and on no screen, because the picker only stepped
back. The forward year follows the entity's own calendar, the same as every other year:

  - AF India books fiscal years, current FY27 → next is FY28 = fy28_amount (+ fy28_carry).
  - AF USA books calendar years, current 2026 = fy26 → next is 2027 = fy27_amount.

So one column (`fy27_amount`) is the CURRENT year for India and NEXT year for USA. These
tests pin that the label and the column move together per entity.
"""
import pytest

import giving_export

USER = "asha@example.org"


@pytest.fixture
def ahead(tmp_path, monkeypatch):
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
    for aid, name, typ in (("ACC-FAM", "US Family", "Individual"),
                           ("ACC-ORG", "India Foundation", "Foundation"),
                           ("ACC-NOW", "This Year Only", "Corporate")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": typ,
                                  "created_by": "t", "created_at": now})
    grants = [
        # AF USA pledge for calendar 2027 → booked in fy27_amount (USA is one column behind).
        {"grant_id": "G-FAM", "account": "US Family",
         "grant_name": "Patiala CoE", "entity": "AF USA", "status": "Signed",
         "currency": "USD", "fy27_amount": "100000"},
        # AF India FY28 money, part budgeted and part carried: funds available = 700 + 300.
        {"grant_id": "G-ORG", "account": "India Foundation",
         "grant_name": "FY28 renewal", "entity": "AF India", "status": "Approved",
         "currency": "INR", "fy27_amount": "500", "fy28_amount": "700", "fy28_carry": "300"},
        # An open AF India ask for FY28 — Sent, so it counts in the weighted pipeline.
        {"grant_id": "G-ASK", "account": "India Foundation",
         "grant_name": "FY28 ask", "entity": "AF India", "status": "Sent",
         "currency": "INR", "fy28_amount": "2000"},
        # Current year only (FY27 for India) — must NOT appear in the next-year view.
        {"grant_id": "G-NOW", "account": "This Year Only",
         "grant_name": "FY27 only", "entity": "AF India", "status": "Signed",
         "currency": "INR", "fy27_amount": "900"},
    ]
    for g in grants:
        webdb.insert("grants", dict(g, created_by="t", created_at=now))
    return server


def test_view_back_allows_one_year_ahead_only():
    assert giving_export.view_back(-1) == -1
    assert giving_export.view_back("-1") == -1
    assert giving_export.view_back(-5) == giving_export.NEXT     # never further than next year
    assert giving_export.view_back(None) == 0
    assert giving_export.view_back("junk") == 0
    assert giving_export.view_back(3) == 3


def test_next_year_column_follows_the_entity_calendar():
    # The same column means different years: fy27 is India's CURRENT year, USA's NEXT one.
    assert giving_export.period("AF India", -1) == ("fy28_amount", "FY28")
    assert giving_export.period("AF USA", -1) == ("fy27_amount", "2027")
    assert giving_export.period("AF India", 0) == ("fy27_amount", "FY27")


def test_usa_next_year_shows_the_2027_pledge(ahead):
    usa = ahead.getPipeline(USER, -1)["AF USA"]
    assert [g["grant_id"] for g in usa["grants"]] == ["G-FAM"]
    assert usa["Signed"] == 100000.0
    assert usa["fy_cur_label"] == "2027"
    # An individual's grant rides on the individuals card as committed money.
    fam = next(i for i in usa["individuals"] if i["account_id"] == "ACC-FAM")
    assert fam["grant_cur"] == 100000.0
    # ...and it is not on the current (2026) view, which reads fy26.
    assert ahead.getPipeline(USER, 0)["AF USA"]["Signed"] == 0


def test_india_next_year_is_fy28_funds_available(ahead):
    ind = ahead.getPipeline(USER, -1)["AF India"]
    byid = {g["grant_id"]: g for g in ind["grants"]}
    assert set(byid) == {"G-ORG", "G-ASK"}          # the FY27-only grant has no FY28 money
    assert byid["G-ORG"]["amount"] == 1000.0         # budgeted 700 + carry 300
    assert byid["G-ORG"]["budgeted"] == 700.0 and byid["G-ORG"]["carry_forward"] == 300.0
    assert ind["Approved"] == 1000.0 and ind["Sent"] == 2000.0
    assert ind["fy_cur_label"] == "FY28"
    # Next year is still a forward look, so its open asks are weighted (historical years aren't).
    assert ind["weighted"] > 0
    assert ahead.getPipeline(USER, 1)["AF India"]["weighted"] == 0


def test_export_next_year(ahead):
    usa = ahead.exportGivingView(USER, "AF USA", -1)
    assert usa["period"] == "2027"
    assert [r["grant_id"] for r in usa["grants"]] == ["G-FAM"]
    assert usa["grants"][0]["_funds_fy27"] == 100000.0

    ind = ahead.exportGivingView(USER, "AF India", -1)
    assert ind["period"] == "FY28"
    assert {r["grant_id"] for r in ind["grants"]} == {"G-ORG", "G-ASK"}
    assert "fy28_amount" in ind["columns"] and "fy28_carry" in ind["columns"]
    assert ind["labels"]["_funds_fy28"] == "Funds available FY28 (INR)"
