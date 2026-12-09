"""Board POC is a managed list (Lists page), not "team members with a board_role".

The AF USA ops lead (CRM Testing, 2026-11-06): the Board POC picker offered only CRM users, so the AF USA
board members — who are not CRM users — could not be assigned. The picker now reads the
`board_poc` list: seeded add-only from board-eligible team members (value = team_id, so the
existing data still matches) and extended by name on the Lists page, which Fundraising
editors may now manage. Nothing on that page deletes: rename = relabel, retire = hide.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
import list_admin  # noqa: E402
import server  # noqa: E402
import agent_rpc  # noqa: E402

USER = "staff@example.org"


@pytest.fixture
def db(monkeypatch):
    d = tempfile.mkdtemp(prefix="crm_boardpoc_")
    path = os.path.join(d, "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    webdb.ensure_schema()
    for tid, name, board, active, archived in [
        ("TM-aaaa", "Asha Example", "Board Member", "1", ""),
        ("TM-bbbb", "Ravi Test", "Board Member", "1", ""),
        ("TM-cccc", "Meera Ops", "", "1", ""),              # no board role → not offered
        ("TM-dddd", "Gone Advisor", "Advisor", "", ""),     # inactive → not seeded
        ("TM-eeee", "Left Member", "Advisor", "1", "1"),    # archived → not seeded
    ]:
        webdb.insert("team", {"team_id": tid, "name": name, "initials": tid[-2:].upper(),
                              "board_role": board, "active": active, "archived": archived})
    list_admin._invalidate()
    list_admin.seed(server.ENUMS)
    yield
    list_admin._invalidate()


def _opts():
    return {o["value"]: o["label"] for o in list_admin.options("board_poc")}


def test_seeded_from_board_eligible_team_members(db):
    assert _opts() == {"TM-aaaa": "Asha Example", "TM-bbbb": "Ravi Test"}


def test_non_users_added_by_name_and_offered_everywhere(db):
    list_admin.save_option(USER, "board_poc", "Test Advisor")   # label defaults to value
    assert _opts()["Test Advisor"] == "Test Advisor"
    boot_opts = list_admin.client_lists()["board_poc"]
    assert any(o["value"] == "Test Advisor" for o in boot_opts)
    # the contact form's Board POC picker reads the same list
    cfg = server.getFormConfig(USER, "Contacts", None)
    picker = next(f for f in cfg["fields"] if f["name"] == "board_poc")["options"]
    assert {o["value"] for o in picker} == set(_opts())


def test_reseed_keeps_renames_and_hidden_rows(db):
    list_admin.save_option(USER, "board_poc", "TM-aaaa", label="Asha E.")    # rename
    list_admin.set_active(USER, "board_poc", "TM-bbbb", active=False)          # retire
    n = len(webdb.rows("list_options", "list_name=?", ("board_poc",)))
    list_admin.seed(server.ENUMS)                                              # hourly re-run
    assert len(webdb.rows("list_options", "list_name=?", ("board_poc",))) == n
    assert _opts() == {"TM-aaaa": "Asha E."}                                 # hidden stays hidden


def test_new_board_eligible_team_member_appears_on_reseed(db):
    webdb.insert("team", {"team_id": "TM-ffff", "name": "New Advisor", "initials": "NA",
                          "board_role": "Advisor", "active": "1", "archived": ""})
    list_admin.seed(server.ENUMS)
    assert _opts()["TM-ffff"] == "New Advisor"


@pytest.mark.parametrize("is_admin,member,ok", [
    (True, None, True),
    (False, {"role": "editor", "department": "Fundraising"}, True),
    (False, {"role": "", "department": "Both"}, True),
    (False, {"role": "editor", "department": ""}, True),        # blank dept = Fundraising (app default)
    (False, {"role": "editor", "department": "Operations"}, False),
    (False, {"role": "viewer", "department": "Fundraising"}, False),
    (False, {"role": "finance", "department": "Fundraising"}, False),
    (False, None, False),
])
def test_lists_page_open_to_fundraising_editors(is_admin, member, ok):
    assert list_admin.can_edit(is_admin, member) is ok


def test_list_rpcs_gate_on_fundraising_not_admin(db, monkeypatch):
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    monkeypatch.setattr(server, "_is_active_member",
                        lambda u: {"role": "editor", "department": "Fundraising"})
    server.saveListOption("fr.editor@example.org", "board_poc", "Jane Doe", "Jane Doe")
    assert "Jane Doe" in _opts()
    assert server.getLists("fr.editor@example.org")["lists"]
    monkeypatch.setattr(server, "_is_active_member",
                        lambda u: {"role": "editor", "department": "Operations"})
    with pytest.raises(PermissionError):
        server.saveListOption("ops@example.org", "board_poc", "X", "X")


def test_connector_board_poc_accepts_list_values_labels_and_pairs(db):
    list_admin.save_option(USER, "board_poc", "Test Advisor")
    clean = lambda v: agent_rpc._clean(server, "Contacts", "board_poc", v)
    assert clean("Test Advisor") == "Test Advisor"
    assert clean("ravi test") == "TM-bbbb"                       # by label
    assert clean("TM-aaaa, Test Advisor") == "TM-aaaa,Test Advisor"
    with pytest.raises(agent_rpc.UserError):
        clean("Somebody Unknown")
