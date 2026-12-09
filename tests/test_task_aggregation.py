"""Pins getTodos / getMyTasks lane aggregation before any refactor.

Both functions union the same task lanes (account_tasks, manual tasks, reporting,
target-gift renewals, grant submission deadlines) but emit different shapes and
apply different owner filters. This seeds each SQLite-readable lane and asserts
the exact items + shape + sort + owner filtering, so a future consolidation of
the lane-walking can't silently drop a lane or change a key.

Self-contained (own temp DB, like test_page_rpcs) — no shared conftest, so it
can't perturb the rest of the suite's DB-path binding. The two parquet-derived
lanes (followup / tagging, from open_questions) aren't seedable here and stay
empty; they're guarded by try/except in the code and out of scope for this pin.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_tasks_test_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import pytest  # noqa: E402

import webdb  # noqa: E402
import server  # noqa: E402

USER = "asha@example.org"
TODAY = date.today().isoformat()


def _seed():
    """Fresh DB seeded with one item in every SQLite-readable task lane, owners
    split between AS (the viewer) and VG (someone else) to exercise getMyTasks."""
    for sfx in ("", "-wal", "-shm"):
        p = webdb.DB_PATH + sfx
        if os.path.exists(p):
            os.remove(p)
    webdb.ensure_schema()
    # account_tasks is a parquet/reconcile table in prod — no SQLite DDL ships,
    # so stand it up here (getTodos reads it via webdb.rows).
    with sqlite3.connect(webdb.DB_PATH) as c:
        c.execute("CREATE TABLE IF NOT EXISTS account_tasks (task_id TEXT, account_id TEXT, "
                  "account_name TEXT, owner TEXT, text TEXT, deadline TEXT, evidence TEXT, "
                  "source TEXT, status TEXT)")

    webdb.insert("team", {"initials": "AS", "name": "Alex Sample", "email": USER,
                          "other_emails": "", "discord_id": ""})
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation",
                              "type": "Foundation", "fr_poc": "AS",
                              "created_by": "test", "created_at": webdb.now_iso()})
    # grant deadline lane: Foundation grant with a near-future app_deadline
    webdb.insert("grants", {"grant_id": "GR-EXAMPLE", "account": "Example Foundation",
                            "grant_name": "FY27 ask", "status": "Sent", "grant_type": "Foundation",
                            "app_deadline": TODAY, "currency": "USD", "entity": "AF USA",
                            "fr_poc": "AS", "created_by": "test", "created_at": webdb.now_iso()})
    # account_tasks lane (aid blank so getTodos owner == the task's own owner)
    for tid, owner, status in [("AT-1", "AS", "open"), ("AT-2", "VG", "open"), ("AT-3", "AS", "done")]:
        webdb.insert("account_tasks", {"task_id": tid, "account_id": "", "account_name": "Example Foundation",
                                       "owner": owner, "text": f"reconcile {tid}", "deadline": TODAY,
                                       "evidence": "", "source": "reconcile", "status": status})
    # manual tasks lane
    webdb.insert("tasks", {"task_id": "TASK-1", "title": "Call donor", "account": "Example Foundation",
                           "assignee": "AS", "deadline": TODAY, "status": "Open",
                           "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("tasks", {"task_id": "TASK-2", "title": "Other's task", "account": "Example Foundation",
                           "assignee": "VG", "deadline": TODAY, "status": "Open",
                           "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("tasks", {"task_id": "TASK-3", "title": "Already done", "account": "Example Foundation",
                           "assignee": "AS", "deadline": TODAY, "status": "Done",
                           "created_by": "test", "created_at": webdb.now_iso()})
    # reporting lane (deadline within the lead window → fires)
    webdb.insert("reporting_timelines", {"reporting_id": "RT-1", "grant_id": "GR-EXAMPLE",
                                         "account_id": "ACC-EXAMPLE", "report_type": "Annual",
                                         "report_format": "PDF", "deadline": TODAY, "status": "open"})
    # target-gift renewal lane (expected within the lead window → fires)
    webdb.insert("target_gifts", {"target_id": "ACC-EXAMPLE:AF USA", "account_id": "ACC-EXAMPLE",
                                  "entity": "AF USA", "amount": "250000", "currency": "USD",
                                  "expected_date": TODAY, "basis_amount": "200000",
                                  "basis_date": "2025-01-01", "status": "open", "owner": "AS"})


@pytest.fixture(autouse=True)
def db():
    _seed()
    yield


def _by_store(items, store):
    return [t for t in items if t.get("store") == store]


# ---- getTodos: every lane present, correct shape, done-filtered, sorted -------
def test_get_todos_returns_all_lanes():
    items = server.getTodos(USER)["items"]
    stores = {t.get("store") for t in items}
    assert {"account_tasks", "tasks", "reporting", "target_gift", "grant_deadline"} <= stores


def test_get_todos_account_task_shape_and_done_filter():
    items = server.getTodos(USER)["items"]
    ats = _by_store(items, "account_tasks")
    ids = {t["task_id"] for t in ats}
    assert ids == {"AT-1", "AT-2"}                       # AT-3 (done) dropped
    one = next(t for t in ats if t["task_id"] == "AT-1")
    assert set(one) >= {"store", "task_id", "account_id", "account_name",
                        "owner", "text", "deadline", "evidence", "source", "status"}
    assert one["owner"] == "AS" and one["text"] == "reconcile AT-1"


def test_get_todos_manual_task_lane():
    items = server.getTodos(USER)["items"]
    tids = {t["task_id"] for t in _by_store(items, "tasks")}
    assert "TASK-1" in tids and "TASK-2" in tids       # both open tasks
    assert "TASK-3" not in tids                          # done excluded


def test_get_todos_sorted_by_deadline_dated_first():
    items = server.getTodos(USER)["items"]
    keys = [(not (t.get("deadline") or ""), str(t.get("deadline") or "")) for t in items]
    assert keys == sorted(keys)


def test_get_todos_account_scoped():
    items = server.getTodos(USER, "ACC-EXAMPLE")["items"]
    # account-scoped view still surfaces this account's target-gift + grant-deadline
    assert {"target_gift", "grant_deadline"} <= {t.get("store") for t in items}
    # but global-only tagging lane is suppressed on an account page
    assert "tagging" not in {t.get("store") for t in items}


# ---- getMyTasks: only the viewer's items, across lanes -----------------------
def test_get_my_tasks_owner_filtered():
    rows = server.getMyTasks(USER)
    # account_tasks owned by AS only (AT-1), not VG's AT-2
    at_ids = {r["task_id"] for r in rows if r.get("store") == "account_tasks"}
    assert at_ids == {"AT-1"}
    # manual tasks assigned to AS only (TASK-1), not VG's TASK-2 / done TASK-3
    my_titles = {r.get("title") for r in rows if r.get("store") == "tasks"}
    assert "Call donor" in my_titles and "Other's task" not in my_titles


def test_get_my_tasks_empty_for_unknown_user():
    assert server.getMyTasks("nobody@nowhere.example.com") == []


# ---- My focus (task_focus.py): lanes + the reporting horizon --------------------
def _add_reports():
    from datetime import timedelta
    d = lambda n: (date.today() + timedelta(days=n)).isoformat()
    for rid, dl, st in [("RT-MID", d(20), "open"), ("RT-FAR", d(60), "open"),
                        ("RT-NODATE", "", "open"), ("RT-OLD", d(-3), "open"), ("RT-DONE", d(5), "done")]:
        webdb.insert("reporting_timelines", {"reporting_id": rid, "grant_id": "GR-EXAMPLE",
                                             "account_id": "ACC-EXAMPLE", "report_type": "Quarterly",
                                             "report_format": "", "deadline": dl, "status": st})


def test_every_row_carries_a_lane_split_by_store():
    items = server.getTodos(USER)["items"]
    assert all(t.get("lane") in ("focus", "suggestion") for t in items)
    lanes = {t["store"]: t["lane"] for t in items}
    assert lanes["account_tasks"] == "suggestion"               # AI reconcile → Suggestions tab
    for s in ("reporting", "tasks", "target_gift", "grant_deadline"):
        assert lanes[s] == "focus", s


def test_global_list_keeps_far_reporting_as_later():
    """Reports past the window used to be dropped from Tasks entirely; now they come back
    marked near_term=False ("Later dates too"). "Soon" is still the 14-day window."""
    _add_reports()
    rep = {t["task_id"]: t for t in server.getTodos(USER)["items"] if t["store"] == "reporting"}
    assert rep["RT-1"]["near_term"] is True                    # due today
    assert rep["RT-OLD"]["near_term"] is True                  # overdue
    assert rep["RT-MID"]["near_term"] is False                 # 20 days out: past 14 → Later
    assert rep["RT-FAR"]["near_term"] is False                 # 60 days out: shown under Later
    assert rep["RT-NODATE"]["near_term"] is False              # undated: shown under Later
    assert "RT-DONE" not in rep


def test_account_card_reporting_window_unchanged():
    """An account's own Tasks card keeps the old 14-day rule (nothing further out appears)."""
    _add_reports()
    rep = {t["task_id"] for t in server.getTodos(USER, "ACC-EXAMPLE")["items"] if t["store"] == "reporting"}
    assert rep == {"RT-1", "RT-OLD"}


def test_my_tasks_reporting_window_unchanged():
    _add_reports()
    ids = {r["task_id"] for r in server.getMyTasks(USER) if r.get("store") == "reporting"}
    assert "RT-MID" not in ids and "RT-FAR" not in ids


def test_unknown_store_is_a_suggestion():
    import task_focus
    assert task_focus.lane("some_new_ai_lane") == "suggestion"


def test_reports_on_dead_grants_never_reach_tasks():
    """Every open report now reaches the Tasks page (far-out ones under Later dates too), so a
    series left behind on a rejected, deprioritised, archived or deleted grant must be skipped —
    nothing is owed there. Account-level reports (no grant) still show."""
    from datetime import timedelta
    soon = (date.today() + timedelta(days=3)).isoformat()
    base = {"account": "Example Foundation", "entity": "AF India", "archived": ""}
    webdb.insert("grants", {**base, "grant_id": "GR-REJ", "grant_name": "Rejected one", "status": "Rejected"})
    webdb.insert("grants", {**base, "grant_id": "GR-DEP", "grant_name": "Passed on", "status": "Deprioritized"})
    webdb.insert("grants", {**base, "grant_id": "GR-BIN", "grant_name": "Binned", "status": "Approved", "archived": "1"})
    for rid, gid in [("RT-REJ", "GR-REJ"), ("RT-DEP", "GR-DEP"), ("RT-BIN", "GR-BIN"),
                     ("RT-GONE", "GR-DELETED"), ("RT-ACC", "")]:
        webdb.insert("reporting_timelines", {"reporting_id": rid, "grant_id": gid, "account_id": "ACC-EXAMPLE",
                                             "report_type": "Quarterly", "report_format": "",
                                             "deadline": soon, "status": "open"})
    ids = {t["task_id"] for t in server.getTodos(USER)["items"] if t["store"] == "reporting"}
    assert not ids & {"RT-REJ", "RT-DEP", "RT-BIN", "RT-GONE"}
    assert "RT-ACC" in ids


def test_needs_badge_counts_only_reports_due_soon():
    """getTodos now also returns reports past the 14-day window (and undated ones) as
    near_term=False, for "Later dates too". The ⚠ needs badge counts the same list, so it must
    keep ignoring them: three new reports (3 days, 60 days, no date) raise it by exactly one."""
    from datetime import timedelta
    d = lambda n: (date.today() + timedelta(days=n)).isoformat()
    before = server.getNeedsCounts(USER).get("ACC-EXAMPLE", 0)
    for rid, dl in [("RT-B-SOON", d(3)), ("RT-B-FAR", d(60)), ("RT-B-NODATE", "")]:
        webdb.insert("reporting_timelines", {"reporting_id": rid, "grant_id": "GR-EXAMPLE",
                                             "account_id": "ACC-EXAMPLE", "report_type": "Quarterly",
                                             "report_format": "", "deadline": dl, "status": "open"})
    assert server.getNeedsCounts(USER).get("ACC-EXAMPLE", 0) == before + 1
