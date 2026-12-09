"""Read-only reporting roll-up for an account: `_reporting_aggregate` tags each
reporting-timeline row with its grant name. Grant reporting is DB-managed (created
in the web app); the old cash-flow-sheet sync was removed 2026-07."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_rep_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
webdb.ensure_schema()
import server  # noqa: E402


def test_aggregate_tags_grant_name():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Acme"})
    webdb.insert("grants", {"grant_id": "G-REP", "account": "Acme", "grant_name": "Grant X"})
    webdb.insert("reporting_timelines", {"reporting_id": "REP-1", "grant_id": "G-REP",
                 "account_id": "ACC-A", "report_type": "Annual", "report_format": "",
                 "deadline": "2027-03-31", "status": "open", "created_by": "owner@x",
                 "created_at": "t"})
    agg = server._reporting_aggregate("ACC-A")
    assert agg and any(r.get("grant_name") == "Grant X" for r in agg), "rows tagged with their grant"


def _seed_series_grant(gid):
    if not webdb.one("accounts", "account_id", "ACC-S"):
        webdb.insert("accounts", {"account_id": "ACC-S", "account_name": "SeriesCo"})
    webdb.insert("grants", {"grant_id": gid, "account": "SeriesCo", "grant_name": gid})


def test_add_reporting_series_by_count():
    """Monthly × 12 = 12 dated rows sharing one series_id, all under the grant/account."""
    _seed_series_grant("G-CNT")
    res = server.addReportingSeries("u@x", "grant", "G-CNT", "Monthly update", "",
                                    "monthly", "2026-01-15", 12, "")
    assert res["ok"] and res["count"] == 12
    rows = webdb.rows("reporting_timelines", "series_id=?", (res["series_id"],))
    assert len(rows) == 12
    dls = sorted(r["deadline"] for r in rows)
    assert dls[0] == "2026-01-15" and dls[-1] == "2026-12-15"
    assert all(r["grant_id"] == "G-CNT" and r["account_id"] == "ACC-S" for r in rows)
    assert all(r["report_type"] == "Monthly update" and r["status"] == "open" for r in rows)


def test_add_reporting_series_by_end_date_clamps_short_months():
    """End-date bound + Jan-31 start: quarterly steps clamp to each month's length."""
    _seed_series_grant("G-END")
    res = server.addReportingSeries("u@x", "grant", "G-END", "Quarterly", "",
                                    "quarterly", "2026-01-31", 0, "2026-12-31")
    dls = sorted(r["deadline"] for r in
                 webdb.rows("reporting_timelines", "series_id=?", (res["series_id"],)))
    assert dls == ["2026-01-31", "2026-04-30", "2026-07-31", "2026-10-31"]


def test_add_reporting_series_one_off_is_single_row():
    _seed_series_grant("G-ONE")
    res = server.addReportingSeries("u@x", "grant", "G-ONE", "Final", "", "one-off", "2026-09-30", 0, "")
    assert res["count"] == 1


def test_reporting_series_requires_a_bound():
    import pytest
    _seed_series_grant("G-NB")
    with pytest.raises(ValueError):
        server.addReportingSeries("u@x", "grant", "G-NB", "X", "", "monthly", "2026-01-01", 0, "")


def test_reporting_series_edit_and_delete_scopes():
    _seed_series_grant("G-ED")
    sid = server.addReportingSeries("u@x", "grant", "G-ED", "Draft", "", "annual", "2026-06-01", 3, "")["series_id"]
    # edit type across the whole series
    server.updateReportingSeries("u@x", sid, reportType="Final report")
    rows = webdb.rows("reporting_timelines", "series_id=?", (sid,))
    assert rows and all(r["report_type"] == "Final report" for r in rows)
    # scope='future' keeps a past/done occurrence, drops the not-yet-due ones
    earliest = min(rows, key=lambda r: r["deadline"])   # 2026-06-01, already past today
    server.setReportingStatus("u@x", earliest["reporting_id"], "done",
                              "https://docs.google.com/document/d/proof/edit")   # proof is required
    d = server.deleteReportingSeries("u@x", sid, scope="future")
    left = webdb.rows("reporting_timelines", "series_id=?", (sid,))
    assert d["deleted"] >= 1 and any(r["reporting_id"] == earliest["reporting_id"] for r in left)
    # scope='all' clears the rest
    server.deleteReportingSeries("u@x", sid, scope="all")
    assert not webdb.rows("reporting_timelines", "series_id=?", (sid,))
