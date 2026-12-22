"""Editing an account in place (account_edit.py): one field at a time, a rename that carries every
record linked by name, and archive / restore, for editors only."""
from __future__ import annotations

import asyncio
import json

import pytest

import account_edit
import server
import webdb
from apierrors import UserError

USER = "editor@example.org"
VIEWER = "viewer@example.org"
ACC = "ACC-EXAMPLE"


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "crm.sqlite"), raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", webdb.DB_PATH)
    webdb.ensure_schema()
    for who, role in ((USER, "editor"), (VIEWER, "viewer")):
        webdb.insert("team", {"initials": role[:2].upper(), "name": f"Test {role}", "email": who, "role": role, "active": "1"})
    webdb.insert("accounts", {"account_id": ACC, "account_name": "Example Foundation", "type": "Foundation",
                              "priority": "H", "domain": "example.org", "notes": "Old note", "archived": ""})
    webdb.insert("accounts", {"account_id": "ACC-OLD", "account_name": "Acme Trust", "type": "Foundation", "archived": "1"})
    webdb.insert("grants", {"grant_id": "GR-1", "account": "Example Foundation", "grant_name": "Labs", "archived": ""})
    webdb.insert("contacts", {"contact_id": "C-1", "full_name": "Asha Example", "account": "Acme Trust, Example Foundation"})
    webdb.insert("tasks", {"task_id": "T-1", "title": "Call", "account": "Example Foundation", "status": "Open"})


def _acc():
    return webdb.one("accounts", "account_id", ACC)


def _log(action="edit"):
    return [(r["field"], r["old"], r["new"], r["user"]) for r in webdb.rows("changelog")
            if r["row_id"] == ACC and r["action"] == action]


def _rpc(method, args, user):
    r = asyncio.run(server.run_rpc(method, args, user))
    return (200, r["result"]) if isinstance(r, dict) else (r.status_code, json.loads(r.body)["error"])


def test_rename_carries_grants_contacts_and_tasks(db):
    r = account_edit.renameAccount(USER, ACC, "  Example   Trust ")
    assert r == {"ok": True, "value": "Example Trust", "changed": True, "links": 3}
    assert webdb.one("grants", "grant_id", "GR-1")["account"] == "Example Trust"
    assert webdb.one("tasks", "task_id", "T-1")["account"] == "Example Trust"
    assert webdb.one("contacts", "contact_id", "C-1")["account"] == "Acme Trust, Example Trust", "the other link stays"
    assert _log() == [("account_name", "Example Foundation", "Example Trust", USER)]
    assert _log("rename-cascade") == [("refs", "Example Foundation", "Example Trust (3 rows)", USER)]
    a = _acc()
    assert (a["type"], a["priority"], a["domain"], a["notes"]) == ("Foundation", "H", "example.org", "Old note"), \
        "no other field is blanked"


@pytest.mark.parametrize("name,why", [("acme trust", "already called"), ("A, B", "comma"), ("   ", "needs a name")])
def test_a_refused_name_changes_nothing(db, name, why):
    with pytest.raises(UserError, match=why):
        account_edit.renameAccount(USER, ACC, name)
    assert _acc()["account_name"] == "Example Foundation" and not _log()
    assert webdb.one("grants", "grant_id", "GR-1")["account"] == "Example Foundation"


def test_the_same_name_writes_nothing_and_a_change_of_case_is_a_rename(db):
    assert account_edit.renameAccount(USER, ACC, "Example Foundation")["changed"] is False and not _log()
    account_edit.renameAccount(USER, ACC, "EXAMPLE Foundation")
    assert webdb.one("grants", "grant_id", "GR-1")["account"] == "EXAMPLE Foundation"


@pytest.mark.parametrize("field,typed,stored", [
    ("domain", "https://www.Acme.test/about?x=1", "acme.test"), ("domain", "asha@acme.test", "acme.test"),
    ("domain", "", ""), ("folder_link", "drive.example.org/a/b", "https://drive.example.org/a/b"),
    ("folder_link", "https://drive.example.org/a?x=1", "https://drive.example.org/a?x=1"),
    ("location_note", " Near  the\nstation ", "Near the station"), ("discord_channel", "#example", "#example"),
    ("notes", "One\r\nTwo\n", "One\nTwo")])
def test_a_field_saves_alone_and_logs_the_old_value(db, field, typed, stored):
    before = _acc()
    assert account_edit.setAccountField(USER, ACC, field, typed)["value"] == stored
    after, old = _acc(), before[field] or ""
    assert after[field] == stored and {k: v for k, v in after.items() if k != field} == \
        {k: v for k, v in before.items() if k != field}
    assert _log() == [(field, old, stored, USER)]


@pytest.mark.parametrize("field,typed,why", [
    ("domain", "not a domain", "not a website domain"), ("domain", "example", "not a website domain"),
    ("domain", "a.test, b.test", "not a website domain"), ("domain", "gmail.com", "shared by many"),
    ("folder_link", "javascript:alert(1)", "not a link"), ("folder_link", "the shared folder", "not a link"),
    ("folder_link", "https://", "not a link"), ("priority", "H", "can't be changed here"),
    ("account_name", "X", "can't be changed here")])
def test_a_refused_value_changes_nothing_and_says_why(db, field, typed, why):
    before = _acc()
    with pytest.raises(UserError, match=why):
        account_edit.setAccountField(USER, ACC, field, typed)
    assert _acc() == before and not _log()


def test_a_folder_the_configuration_resets_is_refused(db, monkeypatch):
    # webdb._migrate_repoint_donor_folder_links puts these links back at every start.
    import drive_config
    monkeypatch.setattr(drive_config, "donor_roots", lambda: {ACC: "ROOT1"})
    with pytest.raises(UserError, match="fixed in the CRM's configuration"):
        account_edit.setAccountField(USER, ACC, "folder_link", "https://drive.example.org/other")
    account_edit.setAccountField(USER, ACC, "folder_link", "https://drive.google.com/drive/folders/ROOT1")


def test_a_missing_account_is_an_error(db):
    with pytest.raises(UserError, match="no longer exists"):
        account_edit.setAccountField(USER, "ACC-NONE", "notes", "x")


def test_a_viewer_is_refused_everywhere(db):
    for method, args in (("setAccountField", [ACC, "notes", "x"]), ("renameAccount", [ACC, "New name"]),
                         ("setArchived", ["Accounts", ACC, True])):
        assert _rpc(method, args, VIEWER)[0] == 403, method
    for call in (lambda: account_edit.setAccountField(VIEWER, ACC, "notes", "x"),
                 lambda: account_edit.renameAccount(VIEWER, ACC, "New name")):
        with pytest.raises(PermissionError):      # the functions check too, not only the gate
            call()
    a = _acc()
    assert (a["account_name"], a["notes"], a["archived"]) == ("Example Foundation", "Old note", "")


def test_a_refusal_reaches_the_page_in_words(db):
    code, msg = _rpc("renameAccount", [ACC, "Acme Trust"], USER)
    assert code == 400 and "already called" in msg


def test_archive_and_restore(db):
    assert _rpc("setArchived", ["Accounts", ACC, True], USER) == (200, {"ok": True, "archived": True})
    assert _acc()["archived"] == "1" and len(_log("archive")) == 1
    assert webdb.one("grants", "grant_id", "GR-1")["archived"] == "", "its grants are left alone"
    assert _rpc("setArchived", ["Accounts", ACC, False], USER) == (200, {"ok": True, "archived": False})
    assert _acc()["archived"] == "" and len(_log("unarchive")) == 1


def test_the_page_gets_the_accounts_own_location_note(crm_full):
    """getDonorProfile borrows a contact's note when the account has none. The box must not show a
    borrowed one, or leaving it would look like the account's own."""
    webdb.update_fields("contacts", "contact_id", crm_full.contact_id, {"location_note": "Contact's own place"})
    webdb.update_fields("accounts", "account_id", crm_full.account_id, {"location_note": "", "domain": "example.org"})
    p = server.getDonorFull(crm_full.user, crm_full.account_id)
    assert p["own"]["location_note"] == "" and p["own"]["domain"] == "example.org"
    assert set(p["own"]) == set(account_edit.TEXT)
