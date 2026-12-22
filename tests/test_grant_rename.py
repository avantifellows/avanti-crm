"""Renaming a grant carries the tasks that name it (grant_rename.py), whichever way it is renamed:
on its page (setInlineField), through saveRecord, or from Claude (agentPatch, whose HTTP path is in
test_agent_rpc.py). Fake data only."""
from __future__ import annotations

import pytest

import agent_rpc
import flag_tasks
import grant_rename
import server
import webdb
from apierrors import UserError
from tests.conftest import USER

ACCT, OLD, NEW = "Example Foundation", "Example Labs", "Example Labs FY27"


def _grant(gid, name=OLD, account=ACCT, **kw):
    webdb.insert("grants", {"grant_id": gid, "grant_code": gid + "-ORG", "account": account, "grant_name": name,
                            "status": "Sent", "entity": "AF India", "currency": "INR",
                            "created_by": "t", "created_at": webdb.now_iso(), **kw})


def _task(tid, grant=OLD, account=ACCT, status="Open"):
    webdb.insert("tasks", {"task_id": tid, "title": tid, "account": account, "grant": grant, "assignee": "TM-1",
                           "status": status, "created_by": "t", "created_at": webdb.now_iso()})


def _on(gid):
    return sorted(t["task_id"] for t in flag_tasks.tasks_of(webdb.one("grants", "grant_id", gid)))


def _names(tid):
    return webdb.one("tasks", "task_id", tid)["grant"]


def _log(table, rid):
    return [(r["action"], r["field"], r["old"], r["new"], r["user"])
            for r in webdb.rows("changelog", "table_name=? AND row_id=?", (table, rid))]


def _inline(gid, name):
    return server.setInlineField(USER, "grant", gid, "grant_name", name)


def _save(gid, name):
    cfg = server.getFormConfig(USER, "Grants", gid)
    vals = {f["name"]: f["value"] for f in cfg["fields"] if not f.get("auto")}
    return server.saveRecord(USER, {"table": "Grants", "id": gid, "values": {**vals, "grant_name": name}})


def _patch(gid, name):
    p = agent_rpc.agentPatch(USER, "Grants", gid, {"grant_name": name})
    return agent_rpc.agentPatch(USER, "Grants", gid, {"grant_name": name}, True, p["if_unchanged"])


WAYS = pytest.mark.parametrize("rename", [_inline, _save, _patch], ids=["page", "saveRecord", "connector"])


@pytest.fixture
def g(crm_full):
    _grant("GR-EXF")
    for tid, kw in {"T-OPEN": {}, "T-DONE": {"status": "Done"}, "T-ID": {"grant": "GR-EXF"},
                    "T-NOACCT": {"account": ""}, "T-ELSEWHERE": {"account": "Acme Trust"},
                    "T-OTHER": {"grant": "Example Library"}, "T-NONE": {"grant": ""}}.items():
        _task(tid, **kw)
    _grant("GR-LIB", "Example Library")
    return "GR-EXF"


@WAYS
def test_every_task_stays_on_the_grant_and_the_log_has_the_old_name(g, rename):
    assert _on(g) == ["T-DONE", "T-ID", "T-OPEN"]
    assert rename(g, NEW)["ok"]
    assert webdb.one("grants", "grant_id", g)["grant_name"] == NEW
    assert _on(g) == ["T-DONE", "T-ID", "T-OPEN"]
    assert _on("GR-LIB") == ["T-OTHER"]
    assert [_names(t) for t in ("T-OPEN", "T-DONE", "T-NOACCT")] == [NEW] * 3
    # by id: nothing to change. Another account's, another grant's and a grantless task: not this one's.
    assert [_names(t) for t in ("T-ID", "T-ELSEWHERE", "T-OTHER", "T-NONE")] == ["GR-EXF", OLD, "Example Library", ""]
    for t in ("T-OPEN", "T-DONE", "T-NOACCT"):
        assert _log("tasks", t) == [("rename-cascade", "grant", OLD, NEW, USER)]
    for t in ("T-ID", "T-ELSEWHERE", "T-OTHER", "T-NONE"):
        assert _log("tasks", t) == []
    action, field, old, new, who = _log("grants", g)[-1]
    assert (old, who) == (OLD, USER) and (field, new) in (("grant_name", NEW), ("", f"grant_name={NEW}"))


@WAYS
def test_a_grant_that_shares_its_name_leaves_the_tasks_with_the_other(g, rename):
    """A renewal starts with its predecessor's name, so both show the same tasks. Renaming one used to
    take them all from the other."""
    _grant("GR-REN", renews_grant_id=g)
    r = rename("GR-REN", NEW)
    assert _on(g) == ["T-DONE", "T-ID", "T-OPEN"] and _on("GR-REN") == []
    assert all(_log("tasks", t) == [] for t in ("T-OPEN", "T-DONE", "T-NOACCT"))
    if rename is not _save:
        assert (r["tasks_carried"], r["tasks_left"]) == (0, 2) and "2 tasks stay" in r["note"]
    # The names differ now, so the one left takes its tasks along.
    rename(g, "Example Labs FY26")
    assert _names("T-OPEN") == "Example Labs FY26" and _on("GR-REN") == []


@WAYS
def test_an_archived_namesake_does_not_keep_the_tasks(g, rename):
    _grant("GR-DEAD", archived="1")
    rename(g, NEW)
    assert _on(g) == ["T-DONE", "T-ID", "T-OPEN"]
    assert _names("T-NOACCT") == OLD            # another grant had the name: not provably this one's


@WAYS
def test_a_name_that_would_mix_two_grants_tasks_is_refused(g, rename):
    with pytest.raises(UserError, match="tasks would mix"):
        rename(g, "Example Library")
    assert webdb.one("grants", "grant_id", g)["grant_name"] == OLD
    assert _on("GR-LIB") == ["T-OTHER"] and _log("grants", g) == []


def test_a_taken_name_is_fine_when_no_task_would_mix(g):
    _grant("GR-A", "Example Hall")
    _grant("GR-B", "Example Yard")
    assert _inline("GR-A", "Example Yard")["ok"]
    _grant("GR-C", "Example Library", account="Acme Trust")        # the same name on another account
    assert _inline("GR-C", OLD)["ok"]


@WAYS
def test_a_blank_name_is_refused(g, rename):
    with pytest.raises(UserError, match="needs a name|required"):
        rename(g, "  ")
    assert _on(g) == ["T-DONE", "T-ID", "T-OPEN"]


@WAYS
def test_the_grant_and_its_tasks_are_one_transaction(g, rename, monkeypatch):
    real = grant_rename.apply

    def fail(c, p):
        real(c, p)
        raise RuntimeError("disk full")
    monkeypatch.setattr(grant_rename, "apply", fail)
    with pytest.raises(RuntimeError):
        rename(g, NEW)
    assert webdb.one("grants", "grant_id", g)["grant_name"] == OLD and _names("T-OPEN") == OLD
    assert _log("grants", g) == [] and _log("tasks", "T-OPEN") == []


def test_a_refused_name_stops_saverecord_before_it_frees_a_code(g):
    """saveRecord parks an archived grant's code when this one takes it: not when the save is refused."""
    _grant("GR-OLD", "Example Attic", archived="1")
    cfg = server.getFormConfig(USER, "Grants", g)
    vals = {f["name"]: f["value"] for f in cfg["fields"] if not f.get("auto")}
    vals.update(grant_name="Example Library", grant_code="GR-OLD-ORG")
    with pytest.raises(UserError, match="tasks would mix"):
        server.saveRecord(USER, {"table": "Grants", "id": g, "values": vals})
    assert webdb.one("grants", "grant_id", "GR-OLD")["grant_code"] == "GR-OLD-ORG"


def test_other_saves_touch_no_task(g):
    assert _inline(g, OLD) == {"ok": True, "value": OLD}
    assert server.setInlineField(USER, "grant", g, "likelihood", "High") == {"ok": True, "value": "High"}
    assert _save(g, OLD)["ok"]
    assert _log("tasks", "T-OPEN") == []


def test_renaming_a_grant_that_is_gone_says_so(g):
    with pytest.raises(UserError, match="no longer exists"):
        _inline("GR-GONE", NEW)


def test_moved_and_renamed_in_one_save_keeps_its_tasks(g):
    """agentPatch may change the account too (grant_move.py): each task gets both."""
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation"})
    patch = {"grant_name": NEW, "account": "Acme Trust"}
    p = agent_rpc.agentPatch(USER, "Grants", g, patch)
    agent_rpc.agentPatch(USER, "Grants", g, patch, True, p["if_unchanged"], p.get("money_confirmation", ""))
    assert _on(g) == ["T-DONE", "T-ID", "T-OPEN"]
    t = webdb.one("tasks", "task_id", "T-OPEN")
    assert (t["grant"], t["account"]) == (NEW, "Acme Trust")
