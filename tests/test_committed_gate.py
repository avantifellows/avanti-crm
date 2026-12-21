"""Every "is it committed?" check asks grant_funnel.bucket() (grant page redesign, cleanup PR, Dec 2026).

Plan section 6 removes the hand-kept ("Approved", "Signed") pairs. Until this PR a committed status
an admin added in Settings → Lists counted on Giving and got flags, but the compliance tracker,
Start renewal, the budget feed, the KB gate and the new-deals digest still ignored it. Each test
below adds such a status ("Funded") and checks the converted site now counts it. Fake data only.
"""
from __future__ import annotations

import datetime as dt
import os
import tempfile

import pytest


@pytest.fixture
def lists_db(monkeypatch):
    """A fresh database with the seeded lists, and "Funded" added to the committed bucket."""
    import list_admin
    import server
    import webdb
    path = os.path.join(tempfile.mkdtemp(prefix="crm_cmtgate_"), "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    webdb.ensure_schema()
    list_admin._invalidate()
    list_admin.seed(server.ENUMS)
    list_admin.save_option("owner@example.org", "grant_status", "Funded",
                           funnel_bucket="committed", probability=100)
    yield webdb
    list_admin._invalidate()


def test_the_compliance_tracker_tracks_a_committed_status_an_admin_added(lists_db):
    import compliance
    assert compliance.tracked("Funded") and compliance.tracked("signed")
    assert compliance.tracked("Grant Complete / Ended") and compliance.tracked("closed")
    assert not compliance.tracked("Sent") and not compliance.tracked("")


def test_a_grant_in_an_admin_added_committed_status_can_be_renewed(lists_db):
    import grant_renewals
    assert grant_renewals.won("Funded") and grant_renewals.won("Approved")
    assert grant_renewals.won(grant_renewals.ENDED)
    assert not grant_renewals.won("Renewal due") and not grant_renewals.won("Rejected")


def test_the_budget_feed_carries_an_admin_added_committed_status(lists_db):
    import budget_feed
    assert budget_feed.is_feed_status("Funded") and budget_feed.is_feed_status("Signed")
    assert not budget_feed.is_feed_status("Final stages of approval")


def test_is_committed_counts_an_admin_added_status(lists_db):
    """grant_funnel.is_committed is what the KB gate, the cost-centre match and the rollups ask."""
    import grant_funnel
    assert grant_funnel.is_committed("Funded") and grant_funnel.is_committed("Approved")
    assert not grant_funnel.is_committed("Sent") and not grant_funnel.is_committed("")


def test_new_deals_count_a_move_into_an_admin_added_committed_status(lists_db, monkeypatch):
    import priorities
    import server
    today = dt.date.today().isoformat()
    log = [{"table_name": "grants", "field": "status", "new": "Funded", "ts": today, "row_id": "GR-EX1"},
           {"table_name": "grants", "field": "status", "new": "Sent", "ts": today, "row_id": "GR-EX2"}]
    real_rows = lists_db.rows
    monkeypatch.setattr(lists_db, "rows", lambda t, *a, **k: log if t == "changelog" else real_rows(t, *a, **k))
    monkeypatch.setattr(server, "_rows", lambda t: [{"grant_id": "GR-EX1", "account": "Example Foundation"}]
                        if t == "grants" else [])
    assert priorities.recent_closed(7) == [{"grant": "Example Foundation", "status": "Funded"}]
