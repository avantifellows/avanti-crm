"""Three gaps the 5 Dec 2026 sheets-to-CRM write exposed in the agent bridge.

1. Cancelled: a task, an account (L4) task or a reporting row can be closed without counting as
   done, through the bridge and the website, and drops out of every open / overdue / done count.
2. One call per reporting row: addReporting / addReportingSeries take the input flags, in one write.
3. A grant's reporting_frequency can be changed after creation (agentPatch, setInlineField).
"""
import datetime as dt
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pandas as pd  # noqa: E402
import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent_rpc  # noqa: E402
import compliance  # noqa: E402
import server  # noqa: E402
import task_states  # noqa: E402
import webdb  # noqa: E402
from reconcile import TASK_COLS, _process_tasks, dedup_tasks  # noqa: E402

from tests.conftest import USER as ME  # noqa: E402
TOKEN = "t0ken"
HDR = {"Authorization": f"Bearer {TOKEN}", "X-Acting-User": ME}
SOON = (dt.date.today() + dt.timedelta(days=5)).isoformat()
PAST = (dt.date.today() - dt.timedelta(days=5)).isoformat()


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setenv("AVANTI_AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(agent_rpc, "_loopback", lambda req: True)
    webdb.ensure_schema()
    with webdb._conn() as c:
        c.execute("INSERT INTO team (team_id, initials, name, email, role, active, agent_write) "
                  "VALUES ('TM-1','AS','Test Owner',?,'admin','1','1')", (ME,))
        c.execute("INSERT INTO accounts (account_id, account_name, fr_poc, archived) "
                  "VALUES ('ACC-S','Sar-La','TM-1','')")
        c.execute("INSERT INTO grants (grant_id, account, grant_name, status, ops_poc, archived, "
                  "reporting_frequency) VALUES ('G-S','Sar-La','Sar-La FY27','Signed','TM-1','',"
                  "'Half-yearly/Annual')")
    return p


def _call(method, *args):
    r = TestClient(server.app).post("/api/agent/rpc", json={"method": method, "args": list(args)}, headers=HDR)
    body = r.json()
    return r.status_code, body.get("result", body)


def _patch(table, rid, patch):
    code, prev = _call("agentPatch", table, rid, patch)
    assert code == 200, prev
    code, out = _call("agentPatch", table, rid, patch, True, prev["if_unchanged"])
    assert code == 200, out
    return prev, out


# --- task_states ------------------------------------------------------------------------------
def test_task_states_cancelled_is_closed_but_not_done():
    for s in ("Cancelled", "cancelled", " CANCELLED "):
        assert task_states.is_closed(s) and not task_states.is_done(s) and task_states.is_cancelled(s)
    for s in ("Open", "Doing", "open", "", None):
        assert task_states.is_open(s)
    assert task_states.is_done("Done") and task_states.is_closed("dismissed")


# --- 1. Cancelled ----------------------------------------------------------------------------
def test_task_cancelled_through_the_bridge_leaves_every_open_list(db):
    tid = "T-CXL"
    webdb.insert("tasks", {"task_id": tid, "title": "Courier memento", "account": "Sar-La",
                           "assignee": "AS", "deadline": PAST, "status": "Open"})
    name2id = {"Sar-La": "ACC-S"}
    assert server._open_tasks_by_account(name2id).get("ACC-S", {}).get("count") == 1

    prev, out = _patch("Tasks", tid, {"status": "Cancelled"})
    assert prev["diff"] == [{"field": "status", "old": "Open", "new": "Cancelled"}]
    assert webdb.one("tasks", "task_id", tid)["status"] == "Cancelled"
    assert "ACC-S" not in server._open_tasks_by_account(name2id)
    assert not [i for i in server.getTodos(ME)["items"] if i.get("task_id") == tid]
    assert not [t for t in server.getMyTasks(ME) if t.get("task_id") == tid]
    with webdb._conn() as c:   # logged as the agent, with the person's name
        row = c.execute("SELECT user, new, source FROM changelog WHERE table_name='tasks' AND row_id=?",
                        (tid,)).fetchone()
    assert tuple(row) == (ME, "Cancelled", "agent")


def test_task_status_still_validated(db):
    webdb.insert("tasks", {"task_id": "T-V", "title": "x", "status": "Open"})
    code, out = _call("agentPatch", "Tasks", "T-V", {"status": "Deleted"})
    assert code == 400 and "Cancelled" in out["error"]


def test_bulk_cancel_closes_manual_and_account_tasks(db, monkeypatch):
    webdb.insert("tasks", {"task_id": "T-B", "title": "x", "status": "Open"})
    seen = []
    monkeypatch.setattr(server, "setAccountTaskStatus", lambda u, t, s: seen.append((t, s)) or {"ok": True})
    server.bulkTaskAction(ME, "cancel", [{"store": "tasks", "id": "T-B"},
                                         {"store": "account_tasks", "id": "ACC-S:x"},
                                         {"store": "reporting", "id": "R-1"}])
    assert webdb.one("tasks", "task_id", "T-B")["status"] == "Cancelled"
    assert seen == [("ACC-S:x", "cancelled")]


def _l4(task_id, text, status):
    row = {c: "" for c in TASK_COLS}
    row.update(task_id=task_id, account_id="ACC-X", account_name="X", text=text, status=status,
               created_at="2026-11-01T00:00:00+00:00", updated_at="2026-11-20T00:00:00+00:00")
    return row


def test_nightly_reconcile_never_reopens_a_cancelled_account_task():
    existing = pd.DataFrame([_l4("ACC-X:memento", "Courier the IMC memento", "cancelled")], columns=TASK_COLS)
    items = [{"text": "Courier the IMC memento", "status": "open"}]   # the model proposes it again
    out = _process_tasks("ACC-X", "X", "SP", items, existing, "2026-12-05T00:00:00+00:00")
    rows = [r for r in out if "memento" in r["text"]]
    assert [(r["task_id"], r["status"]) for r in rows] == [("ACC-X:memento", "cancelled")]
    # a duplicate id keeps the closed row, as it keeps a done one
    dup = pd.DataFrame([_l4("ACC-X:a", "a", "open"), _l4("ACC-X:a", "a", "cancelled")], columns=TASK_COLS)
    assert dedup_tasks(dup)["status"].tolist() == ["cancelled"]


def _report(rid, **kw):
    webdb.insert("reporting_timelines", {"reporting_id": rid, "grant_id": "G-S", "account_id": "ACC-S",
                                         "report_type": "Narrative", "deadline": kw.pop("deadline", PAST),
                                         "status": "open", "series_id": "", **kw})


def test_reporting_cancel_needs_a_reason_and_leaves_the_counts(db):
    _report("R-1")
    _report("R-2")
    before = compliance.getComplianceTracker(ME)["totals"]
    assert before["overdue"] == 2 and before["done"] == 0

    code, out = _call("setReportingStatus", "R-1", "cancelled")
    assert code == 400 and "why" in out["error"].lower()
    code, out = _call("setReportingStatus", "R-1", "cancelled", "", "", "entered twice from the sheet")
    assert code == 200, out
    r = webdb.one("reporting_timelines", "reporting_id", "R-1")
    assert (r["status"], r["proof_note"], r["done_on"]) == ("cancelled", "entered twice from the sheet", "")

    t = compliance.getComplianceTracker(ME)["totals"]
    assert (t["overdue"], t["done"], t["cancelled"]) == (1, 0, 1)
    assert [i["reporting_id"] for i in server._reporting_items(lead=None)] == ["R-2"]
    assert "R-1" not in {x["reporting_id"] for v in compliance._reporting_index()[0].values() for x in v}

    server.setReportingStatus(ME, "R-1", "open")   # reopen clears the reason
    r = webdb.one("reporting_timelines", "reporting_id", "R-1")
    assert (r["status"], r["proof_note"]) == ("open", "")


# --- 2. One call per reporting row -------------------------------------------------------------
def test_add_reporting_sets_the_flags_in_one_call(db):
    code, out = _call("addReporting", "grant", "G-S", "Progress Report", "", SOON, True, False)
    assert code == 200, out
    r = webdb.one("reporting_timelines", "reporting_id", out["id"])
    assert (r["needs_program"], r["needs_finance"]) == ("1", "")


def test_flags_default_by_type_and_an_explicit_false_wins(db):
    uc = server.addReporting(ME, "grant", "G-S", "Utilisation Certificate", "", SOON)["id"]
    assert webdb.one("reporting_timelines", "reporting_id", uc)["needs_finance"] == "1"
    off = server.addReporting(ME, "grant", "G-S", "Utilisation Certificate", "", SOON, None, "false")["id"]
    assert webdb.one("reporting_timelines", "reporting_id", off)["needs_finance"] == ""


def test_series_sets_flags_on_every_row(db):
    code, out = _call("addReportingSeries", "grant", "G-S", "Quarterly update", "", "quarterly",
                      "2027-01-15", 4, "", "1", "1")
    assert code == 200 and out["count"] == 4
    rows = webdb.rows("reporting_timelines", "series_id=?", (out["series_id"],))
    assert {(r["needs_program"], r["needs_finance"]) for r in rows} == {("1", "1")}
    assert sorted(r["deadline"] for r in rows) == ["2027-01-15", "2027-04-15", "2027-07-15", "2027-10-15"]


def test_series_is_all_or_nothing(db, monkeypatch):
    ids = iter(["RSER-1", "REP-a", "REP-b", "REP-a"])   # third row collides with the first
    monkeypatch.setattr(webdb, "new_id", lambda prefix: next(ids))
    with pytest.raises(Exception):
        server.addReportingSeries(ME, "grant", "G-S", "Monthly", "", "monthly", "2027-01-01", 3, "")
    assert webdb.rows("reporting_timelines") == []


# --- 3. Reporting frequency editable -----------------------------------------------------------
def test_reporting_frequency_patchable_through_the_bridge(db):
    prev, out = _patch("Grants", "G-S", {"reporting_frequency": "Quarterly/Annual"})
    assert prev["diff"] == [{"field": "reporting_frequency", "old": "Half-yearly/Annual", "new": "Quarterly/Annual"}]
    assert "money" not in prev
    assert webdb.one("grants", "grant_id", "G-S")["reporting_frequency"] == "Quarterly/Annual"


def test_reporting_frequency_editable_on_the_grant_page(db):
    server.setInlineField(ME, "grant", "G-S", "reporting_frequency", "Quarterly")
    assert webdb.one("grants", "grant_id", "G-S")["reporting_frequency"] == "Quarterly"
