"""Received / Committed / Outstanding — and the double-count they replaced.

`_giving_maps()` used to return a single `giving` that was `received + committed`. A
grant's current-FY amount is the money we EXPECT; a donation in that FY is that same
money ARRIVING. Adding them books it twice.

It hid for as long as it did because AF India logged no donations at all, so almost no
account carried both halves. `crm_full` does not catch it either -- its grant puts money
in fy27_amount on an AF USA account, and AF USA reads fy26_amount, so the grant side is
silently zero. These fixtures put real money on both sides, for both entities.
"""
import sqlite3

import pytest

USER = "asha@example.org"


@pytest.fixture
def both_sides(tmp_path, monkeypatch):
    """One AF USA and one AF India account, each with a current-period donation AND a
    current-period grant amount -- the shape that used to double-count."""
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

    # AF USA books on the calendar year -> current = fy26_amount, window 2026-01..12
    webdb.insert("accounts", {"account_id": "ACC-USAORG", "account_name": "USA Org",
                              "type": "Foundation", "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "G-USA", "account": "USA Org", "grant_name": "CY26",
                            "status": "Approved", "fy26_amount": "100000", "currency": "USD",
                            "entity": "AF USA", "created_by": "t", "created_at": now})
    webdb.insert("donations", {"donation_id": "D-USA", "date": "2026-05-01", "year": "2026",
                               "currency": "USD", "amount": 40000.0, "account_id": "ACC-USAORG",
                               "account_name": "USA Org", "donor_name": "USA Org",
                               "tag_type": "Institution", "entity": "AF USA", "ingested_at": now})

    # AF India books on the fiscal year -> current = fy27_amount, window 2026-04..2027-03
    webdb.insert("accounts", {"account_id": "ACC-INDORG", "account_name": "India Org",
                              "type": "Corporate", "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "G-IND", "account": "India Org", "grant_name": "FY27",
                            "status": "Approved", "fy27_amount": "5000000", "currency": "INR",
                            "entity": "AF India", "created_by": "t", "created_at": now})
    webdb.insert("donations", {"donation_id": "D-IND", "date": "2026-06-01", "year": "2026",
                               "currency": "INR", "amount": 2000000.0, "account_id": "ACC-INDORG",
                               "account_name": "India Org", "donor_name": "India Org",
                               "tag_type": "Institution", "entity": "AF India", "ingested_at": now})
    return server


def test_received_and_committed_are_not_added(both_sides):
    """The regression. USA Org: $40k arrived against a $100k promise."""
    m = both_sides._giving_maps()["ACC-USAORG"]
    assert m["received_usd"] == 40000.0
    assert m["committed_usd"] == 100000.0
    assert m["received_usd"] + m["committed_usd"] == 140000.0     # what it used to report
    assert m["giving_usd"] == 100000.0, "giving is summing again -- the double-count is back"


def test_outstanding_is_the_gap(both_sides):
    m = both_sides._giving_maps()["ACC-USAORG"]
    assert m["outstanding_usd"] == 60000.0                        # 100k promised - 40k in


def test_india_uses_the_fiscal_window(both_sides):
    """AF India reads fy27_amount and an Apr-Mar window; USD conversion is /83."""
    m = both_sides._giving_maps()["ACC-INDORG"]
    assert m["received_usd"] == pytest.approx(2000000 / 83.0)
    assert m["committed_usd"] == pytest.approx(5000000 / 83.0)
    assert m["giving_usd"] == pytest.approx(5000000 / 83.0)       # max, never the sum


def test_outstanding_never_negative(both_sides):
    """Over-delivery is not negative outstanding -- it is nothing left to come."""
    import webdb
    webdb.insert("donations", {"donation_id": "D-USA-2", "date": "2026-07-01", "year": "2026",
                               "currency": "USD", "amount": 90000.0, "account_id": "ACC-USAORG",
                               "account_name": "USA Org", "donor_name": "USA Org",
                               "tag_type": "Institution", "entity": "AF USA",
                               "ingested_at": webdb.now_iso()})
    m = both_sides._giving_maps()["ACC-USAORG"]
    assert m["received_usd"] == 130000.0
    assert m["outstanding_usd"] == 0.0
    assert m["giving_usd"] == 130000.0            # received now exceeds the promise


def test_lifetime_is_donations_only(both_sides):
    """A grant must never reach lifetime giving, or history becomes a forecast."""
    m = both_sides._giving_maps()["ACC-USAORG"]
    assert m["total_giving_usd"] == 40000.0       # the gift, not the $100k grant


def test_non_donation_tags_still_excluded(both_sides):
    """The deny-list keeps working through the split -- a Bank-Deposit is not giving."""
    import webdb
    webdb.insert("donations", {"donation_id": "D-LUMP", "date": "2026-08-01", "year": "2026",
                               "currency": "USD", "amount": 777.0, "account_id": "ACC-USAORG",
                               "account_name": "USA Org", "donor_name": "USA Org",
                               "tag_type": "Bank-Deposit", "entity": "AF USA",
                               "ingested_at": webdb.now_iso()})
    m = both_sides._giving_maps()["ACC-USAORG"]
    assert m["received_usd"] == 40000.0
    assert m["total_giving_usd"] == 40000.0


def test_rpcs_expose_the_split(both_sides):
    """listDonors must carry the new fields, or the UI silently renders blanks."""
    d = {x["id"]: x for x in both_sides.listDonors(USER)}["ACC-USAORG"]
    assert d["received_usd"] == 40000.0
    assert d["committed_usd"] == 100000.0
    assert d["outstanding_usd"] == 60000.0
