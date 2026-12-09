"""Tasks: the overdue rule (task_overdue), Grid mode's inline kinds + paste (task_grid), the Monday
overdue email (overdue_digest), and the two browser modules (list_grid.js, task_grid.js).

The fixtures mirror the live case that started this (5 Dec 2026): event follow-up tasks overdue
since 2 Oct, and Acme Analytics's two reports due 23 Nov, still open.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from datetime import date
from pathlib import Path

import pytest
from tests.conftest import USER  # noqa: E402

import overdue_digest
import server
import task_grid
import task_overdue
import webdb

TODAY = date(2026, 12, 5)
ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    monkeypatch.setattr(task_overdue, "today_ist", lambda: TODAY)
    return p


def _seed():
    now = webdb.now_iso()
    for tid, name, ini, email, active in (("TM-a", "Asha Example", "AS", USER, "1"),
                                          ("TM-s", "Meera Test", "SP", "meera@example.org", "1"),
                                          ("TM-p", "Kiran Demo", "PC", "kiran@example.org", "")):
        webdb.insert("team", {"team_id": tid, "name": name, "initials": ini, "email": email, "active": active})
    webdb.insert("accounts", {"account_id": "ACC-ACMEAN", "account_name": "Acme Analytics", "fr_poc": "TM-s",
                              "archived": "", "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-F", "grant_code": "GR-F", "account": "Acme Analytics",
                            "grant_name": "Acme Analytics FY 26-27", "status": "Signed", "archived": "",
                            "created_by": "t", "created_at": now})
    for rid, rtype in (("REP-30d6f749", "Program Update Reports"), ("REP-9055d462", "Finance / Utilization Reports")):
        webdb.insert("reporting_timelines", {"reporting_id": rid, "grant_id": "GR-F", "account_id": "ACC-ACMEAN",
                                             "report_type": rtype, "deadline": "2026-11-23", "status": "open",
                                             "created_by": "t", "created_at": now})
    for tid, who, dl, st in (("TASK-fe04afb0", "TM-a", "2026-10-02", "Open"),
                             ("TASK-048164c4", "TM-a", "2026-10-02", "open"),
                             ("TASK-done", "TM-a", "2026-10-02", "Done"),
                             ("TASK-cxl", "TM-a", "2026-10-02", "Cancelled"),
                             ("TASK-later", "TM-a", "2026-12-20", "Open"),
                             ("TASK-left", "TM-p", "2026-11-01", "Open")):
        webdb.insert("tasks", {"task_id": tid, "title": f"Follow up {tid}", "assignee": who, "deadline": dl,
                               "status": st, "notes": "", "created_by": "t", "created_at": now})


# --- the rule ---------------------------------------------------------------------------------
def test_rule_stores_status_and_date():
    od = lambda **k: task_overdue.is_overdue({"store": "tasks", "status": "Open", "deadline": "2026-12-04", **k}, TODAY)  # noqa: E731
    assert od()
    assert not od(deadline="2026-12-05")                       # due today is not late
    assert not od(deadline="")                                 # undated is not late
    for closed in ("Done", "done", "Dismissed", "Cancelled", "cancelled"):
        assert not od(status=closed)
    assert od(store="reporting", status="open")
    for store in ("account_tasks", "target_gift", "meeting", "followup"):
        assert not od(store=store)                             # AI dates, lapsed asks, meetings: never overdue
    assert task_overdue.days_late("2026-11-23", TODAY) == 12
    assert task_overdue.days_late("garbage", TODAY) == 0


def test_by_owner_splits_shared_rows_and_sorts_worst_first():
    rows = [{"store": "reporting", "status": "open", "deadline": "2026-11-23", "owner": "TM-s, TM-o"},
            {"store": "tasks", "status": "Open", "deadline": "2026-10-02", "owner": "TM-s"},
            {"store": "tasks", "status": "Open", "deadline": "2026-10-02", "owner": ""}]
    g = task_overdue.by_owner(rows, TODAY)
    assert [r["deadline"] for r in g["TM-s"]] == ["2026-10-02", "2026-11-23"]
    assert len(g["TM-o"]) == 1 and len(g[""]) == 1


def test_an_owner_written_as_a_full_name_stays_one_owner():
    # Seen on staging, 6 Dec 2026: TASK-d2c3af8a's owner is "Ravi Sample". A split on spaces made
    # it "Ravi" + "Sample", neither matched the team, and the row went to "No live owner".
    rows = [{"store": "tasks", "status": "Open", "deadline": "2026-11-13", "owner": "Ravi Sample"},
            {"store": "reporting", "status": "open", "deadline": "2026-11-23",
             "owner": "Meera Test, Asha Example"}]
    assert set(task_overdue.by_owner(rows, TODAY)) == {"Ravi Sample", "Meera Test", "Asha Example"}
    team = [{"team_id": "TM-m", "name": "Ravi Sample", "initials": "RS", "active": "1",
             "email": "m@x.example.org"}]
    (entry,) = [e for e in overdue_digest.build(rows[:1], team, TODAY)]
    assert entry["member"]["team_id"] == "TM-m" and len(entry["rows"]) == 1 and not entry["unowned"]


def test_get_todos_stamps_overdue_on_the_live_examples(db):
    _seed()
    items = {t["task_id"]: t for t in server.getTodos("u")["items"]}
    assert items["REP-30d6f749"]["overdue"] and items["REP-30d6f749"]["days_late"] == 12
    assert items["REP-9055d462"]["overdue"]
    assert items["TASK-fe04afb0"]["overdue"] and items["TASK-fe04afb0"]["days_late"] == 64
    assert items["TASK-048164c4"]["overdue"]              # lowercase "open" counts as open
    assert not items["TASK-later"]["overdue"] and items["TASK-later"]["days_late"] == 0
    assert "TASK-done" not in items


# --- Grid: inline kinds + paste -----------------------------------------------------------------
def test_inline_task_and_reporting_fields(db):
    _seed()
    server.setInlineField("u", "task", "TASK-fe04afb0", "deadline", "2026-12-12")
    server.setInlineField("u", "task", "TASK-fe04afb0", "status", "Doing")
    server.setInlineField("u", "reporting", "REP-30d6f749", "notes", "Draft with programme team")
    assert webdb.one("tasks", "task_id", "TASK-fe04afb0")["deadline"] == "2026-12-12"
    assert webdb.one("reporting_timelines", "reporting_id", "REP-30d6f749")["notes"] == "Draft with programme team"
    with pytest.raises(ValueError):
        server.setInlineField("u", "task", "TASK-fe04afb0", "status", "Finished")    # not in task_status
    with pytest.raises(ValueError):
        server.setInlineField("u", "reporting", "REP-30d6f749", "status", "done")    # proof path only
    with pytest.raises(ValueError):
        server.setInlineField("u", "task", "TASK-fe04afb0", "account", "Acme Analytics")    # not whitelisted


def test_reporting_notes_reach_the_task_row(db):
    _seed()
    server.setInlineField("u", "reporting", "REP-30d6f749", "notes", "Waiting on finance")
    row = next(t for t in server.getTodos("u")["items"] if t["task_id"] == "REP-30d6f749")
    assert row["evidence"] == "Waiting on finance"


def test_paste_saves_good_cells_and_reports_bad_ones(db):
    _seed()
    res = task_grid.setInlineCells("u", [
        {"kind": "reporting", "id": "REP-30d6f749", "field": "deadline", "value": "2026-12-12"},
        {"kind": "reporting", "id": "REP-30d6f749", "field": "notes", "value": "Sent draft to programme"},
        {"kind": "task", "id": "TASK-fe04afb0", "field": "deadline", "value": "next week"},
        {"kind": "task", "id": "TASK-fe04afb0", "field": "status", "value": "Whatever"}])
    assert res["saved"] == 2 and [f["i"] for f in res["failed"]] == [2, 3]
    assert "not a date" in res["failed"][0]["error"]
    r = webdb.one("reporting_timelines", "reporting_id", "REP-30d6f749")
    assert r["deadline"] == "2026-12-12" and r["notes"] == "Sent draft to programme"
    assert webdb.one("tasks", "task_id", "TASK-fe04afb0")["deadline"] == "2026-10-02"   # bad cell untouched
    with pytest.raises(ValueError):
        task_grid.setInlineCells("u", [])


def test_status_case_migration_is_idempotent(db):
    _seed()
    task_grid.migrate_status_case()
    assert webdb.one("tasks", "task_id", "TASK-048164c4")["status"] == "Open"
    assert webdb.one("tasks", "task_id", "TASK-cxl")["status"] == "Cancelled"            # left alone
    assert task_grid.migrate_status_case() == 0


# --- the Monday email ---------------------------------------------------------------------------
def test_digest_groups_by_owner_and_routes_unowned_to_admin(db, monkeypatch):
    monkeypatch.setattr(overdue_digest, "ADMIN_EMAIL", USER)   # unowned items go to the admin's address
    _seed()
    items = server.getTodos("u")["items"]
    entries = {e["member"]["team_id"]: e for e in overdue_digest.build(items, server._rows("team"), TODAY)}
    assert set(entries) == {"TM-a", "TM-s"}                                   # nothing for anyone not overdue
    assert [r["task_id"] for r in entries["TM-s"]["rows"]] == ["REP-30d6f749", "REP-9055d462"]
    assert {r["task_id"] for r in entries["TM-a"]["rows"]} == {"TASK-fe04afb0", "TASK-048164c4"}
    assert [r["task_id"] for r in entries["TM-a"]["unowned"]] == ["TASK-left"]  # a leaver's → admin
    subj, body = overdue_digest.compose(entries["TM-s"], TODAY, "https://crm.example")
    assert subj == "You have 2 overdue items in the CRM"
    assert "12 days late" in body and "https://crm.example/#needs/overdue" in body
    _, abody = overdue_digest.compose(entries["TM-a"], TODAY, "https://crm.example")
    assert "No live owner" in abody


def test_digest_never_sends_under_tests_and_records_nothing(db, monkeypatch, capsys):
    _seed()
    sent = []
    import email_common
    real = email_common.send_gmail
    monkeypatch.setattr(email_common, "send_gmail", lambda *a, **k: sent.append(k["to"]) or real(*a, **k))
    out = overdue_digest.run()
    assert out["people"] == 2 and out["sent"] == 0 and out["skipped"] == 2   # send_gmail's pytest guard
    assert webdb.config_get(overdue_digest._week_key(TODAY)) is None          # nothing recorded as sent
    overdue_digest.run(dry=True)
    assert "Subject: You have 2 overdue items in the CRM" in capsys.readouterr().out
    webdb.config_set(overdue_digest.KILL_KEY, "1")
    assert overdue_digest.run() == {"disabled": True}


def test_digest_dedupes_within_a_week(db, monkeypatch):
    _seed()
    import email_common
    calls = []
    monkeypatch.setattr(email_common, "send_gmail", lambda *a, **k: calls.append(k["to"]) or {"id": "x"})
    assert overdue_digest.run()["sent"] == 2
    again = overdue_digest.run()
    assert again["sent"] == 0 and again["already"] == 2 and len(calls) == 2


def test_nightly_chain_runs_the_digest_on_monday_ist_only():
    sh = (ROOT / "vm/cron/chains/nightly.sh").read_text()
    assert 'MONDAY=" overdue_digest "' in sh and '"$(date -u +%u)" != 7' in sh
    import housekeeping
    assert "overdue_digest" in housekeeping.STEPS


# --- browser modules (run under node) ------------------------------------------------------------
_STUB = """var _ls={};var localStorage={getItem:function(k){return _ls[k]||null;},setItem:function(k,v){_ls[k]=v;}};
var document={head:{insertAdjacentHTML:function(){}},addEventListener:function(){},getElementById:function(){return null;}};
var window=globalThis;window.ME={initials:'TM-a'};
function esc(s){return String(s);} function aesc(s){return String(s);} function _who(t){return {'TM-s':'Meera Test','TM-a':'Asha Example'}[t]||t;}
function _ownerIsMe(r){return r.owner==='TM-a';} function renderNeedsPage(){}
"""


def _node(js: str) -> dict:
    src = _STUB + (ROOT / "apps_script/modules/list_grid.js").read_text() + \
        (ROOT / "apps_script/modules/task_grid.js").read_text() + ";\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_paste_parsing_and_dates():
    out = _node("""console.log(JSON.stringify({
      grid:_lvGridParse('a\\tb\\nc\\td\\n'), one:_lvGridParse('x'),
      d1:_lvGridDate('23/11/2026'), d2:_lvGridDate('2026-1-5'), d3:_lvGridDate('next week'), d4:_lvGridDate('')}));""")
    assert out == {"grid": [["a", "b"], ["c", "d"]], "one": [["x"]],
                   "d1": "2026-11-23", "d2": "2026-01-05", "d3": None, "d4": ""}


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_overdue_tab_default_groups_and_grid_rows():
    out = _node("""
      var rows=[{store:'reporting',owner:'TM-s',overdue:true,days_late:12,text:'r'},
                {store:'tasks',owner:'TM-a',overdue:true,days_late:64,text:'t',evidence:'n'},
                {store:'account_tasks',owner:'TM-a',overdue:false,days_late:3,text:'ai'}];
      var list=_ndPrep(rows.map(function(r){return Object.assign({},r);}),undefined);
      var tab=window._lvTab.nd, g=_ndOverdueGroup(list[0]);
      window._lvTab={}; var none=_ndPrep([{store:'tasks',owner:'TM-s',overdue:true,days_late:1}],undefined);
      var tab2=window._lvTab.nd;
      window._lvTab={}; var grid=_ndPrep(rows.map(function(r){return Object.assign({},r);}),'overdue');
      console.log(JSON.stringify({tab:tab, label:g.label, order:g.order, tab2:tab2,
        gridTab:window._lvTab.nd, gridOn:_ndGridOn(), gridStores:grid.map(function(r){return r.store;}),
        notes:grid[1].notes, late:_ndLate({days_late:12}).indexOf('12d late')>0, notLate:_ndLate({days_late:0})}));""")
    assert out["tab"] == "overdue"                     # I have something overdue → open on Overdue
    assert out["label"] == "Meera Test · 1 overdue · oldest 12 days" and out["order"] == -12
    assert out["tab2"] == "focus"                      # only someone else's overdue → My focus
    assert out["gridTab"] == "overdue" and out["gridOn"] is True    # #needs/overdue = Overdue, in Grid
    assert out["gridStores"] == ["reporting", "tasks"]               # Grid: editable rows only
    assert out["notes"] == "n" and out["late"] is True and out["notLate"] == ""
