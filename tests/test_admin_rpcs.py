"""Calls only an admin may make (admin_rpcs.ADMIN_ONLY), on the website and through the connector."""
import asyncio
import json
import os
import subprocess
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import agent_permissions  # noqa: E402
import housekeeping  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
from tests.conftest import PREVIEW_HTML, preview_js  # noqa: E402

ADMIN, ADMIN2 = "admin@example.org", "second-admin@example.org"
EDITOR, VIEWER, FINANCE = "editor@example.org", "viewer@example.org", "finance@example.org"
METHODS = ("startEmailSearch", "getEmailSearch", "importMailchimp", "migrateGrantFunnel",
           "mergeHighConfidenceDuplicates", "recomputeEngagement")


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    with webdb._conn() as c:
        for i, (email, role) in enumerate(((ADMIN, "admin"), (ADMIN2, "admin"), (EDITOR, "editor"),
                                           (VIEWER, "viewer"), (FINANCE, "finance"))):
            c.execute("INSERT INTO team (team_id, initials, name, email, role, active, agent_write) "
                      "VALUES (?,?,?,?,?,'1','1')", (f"TM-{i}", f"T{i}", f"Test {role} {i}", email, role))
    return p


def _rpc(method, args, user):
    r = asyncio.run(server.run_rpc(method, args, user))
    return (r, 200) if isinstance(r, dict) else (json.loads(r.body), r.status_code)


@pytest.mark.parametrize("method", METHODS)
def test_only_an_admin_gets_through(db, monkeypatch, method):
    ran = []
    monkeypatch.setitem(server.RPC, method, lambda user, *a: ran.append(user) or {"ok": True})
    for who in (EDITOR, VIEWER, FINANCE):
        body, status = _rpc(method, [], who)
        assert status == 403 and "admin" in body["error"], (method, who, body)
    assert ran == []
    assert _rpc(method, [], ADMIN)[1] == 200 and ran == [ADMIN]


def test_other_calls_keep_their_rule(db):
    assert server._rpc_allowed("saveRecord", EDITOR) and not server._rpc_allowed("saveRecord", VIEWER)
    assert server._rpc_allowed("listDonors", VIEWER)


@pytest.mark.parametrize("method", METHODS)
def test_the_connector_agrees(db, method):
    can = lambda tier: agent_permissions.allowed(method, tier, plain_read=method in server._READ_OK)  # noqa: E731
    assert can("admin") and not can("editor") and not can("finance") and not can("")


def test_a_search_answers_only_the_admin_who_started_it(db, monkeypatch):
    import email_engine
    monkeypatch.setattr(email_engine.EmailEngine, "search",
                        lambda self, q, **k: {"messages": [{"subject": "Test"}], "errors": [], "users": ["asha"]})
    job = _rpc("startEmailSearch", ["from:example.org"], ADMIN)[0]["result"]["job_id"]
    for _ in range(100):
        got = _rpc("getEmailSearch", [job], ADMIN)[0]["result"]
        if got["status"] != "running":
            break
        __import__("time").sleep(0.02)
    assert got["status"] == "done" and got["messages"] == [{"subject": "Test"}]
    assert _rpc("getEmailSearch", [job], ADMIN2)[0]["result"] == {"status": "unknown"}


def test_the_nightly_engagement_step_still_runs_with_no_user(db):
    """The step calls the function itself, not the RPC, so it has no user and needs none."""
    assert isinstance(housekeeping.STEPS["engagement"](), dict)


def _node(js):
    return subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout.strip()


def test_the_page_and_its_links_are_hidden_from_everyone_else():
    nav = next(ln for ln in PREVIEW_HTML.read_text().splitlines() if "{key:'emailsearch'" in ln)
    assert "admin:true" in nav      # the rail and the top search both drop admin rows for non-admins
    js = ("var window={},ME,shown='';window.ME=ME={can_admin:%s};function setView(h){shown=h;}"
          "function aesc(s){return s;}\n" + preview_js("function renderEmailSearch(")
          + "\nrenderEmailSearch();console.log(shown.indexOf('id=\"esq\"')>=0?'box':shown.indexOf('Admins only')>=0?'refused':'?');")
    assert _node(js % "false") == "refused"
    assert _node(js % "true") == "box"
