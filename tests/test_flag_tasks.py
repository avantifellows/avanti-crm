"""Tasks linked to flags, and tasks closed with a note (flag_tasks.py, grant page redesign PR 5).

The rules held here (docs/FLAGS.md, "Flags and tasks are separate"):
  - one open task per grant, flag and item: "+ Task" twice gives the same task, and a closed one
    is reopened rather than duplicated;
  - the four conditions: a grant moving to Ended does not close its tasks; an unreadable Budget
    app does not close them; a cleared flag that fires again reopens the same task; ticking a
    task done does not clear a flag that still fires;
  - a clear closes the task only with an edit behind it, named in the close note (decision 7,
    CLOSE_WITHOUT_EDIT); a clear with none marks it "Flag cleared: check";
  - Close… needs a note, and the refusal is an HTTP error;
  - Undo (setTaskStatus back to Open) clears the close and keeps the history.
Fake data only: Example Foundation, EXF-ORG, Test Donor.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import compliance
import flag_engine
import flag_suppressions as fs
import flag_tasks as ft
from apierrors import UserError
from tests.conftest import USER


def _seed(webdb):
    """A committed AF India grant on Example Foundation with no MoU and no budget document."""
    webdb.insert("grants", {"grant_id": "GR-EXF", "grant_code": "EXF-ORG", "account": "Example Foundation",
                            "grant_name": "Example Labs", "status": "Signed", "entity": "AF India",
                            "grant_type": "Foundation", "currency": "INR", "fy27_amount": "1000000",
                            "created_by": "t", "created_at": webdb.now_iso()})


def _g(webdb):
    return webdb.one("grants", "grant_id", "GR-EXF")


def _results(webdb, **extra):
    """Every flag result for the grant, built the way the page builds them (no Budget app unless
    `extra` brings one: its rules then read as unknown)."""
    ctx = dict(compliance.health_context(), **extra)
    return flag_engine.run(_g(webdb), ctx)


def _sync(webdb, **extra):
    return ft.sync(_g(webdb), _results(webdb, **extra))


def _task(webdb, tid):
    return webdb.one("tasks", "task_id", tid)


def _rpc(method, args, user=USER):
    import server
    r = asyncio.run(server.run_rpc(method, args, user))
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


def _set_mou(link):
    import server
    server.setInlineField(USER, "grant", "GR-EXF", "mou_link", link)


# --- the columns ----------------------------------------------------------------------------------

def test_the_tasks_columns_exist_and_the_migration_is_idempotent(crm_full):
    import webdb
    webdb.ensure_schema()
    webdb.ensure_schema()
    with webdb._conn() as c:
        cols = {r[1] for r in c.execute("PRAGMA table_info(tasks)")}
    assert set(ft.COLS) <= cols


# --- one open task per grant, flag and item -----------------------------------------------------

def test_plus_task_twice_gives_one_task(crm_full):
    import webdb
    _seed(webdb)
    a = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link", "No MoU")
    b = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link", "No MoU")
    assert a["created"] and b["existing"] and a["task_id"] == b["task_id"]
    t = _task(webdb, a["task_id"])
    assert (t["flag_code"], t["flag_item"], t["status"], t["grant"], t["account"]) == (
        "DOC-MOU", "mou_link", "Open", "Example Labs", "Example Foundation")
    assert t["assignee"] == "AS", "the account's FR POC owns it"
    other = ft.addFlagTask(USER, "GR-EXF", "DOC-BUDGET", "budget_link")
    assert other["task_id"] != a["task_id"]
    ft.set_status(USER, a["task_id"], "Done")
    c = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")
    assert c["reopened"] and c["task_id"] == a["task_id"]
    assert _task(webdb, a["task_id"])["status"] == "Open"
    assert len([t for t in webdb.rows("tasks") if t["flag_code"] == "DOC-MOU"]) == 1


def test_a_flag_task_on_an_account_with_no_fr_poc_goes_to_the_org_default(crm_full):
    """The owner comes from task_owner (the house rule): the account's FR POC, else org config
    default_fr_poc. Never whoever pressed + Task."""
    import org_config
    import webdb
    _seed(webdb)
    webdb._migrate_team_ids()
    ids = {t["initials"]: t["team_id"] for t in webdb.rows("team") if t.get("team_id")}
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"fr_poc": ""})
    with org_config.override(default_fr_poc=ids["RV"]):
        tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    assert _task(webdb, tid)["assignee"] == ids["RV"], "no FR POC: the org default, not the presser"
    with org_config.override(default_fr_poc=""):
        with pytest.raises(UserError, match="set the account's FR POC"):
            ft.addFlagTask(USER, "GR-EXF", "DOC-BUDGET", "budget_link")


def test_reporting_and_concern_flags_open_their_own_task(crm_full):
    import webdb
    _seed(webdb)
    webdb.insert("reporting_timelines", {"reporting_id": "RT-EX1", "grant_id": "GR-EXF", "account_id": "ACC-EXAMPLE",
                                         "report_type": "Annual", "deadline": "2026-01-31", "status": "open",
                                         "created_by": "t", "created_at": webdb.now_iso()})
    r = ft.addFlagTask(USER, "GR-EXF", "REP-OVERDUE", "RT-EX1")
    assert r == {"ok": True, "kind": "reporting", "reporting_id": "RT-EX1", "grant_id": "GR-EXF"}
    c = ft.addFlagTask(USER, "GR-EXF", "CONCERN", "ACC-EXAMPLE")
    assert c["kind"] == "concern" and c["task_id"] == "CONCERN-ACC-EXAMPLE"
    assert not webdb.rows("tasks"), "neither made a second task"
    with pytest.raises(UserError, match="no reporting row"):
        ft.addFlagTask(USER, "GR-EXF", "REP-SOON", "Annual|2027-01-31")
    with pytest.raises(UserError, match="no flag"):
        ft.addFlagTask(USER, "GR-EXF", "NOT-A-FLAG")
    with pytest.raises(UserError, match="not found"):
        ft.addFlagTask(USER, "GR-NOPE", "DOC-MOU", "mou_link")


# --- condition 1: a rule that was not checked closes nothing ----------------------------------

def test_moving_to_ended_does_not_close_the_task(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    webdb.update_fields("grants", "grant_id", "GR-EXF", {"status": "Grant Complete / Ended"})
    assert not [r for r in _results(webdb) if r["code"] == "DOC-MOU"], "the rule no longer applies"
    assert _sync(webdb) == []
    t = _task(webdb, tid)
    assert t["status"] == "Open" and not t["close_note"]


def test_an_unreadable_budget_app_does_not_close_the_task(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "BUD-NONE", "EXF-ORG")["task_id"]
    res = [r for r in _results(webdb) if r["code"] == "BUD-NONE"]
    assert res and res[0]["state"] == "unknown"
    assert _sync(webdb) == []
    assert _task(webdb, tid)["status"] == "Open" and not _task(webdb, tid)["close_note"]


# --- condition 2: the close note names the edit -------------------------------------------------

def test_a_fix_closes_the_task_with_a_note_naming_the_edit(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    assert _sync(webdb) == [], "still firing: nothing to do"
    _set_mou("https://drive.example.org/mou")
    acts = _sync(webdb)
    assert [a["action"] for a in acts] == ["close"]
    t = _task(webdb, tid)
    assert t["status"] == "Done" and t["closed_by"] == ft.SYNC_USER and t["closed_at"]
    assert t["close_note"].startswith("MoU link added by Alex Sample on ")
    assert _sync(webdb) == [], "a second read changes nothing"


def test_a_clear_with_no_edit_only_asks_for_a_check(crm_full, monkeypatch):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "BUD-NONE", "EXF-ORG")["task_id"]
    budget = {"budget_codes": {"EXF-ORG"}, "committed": {"EXF-ORG": 1000000.0},
              "funds_of": lambda g: 1000000.0}
    assert [r["state"] for r in _results(webdb, **budget) if r["code"] == "BUD-NONE"] == ["clear"]
    acts = _sync(webdb, **budget)
    assert [a["action"] for a in acts] == ["check"]
    t = _task(webdb, tid)
    assert t["status"] == "Open" and t["close_note"].startswith(ft.CHECK_NOTE) and ft.is_check(t)
    assert _sync(webdb, **budget) == [], "marked once"
    # Decision 7's other answer is one constant away.
    monkeypatch.setattr(ft, "CLOSE_WITHOUT_EDIT", True)
    acts = _sync(webdb, **budget)
    assert [a["action"] for a in acts] == ["close"]
    assert _task(webdb, tid)["status"] == "Done" and "no edit found" in _task(webdb, tid)["close_note"]


def test_a_check_mark_goes_away_when_the_flag_fires_again(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "BUD-NONE", "EXF-ORG")["task_id"]
    _sync(webdb, budget_codes={"EXF-ORG"}, committed={"EXF-ORG": 1000000.0}, funds_of=lambda g: 1000000.0)
    assert ft.is_check(_task(webdb, tid))
    acts = _sync(webdb, budget_codes=set(), committed={}, funds_of=lambda g: 1000000.0)
    assert [a["action"] for a in acts] == ["uncheck"]
    assert not _task(webdb, tid)["close_note"]


def test_a_switch_off_closes_the_task_with_its_note(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "mou_link", "Board letter instead of an MoU")
    acts = _sync(webdb)
    assert [a["action"] for a in acts] == ["close"]
    t = _task(webdb, tid)
    assert t["status"] == "Cancelled"
    assert t["close_note"].startswith("Don't flag, by Alex Sample on ")
    assert t["close_note"].endswith(": Board letter instead of an MoU")


# --- condition 3: flapping reopens, it does not multiply ----------------------------------------

def test_a_flag_that_fires_again_reopens_the_same_task(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    _set_mou("https://drive.example.org/mou")
    _sync(webdb)
    assert _task(webdb, tid)["status"] == "Done"
    _set_mou("")
    acts = _sync(webdb)
    assert [a["action"] for a in acts] == ["reopen"]
    t = _task(webdb, tid)
    assert t["status"] == "Open" and not t["close_note"] and not t["closed_by"]
    assert len(webdb.rows("tasks")) == 1
    assert {c["action"] for c in webdb.rows("changelog", "table_name='tasks' AND row_id=?", (tid,))} >= {
        "flag-sync-close", "flag-sync-reopen"}, "the history stays in the change log"
    # The fix before the reopen does not count again: only an edit after it closes the task.
    assert _sync(webdb) == []
    _set_mou("https://drive.example.org/mou-v2")
    assert [a["action"] for a in _sync(webdb)] == ["close"]


# --- condition 4: ticking done does not clear a flag that still fires --------------------------

def test_ticking_done_does_not_clear_the_flag(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    ft.set_status(USER, tid, "Done")
    mou = [r for r in _results(webdb) if r["code"] == "DOC-MOU"]
    assert mou and flag_engine.is_open(mou[0]), "the flag still shows"
    assert _sync(webdb) == [], "and sync leaves the person's close alone"
    t = _task(webdb, tid)
    assert t["status"] == "Done" and t["closed_by"] == USER


def test_a_flag_that_turns_into_another_carries_its_task():
    t = {"task_id": "TASK-x", "flag_code": "FR-UNCHECKED", "flag_item": "", "status": "Open"}
    res = [{"code": "FR-UNCHECKED", "state": "clear", "item": ""},
           {"code": "FR-CHANGED", "state": "fired", "item": ""}]
    assert ft.decide(t, res, {"grant_id": "GR-EXF"}, "2026-12-21") == ("carry", {"flag_code": "FR-CHANGED"})


# --- Close… and Undo --------------------------------------------------------------------------

@pytest.mark.parametrize("note", ["", "  ", None])
def test_close_needs_a_note(crm_full, note):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    with pytest.raises(UserError, match="note is required"):
        ft.closeTask(USER, tid, "not_needed", note)
    assert _task(webdb, tid)["status"] == "Open"


def test_close_reasons_and_the_http_refusal(crm_full):
    import webdb
    _seed(webdb)
    a = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    b = ft.addFlagTask(USER, "GR-EXF", "DOC-BUDGET", "budget_link")["task_id"]
    status, body = _rpc("closeTask", [a, "not_needed", ""])
    assert status == 400 and "note is required" in body["error"]
    status, body = _rpc("closeTask", [a, "forgot", "why"])
    assert status == 400 and "reason" in body["error"]
    status, body = _rpc("closeTask", [a, "not_needed", "Donor waived the MoU"])
    assert status == 200 and body["result"]["status"] == "Cancelled"
    assert _task(webdb, a)["close_note"] == "Not needed: Donor waived the MoU"
    ft.closeTask(USER, b, "done_elsewhere", "Sent by the finance team")
    t = _task(webdb, b)
    assert t["status"] == "Done" and t["close_note"] == "Done elsewhere: Sent by the finance team"
    assert t["closed_by"] == USER


def test_undo_reopens_and_keeps_the_history(crm_full):
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    status, body = _rpc("setTaskStatus", [tid, "Done"])
    assert status == 200
    t = _task(webdb, tid)
    assert t["status"] == "Done" and t["closed_by"] == USER and t["closed_at"]
    _rpc("setTaskStatus", [tid, "Open"])                       # the 5-second Undo
    t = _task(webdb, tid)
    assert t["status"] == "Open" and not t["closed_by"] and not t["closed_at"]
    log = [c["new"] for c in webdb.rows("changelog", "table_name='tasks' AND row_id=? AND field='status'", (tid,))]
    assert log[-2:] == ["Done", "Open"]


def test_a_status_change_on_a_missing_task_is_an_error(crm_full):
    status, body = _rpc("setTaskStatus", ["TASK-nope", "Done"])
    assert status == 400 and "refresh" in body["error"]


# --- the page's rows --------------------------------------------------------------------------

def test_get_grant_tasks_lists_this_grants_tasks_only(crm_full):
    import server
    import webdb
    _seed(webdb)
    a = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    b = ft.addFlagTask(USER, "GR-EXF", "DOC-BUDGET", "budget_link")["task_id"]
    server.createTask(USER, {"title": "Call Test Donor", "account": "Example Foundation", "assignee": "AS",
                             "status": "Open"})                    # an account task: not this grant's
    ft.closeTask(USER, b, "cancelled", "Duplicate")
    status, body = _rpc("getGrantTasks", ["GR-EXF"])
    assert status == 200
    p = body["result"]
    assert [r["task_id"] for r in p["open"]] == [a] and [r["task_id"] for r in p["done"]] == [b]
    row = p["open"][0]
    assert row["flag_code"] == "DOC-MOU" and row["owner_name"] == "Alex Sample" and row["store"] == "tasks"
    assert p["done"][0]["close_note"] == "Cancelled: Duplicate"


def test_a_viewer_cannot_add_or_close(crm_full):
    import webdb
    _seed(webdb)
    webdb.insert("team", {"initials": "VW", "name": "Vee Viewer", "email": "viewer@avantifellows.org",
                          "role": "viewer", "active": "1"})
    status, _ = _rpc("addFlagTask", ["GR-EXF", "DOC-MOU", "mou_link"], user="viewer@avantifellows.org")
    assert status == 403
    status, _ = _rpc("getGrantTasks", ["GR-EXF"], user="viewer@avantifellows.org")
    assert status == 200


# --- the grant page read (grant_view.getGrantPage) -------------------------------------------------

def test_the_grant_page_read_syncs_and_lists_open_and_done(crm_full):
    import webdb
    import grant_view
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    p = grant_view.getGrantPage(USER, "GR-EXF")
    row = next(r for r in p["tasks"]["items"] if r.get("task_id") == tid)
    assert (row["store"], row["flag_code"], row["flag_item"]) == ("tasks", "DOC-MOU", "mou_link")
    assert p["tasks"]["sync"] == {"changed": []} and p["tasks"]["done"] == []
    _set_mou("https://drive.example.org/mou")
    p = grant_view.getGrantPage(USER, "GR-EXF")          # the read itself closes the fixed flag's task
    assert tid not in [r.get("task_id") for r in p["tasks"]["items"]]
    done = next(r for r in p["tasks"]["done"] if r["task_id"] == tid)
    assert done["status"] == "Done" and done["close_note"].startswith("MoU link added by ")
    assert done["closed_by_name"] == ft.SYNC_USER, "the sync is named as itself"
    assert [c["action"] for c in p["tasks"]["sync"]["changed"]] == ["close"]


def test_a_sync_failure_is_shown_on_the_page_not_swallowed(crm_full, monkeypatch, caplog):
    import webdb
    import grant_view
    _seed(webdb)

    def boom(*a, **k):
        raise RuntimeError("change log unreadable")
    monkeypatch.setattr(ft, "sync", boom)
    p = grant_view.getGrantPage(USER, "GR-EXF")
    assert "change log unreadable" in p["tasks"]["sync"]["error"]
    assert any("flag task sync failed" in r.message and r.exc_info for r in caplog.records), "logged with its stack"


def test_the_command_line_dry_run_lists_and_writes_nothing(crm_full, capsys):
    """`python -m flag_tasks --dry-run` is the read before a nightly sync is switched on (a bulk
    auto-writer runs as a dry run on prod first). It prints what --apply would do and changes no
    task; a missing or unknown flag is a usage error, not a silent run."""
    import webdb
    _seed(webdb)
    tid = ft.addFlagTask(USER, "GR-EXF", "DOC-MOU", "mou_link")["task_id"]
    _set_mou("https://drive.example.org/mou")
    assert ft.main(["--dry-run"]) == 0
    out = capsys.readouterr()
    assert f"GR-EXF\t{tid}\tDOC-MOU\tclose" in out.out and "would change" in out.err
    assert _task(webdb, tid)["status"] != "Done"
    assert ft.main([]) == 2 and ft.main(["--now"]) == 2
