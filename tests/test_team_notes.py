"""Notes on an account or contact page: a call changes the one note it names, and nothing else."""
import asyncio
import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import server  # noqa: E402
import webdb  # noqa: E402
from tests.conftest import USER  # noqa: E402

TS = "2026-12-01T10:00:00+00:00"
PAGES = [("Donor_Profile", "donor_notes", "account_id"), ("Contact_Profile", "contact_notes", "contact_id")]


@pytest.fixture
def notes(tmp_path, monkeypatch):
    """Three records with a note each, all written at the same moment."""
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    for _, table, col in PAGES:
        for i in range(3):
            webdb.insert(table, {col: f"R-{i}", "ts": TS, "user": USER, "note": f"note {i}"})
    return lambda table: [r["note"] for r in webdb.rows(table)]


def _rpc(method, *args):
    r = asyncio.run(server.run_rpc(method, list(args), USER))
    return (r, 200) if isinstance(r, dict) else (json.loads(r.body), r.status_code)


@pytest.mark.parametrize("tab,table,col", PAGES)
def test_the_page_changes_the_one_note(notes, tab, table, col):
    assert _rpc("editNote", tab, col, "R-1", TS, "edited")[1] == 200
    assert notes(table) == ["note 0", "edited", "note 2"]
    assert _rpc("deleteNote", tab, col, "R-1", TS)[1] == 200
    assert notes(table) == ["note 0", "note 2"]
    assert _rpc("addNote", tab, col, "R-1", "new")[1] == 200
    assert notes(table) == ["note 0", "note 2", "new"]


@pytest.mark.parametrize("tab,table,col", PAGES)
@pytest.mark.parametrize("key", ["ts", "user", "note", "", None, "other page's"])
def test_only_the_pages_own_key_is_accepted(notes, tab, table, col, key):
    if key == "other page's":
        key = "contact_id" if col == "account_id" else "account_id"
    before = notes(table)
    idv = {"ts": TS, "user": USER, "note": "note 1"}.get(key, "R-1")
    for method, rest in (("deleteNote", [TS]), ("editNote", [TS, "edited"]), ("addNote", ["new"])):
        body, status = _rpc(method, tab, key, idv, *rest)
        assert status == 400 and "Reload the page" in body["error"], (method, key, body)
    assert notes(table) == before
    assert not [r for r in webdb.rows("changelog") if r["table_name"] == table]


def test_an_unknown_page_is_refused(notes):
    for method, rest in (("deleteNote", [TS]), ("editNote", [TS, "x"]), ("addNote", ["x"])):
        assert _rpc(method, "Tasks", "task_id", "R-1", *rest)[1] == 400
