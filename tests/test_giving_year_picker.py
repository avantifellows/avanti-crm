"""The Giving year picker must move the DONATION windows, not just the grant column.

The server side was already right: `_today` is stepped back by `back` before
`_fy_windows` reads it, so `cur_fy` always followed the picker. The bug was in the UI --
the "Organisations that gave — no grant record" panel filtered and summed the LIFETIME
`total`, which cannot change, so it showed an identical list for every year.

These tests pin the server contract the panel now depends on. They also caught a bad fix:
adding a `shift` argument to `_fy_windows` double-counted the year and made back=1 empty.
"""
import sqlite3

import pytest

USER = "asha@example.org"


@pytest.fixture
def two_years(tmp_path, monkeypatch):
    """One org donor with no grant, giving in two different AF India fiscal years."""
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
    webdb.insert("accounts", {"account_id": "ACC-ORG", "account_name": "Org With No Grant",
                              "type": "Corporate", "created_by": "t", "created_at": now})
    for did, date, amt in (("D-CUR", "2026-06-01", 300000.0),     # FY27 (Apr26-Mar27)
                           ("D-PRV", "2025-06-01", 100000.0)):    # FY26 (Apr25-Mar26)
        webdb.insert("donations", {"donation_id": did, "date": date, "year": date[:4],
                                   "currency": "INR", "amount": amt, "account_id": "ACC-ORG",
                                   "account_name": "Org With No Grant",
                                   "donor_name": "Org With No Grant", "tag_type": "Institution",
                                   "entity": "AF India", "ingested_at": now})
    return server


def _org(server, back):
    insts = server.getPipeline(USER, back)["AF India"]["institutions"]
    return next(i for i in insts if i["account_id"] == "ACC-ORG")


def test_period_follows_the_year_picker(two_years):
    """The whole point: a different year must give a different number."""
    assert _org(two_years, 0)["cur_fy"] == 300000.0     # FY27
    assert _org(two_years, 1)["cur_fy"] == 100000.0     # FY26


def test_period_count_follows_too(two_years):
    assert _org(two_years, 0)["cur_fy_count"] == 1
    assert _org(two_years, 1)["cur_fy_count"] == 1


def test_lifetime_total_does_not_move(two_years):
    """`total` is lifetime by design — it is the column the panel used to sum, which is
    exactly why the panel never changed. It must stay lifetime, not become the period."""
    assert _org(two_years, 0)["total"] == 400000.0
    assert _org(two_years, 1)["total"] == 400000.0


def test_period_is_zero_in_a_year_with_no_gifts(two_years):
    """back=3 is FY24 — nothing given. The panel filters these rows out."""
    assert _org(two_years, 3)["cur_fy"] == 0


def test_year_labels_move_with_the_picker(two_years):
    a = two_years.getPipeline(USER, 0)["AF India"]["fy_cur_label"]
    b = two_years.getPipeline(USER, 1)["AF India"]["fy_cur_label"]
    assert a != b, "the column headers must name the year actually being shown"
