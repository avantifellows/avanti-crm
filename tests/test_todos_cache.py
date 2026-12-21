"""The global task list is built once and shared (todos_cache), and never served stale.

Why it is cached: on prod the Tasks page's getTodos took 2-3.5 s, because it landed beside a
Giving load whose getNeedsCounts built the same list again in another thread (see
todos_cache.py). Sharing one build fixes that only if a stored list can never hide a change,
so most of these tests are about staleness: a save, a changed parquet, a new day.
"""
import sys
import threading
import time

import pandas as pd

import todos_cache

USER = "asha@example.org"


def _ids(user):
    import server
    return {t.get("task_id") for t in server.getTodos(user)["items"]}


def _add_task(tid, title="Call Example back"):
    import webdb
    webdb.insert("tasks", {"task_id": tid, "title": title, "account": "Example Foundation",
                           "grant": "", "contact": "", "assignee": "AS", "deadline": "2026-12-30",
                           "status": "", "notes": "", "created_by": "test",
                           "created_at": webdb.now_iso()})


def _count_builds(monkeypatch):
    import server
    n = {"builds": 0}
    real = server._build_todos

    def counting(accId=""):
        n["builds"] += 1
        return real(accId)
    monkeypatch.setattr(server, "_build_todos", counting)
    return n


def test_a_second_call_reuses_the_list_and_needs_counts_shares_it(crm_full, monkeypatch):
    """The Tasks page and the Giving badge (getNeedsCounts) read one build, not two."""
    import server
    n = _count_builds(monkeypatch)
    first = server.getTodos(crm_full.user)["items"]
    assert server.getTodos(crm_full.user)["items"] == first
    server.getNeedsCounts(crm_full.user)
    assert n["builds"] == 1


def test_a_saved_task_shows_at_once_and_a_closed_one_leaves(crm_full):
    import webdb
    assert "T-NEW" not in _ids(crm_full.user)
    _add_task("T-NEW")
    assert "T-NEW" in _ids(crm_full.user), "a stored list hid a task saved after it was built"
    with webdb._conn() as c:
        c.execute("UPDATE tasks SET status='Done' WHERE task_id='T-NEW'")
    assert "T-NEW" not in _ids(crm_full.user), "a task marked done came back from the stored list"


def test_a_changed_parquet_input_is_seen(crm_full):
    """open_questions is a parquet file outside SQLite: a new follow-up there must show."""
    import json

    import open_questions
    before = _ids(crm_full.user)
    df = pd.read_parquet(open_questions.PATH)
    row = df.iloc[0].to_dict()
    row.update(question_id="Q-NEW", kind="followup", question_text="Send the annual report",
               context=json.dumps({"account": "ACC-EXAMPLE"}))
    time.sleep(0.01)   # a distinct mtime even on a coarse clock
    pd.concat([df, pd.DataFrame([row])]).to_parquet(open_questions.PATH)
    after = _ids(crm_full.user)
    assert "Q-NEW" in after and "Q-NEW" not in before


def test_a_new_day_rebuilds(crm_full, monkeypatch):
    """Overdue and 'Nd late' are worked out against today, so a list never outlives its day."""
    import datetime as real_dt
    n = _count_builds(monkeypatch)
    _ids(crm_full.user)

    class _Tomorrow(real_dt.date):
        @classmethod
        def today(cls):
            return real_dt.date(2099, 1, 1)
    monkeypatch.setattr(todos_cache.datetime, "date", _Tomorrow)
    _ids(crm_full.user)
    assert n["builds"] == 2


def test_the_stored_list_expires(crm_full, monkeypatch):
    n = _count_builds(monkeypatch)
    _ids(crm_full.user)
    monkeypatch.setattr(todos_cache, "TTL_S", 0)
    _ids(crm_full.user)
    assert n["builds"] == 2


def test_callers_cannot_edit_the_stored_list(crm_full):
    import server
    rows = server.getTodos(crm_full.user)["items"]
    rows[0]["text"] = "scribbled on by a caller"
    assert server.getTodos(crm_full.user)["items"][0]["text"] != "scribbled on by a caller"


def test_concurrent_callers_wait_for_one_build(crm_full):
    """The prod case: four RPCs at once used to build the list side by side, each as slow as all."""
    builds = []

    def slow_build(accId=""):
        builds.append(1)
        time.sleep(0.2)
        return [{"task_id": "T-1"}]
    out = []
    threads = [threading.Thread(target=lambda: out.append(todos_cache.items(slow_build)))
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(builds) == 1 and out == [[{"task_id": "T-1"}]] * 4


def test_an_account_page_is_never_served_from_the_global_list(crm_full, monkeypatch):
    import server
    n = _count_builds(monkeypatch)
    server.getTodos(crm_full.user, "ACC-EXAMPLE")
    server.getTodos(crm_full.user, "ACC-EXAMPLE")
    assert n["builds"] == 2


# Every file getTodos reads must be in todos_cache's key, or a change to it would be hidden
# behind a stored list. Python's audit hook sees each open; one hook per process, switched on
# only around the build below.
_SEEN, _ON = [], [False]


def _hook(event, args):
    if _ON[0] and event in ("open", "sqlite3.connect") and args:
        _SEEN.append(str(args[0]))


def test_every_file_the_list_reads_is_in_the_cache_key(crm_full, tmp_path, monkeypatch):
    import os

    import channel_links
    import datastore
    import server
    import webdb
    # Reach the branches that read more than the fixture does: an -fr channel (channel_links).
    links = tmp_path / "channel_links.json"
    links.write_text('{"links": {}, "ignored": []}')
    monkeypatch.setattr(channel_links, "PATH", str(links))
    datastore.write(pd.DataFrame([{"channel_id": "1", "channel_name": "example-fr",
                                   "summary": ""}]), "channel_summaries")
    if not getattr(sys, "_todos_cache_hook", False):
        sys.addaudithook(_hook)
        sys._todos_cache_hook = True
    _SEEN.clear()
    _ON[0] = True
    try:
        server._build_todos()
    finally:
        _ON[0] = False
    data = {os.path.realpath(p) for p in _SEEN
            if p.endswith((".parquet", ".json", ".sqlite", ".csv", ".db"))}
    import open_questions
    watched = {os.path.realpath(p) for p in (webdb.DB_PATH, open_questions.PATH, channel_links.PATH)}
    tables = os.path.realpath(datastore.TABLES_DIR)
    unwatched = {p for p in data
                 if p not in watched and not (os.path.dirname(p) == tables and p.endswith(".parquet"))}
    assert os.path.realpath(str(links)) in data, "the test did not reach the channel_links read"
    assert not unwatched, f"getTodos reads files todos_cache does not watch: {sorted(unwatched)}"
