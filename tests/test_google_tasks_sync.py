"""CRM tasks → Google Tasks (google_tasks_sync.py), against a fake Tasks API that keeps lists and
tasks in memory with Google's patch semantics. Never calls the real API.

Covers: the first run creates the "Avanti CRM" list and one Google task per open task of the
member's (nothing for Done tasks or other people's); a second run writes nothing; an edit patches;
a tick in Google marks the CRM task Done (and is not echoed back as a reopen); Done / reopen in
the CRM tick and untick; delete and reassign remove; a hand-deleted Google task comes back; the
dry run writes nothing anywhere; the write cap; the opt-in list and the not-connected message;
and the two rules copied from server (token slug, member emails) still match server's."""
from __future__ import annotations

import itertools
import json

import pytest

import apierrors
import google_tasks_sync as gts
import webdb

ME = "asha@example.org"


class _Req:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class FakeGoogle:
    """One user's Google Tasks: tasklists + tasks, as googleapiclient spells the calls."""

    def __init__(self):
        self.lists, self.items, self.writes = {}, {}, []
        self._ids = itertools.count(1)

    def tasklists(self):
        g = self

        class TL:
            def list(self, maxResults=100, pageToken=None):
                return _Req(lambda: {"items": [{"id": k, "title": v} for k, v in g.lists.items()]})

            def insert(self, body):
                def run():
                    lid = f"L{next(g._ids)}"
                    g.lists[lid], g.items[lid] = body["title"], {}
                    g.writes.append(("list.insert", lid))
                    return {"id": lid, "title": body["title"]}
                return _Req(run)
        return TL()

    def tasks(self):
        g = self

        class T:
            def list(self, tasklist, maxResults=100, showCompleted=True, showHidden=True, pageToken=None):
                return _Req(lambda: {"items": [dict(v) for v in g.items.get(tasklist, {}).values()]})

            def insert(self, tasklist, body):
                def run():
                    tid = f"G{next(g._ids)}"
                    g.items[tasklist][tid] = {k: v for k, v in dict(body, id=tid, status="needsAction").items()
                                              if v is not None}
                    g.writes.append(("insert", tid))
                    return dict(g.items[tasklist][tid])
                return _Req(run)

            def patch(self, tasklist, task, body):
                def run():
                    cur = g.items[tasklist][task]
                    for k, v in body.items():
                        if v is None:
                            cur.pop(k, None)
                        else:
                            cur[k] = v
                    if body.get("status") == "completed":
                        cur["completed"] = "2026-11-10T00:00:00.000Z"
                    g.writes.append(("patch", task))
                    return dict(cur)
                return _Req(run)

            def delete(self, tasklist, task):
                def run():
                    del g.items[tasklist][task]
                    g.writes.append(("delete", task))
                    return {}
                return _Req(run)
        return T()

    def only_list(self):
        (lid,) = self.lists
        return self.items[lid]


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "crm.sqlite"))
    webdb.ensure_schema()
    webdb.insert("team", {"team_id": "TM-me", "initials": "AS", "name": "Asha Example", "email": ME,
                          "other_emails": "asha@usa.example.org", "active": "1"})
    webdb.insert("team", {"team_id": "TM-vg", "initials": "VG", "name": "Ravi Example",
                          "email": "ravi@example.org", "active": "1"})
    webdb.insert("accounts", {"account_id": "ACC-acme", "account_name": "Acme Trust"})
    for tid, title, acc, who, dl, st in [
        ("T-1", "Send Q2 report", "Acme Trust", "TM-me", "2026-11-20", "Open"),
        ("T-2", "Call Priya", "", "TM-me", "", "open"),
        ("T-3", "Old thing", "", "TM-me", "2026-01-01", "Done"),
        ("T-4", "Meera's task", "", "TM-vg", "2026-11-21", "Open"),
    ]:
        webdb.insert("tasks", {"task_id": tid, "title": title, "account": acc, "grant": "", "contact": "",
                               "assignee": who, "deadline": dl, "status": st, "notes": "",
                               "created_by": ME, "created_at": "2026-11-09"})
    monkeypatch.setenv("AVANTI_GTASKS_USERS", ME)
    fake = FakeGoogle()
    monkeypatch.setattr(gts, "token_for", lambda m: "tokens/token_owner.json")
    monkeypatch.setattr(gts, "service", lambda path: fake)
    return fake


def _sync(live=True):
    return gts.run_one(gts.member_for(ME), live=live)


def _task(tid):
    return webdb.one("tasks", "task_id", tid)


def test_first_run_creates_list_and_my_open_tasks_only(env):
    n = _sync()
    assert env.lists and list(env.lists.values()) == ["Avanti CRM"]
    g = env.only_list()
    titles = sorted(t["title"] for t in g.values())
    assert titles == ["Call Priya", "Send Q2 report · Acme Trust"], "Done and other people's tasks stay out"
    q2 = next(t for t in g.values() if t["title"].startswith("Send Q2"))
    assert q2["due"] == "2026-11-20T00:00:00.000Z"
    assert "Account: Acme Trust" in q2["notes"] and "/#donor/ACC-acme" in q2["notes"]
    priya = next(t for t in g.values() if t["title"] == "Call Priya")
    assert "due" not in priya and "/#needs" in priya["notes"]
    assert n["created"] == 2 and n["live"] is True
    assert gts.state(ME)["status"] == "ok"


def test_second_run_writes_nothing(env):
    _sync()
    before = len(env.writes)
    n = _sync()
    assert len(env.writes) == before and n["unchanged"] == 2


def test_crm_edit_patches_google(env):
    _sync()
    webdb.update_fields("tasks", "task_id", "T-1", {"deadline": "2026-11-25"})
    n = _sync()
    assert n["updated"] == 1
    assert any(t["due"] == "2026-11-25T00:00:00.000Z" for t in env.only_list().values())


def test_tick_in_google_marks_crm_done_and_is_not_reopened(env):
    _sync()
    gid = next(k for k, t in env.only_list().items() if t["title"] == "Call Priya")
    env.only_list()[gid]["status"] = "completed"
    n = _sync()
    assert n["done_in_crm"] == 1 and n["done_ids"] == ["T-2"]
    assert _task("T-2")["status"] == "Done"
    log = webdb.rows("changelog", "table_name='tasks' AND row_id='T-2'")
    assert log and log[-1]["new"] == "Done (ticked in Google Tasks)" and log[-1]["source"] == "google-tasks"
    n2 = _sync()
    assert n2["reopened"] == 0 and env.only_list()[gid]["status"] == "completed"


def test_done_and_reopen_in_crm(env):
    _sync()
    webdb.update_fields("tasks", "task_id", "T-1", {"status": "Done"})
    assert _sync()["completed"] == 1
    gid = next(k for k, t in env.only_list().items() if t["title"].startswith("Send Q2"))
    assert env.only_list()[gid]["status"] == "completed"
    webdb.update_fields("tasks", "task_id", "T-1", {"status": "Open"})
    assert _sync()["reopened"] == 1
    assert env.only_list()[gid]["status"] == "needsAction" and "completed" not in env.only_list()[gid]


def test_delete_and_reassign_remove_from_google(env):
    _sync()
    webdb.delete("tasks", "task_id", "T-2")
    webdb.update_fields("tasks", "task_id", "T-1", {"assignee": "TM-vg"})
    n = _sync()
    assert n["removed"] == 2 and env.only_list() == {}
    links = gts._links(ME)
    assert {links["T-1"]["state"], links["T-2"]["state"]} == {"removed"}, "links are kept, not deleted"
    webdb.update_fields("tasks", "task_id", "T-1", {"assignee": "TM-me"})
    assert _sync()["created"] == 1, "reassigned back: a fresh Google task"


def test_hand_deleted_google_task_comes_back(env):
    _sync()
    gid = next(iter(env.only_list()))
    del env.only_list()[gid]
    assert _sync()["created"] == 1 and len(env.only_list()) == 2


def test_dry_run_writes_nothing_anywhere(env):
    n = _sync(live=False)
    assert n["created"] == 2 and n["live"] is False
    assert env.writes == [] and env.lists == {}
    assert gts._links(ME) == {} and gts.state(ME) == {}


def test_write_cap_defers_the_rest(env, monkeypatch):
    monkeypatch.setattr(gts, "MAX_WRITES", 1)
    n = _sync()
    assert n["created"] == 1 and n["deferred"] == 1
    assert _sync()["created"] == 1, "the next run picks up the rest"


def test_opt_in_and_not_connected(env, monkeypatch):
    assert gts.googleTasksStatus("ravi@example.org") == {"enabled": False}
    with pytest.raises(apierrors.UserError, match="isn't switched on"):
        gts.syncMyGoogleTasks("ravi@example.org")
    st = gts.googleTasksStatus("asha@usa.example.org")   # a linked identity counts
    assert st["enabled"] and st["connected"]
    monkeypatch.setattr(gts, "token_for", lambda m: None)
    assert gts.googleTasksStatus(ME)["connected"] is False
    with pytest.raises(apierrors.UserError, match="reconnect Google"):
        gts.syncMyGoogleTasks(ME)


def test_concurrent_run_for_same_owner_is_refused(env):
    with gts._owner_lock(ME):
        with pytest.raises(apierrors.UserError, match="already running"):
            _sync()


def test_never_live_under_pytest(monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "production")
    assert gts._prod() is False


def test_has_scope_reads_token_record(tmp_path):
    p = tmp_path / "t.json"
    p.write_text(json.dumps({"scopes": ["openid", gts.SCOPE]}))
    assert gts.has_scope(str(p))
    p.write_text(json.dumps({"scopes": ["openid"]}))
    assert not gts.has_scope(str(p))


def test_copied_rules_match_server_and_scope_is_requested():
    import server
    for e in (ME, "first.last@example.org", "asha@usa.example.org", "x@gmail.example.com"):
        assert gts.token_slug(e) == server._token_slug(e)
    m = {"email": "A@x.example.org", "other_emails": "b@y.example.org, c@z.example.org"}
    assert gts._emails_of(m) == server._emails_of(m)
    assert gts.SCOPE in server.GMAIL_SCOPES, "the Connect bundle must ask for Tasks"
    assert "syncMyGoogleTasks" in server.RPC and "googleTasksStatus" in server._READ_OK
