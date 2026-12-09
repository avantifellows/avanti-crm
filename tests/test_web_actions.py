"""End-to-end tests for every write/read action the web app can trigger.

Reproduces the live bug (changelog table missing the field/old/new columns ->
"OperationalError: table changelog has no column named field" on dismiss) by
seeding a temp DB with the OLD changelog schema, then verifies ensure_schema's
migration fixes it and that all RPC actions work and log correctly.
"""
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Point webdb at a throwaway DB *before* importing it (DB_PATH is read at import).
_TMP = tempfile.mkdtemp(prefix="crm_test_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
import server  # noqa: E402

USER = "asha@example.org"


def _old_schema_db():
    """Recreate the DB with the *pre-migration* changelog schema + a legacy row.

    Reads webdb.DB_PATH at call time, not our env var: conftest gives each test module its
    own DB, and the migration/reads must hit the same file webdb is writing."""
    DB = webdb.DB_PATH
    for suffix in ("", "-wal", "-shm"):
        p = DB + suffix
        if os.path.exists(p):
            os.remove(p)
    c = sqlite3.connect(DB)
    # OLD schema: ts/table_name/row_id/action/detail/user — no field/old/new.
    c.execute('CREATE TABLE changelog (ts TEXT, table_name TEXT, row_id TEXT, '
              'action TEXT, detail TEXT, "user" TEXT)')
    c.execute('INSERT INTO changelog VALUES (?,?,?,?,?,?)',
              ("2024-01-01 00:00", "todos", "T-legacy", "dismiss", "legacy detail", USER))
    c.commit()
    c.close()


@pytest.fixture(autouse=True)
def db():
    _old_schema_db()
    webdb.ensure_schema()  # migrates changelog + creates the rest
    webdb.insert("team", {"initials": "AK", "name": "Alex Sample", "email": USER,
                          "other_emails": "", "discord_id": ""})
    yield


def _changelog():
    return webdb.rows("changelog")


# --- the regression: changelog migration --------------------------------------
def test_changelog_migrated_in_place():
    cols = {r[1] for r in sqlite3.connect(webdb.DB_PATH).execute('PRAGMA table_info("changelog")').fetchall()}
    assert {"field", "old", "new"} <= cols  # added columns
    # legacy row preserved (non-destructive ALTER)
    legacy = [r for r in _changelog() if r["row_id"] == "T-legacy"]
    assert legacy and legacy[0]["detail"] == "legacy detail"
    # log_change now works instead of raising OperationalError
    webdb.log_change("accounts", "ACC-x", "edit", USER, [{"field": "type", "old": "a", "new": "b"}])
    assert any(r["field"] == "type" and r["new"] == "b" for r in _changelog())


# --- saveRecord: add + edit for each canonical table --------------------------
def test_save_account_add_and_edit():
    res = server.saveRecord(USER, {"table": "Accounts", "values": {
        "account_name": "Test Co", "type": "Corporate", "domain": "test.com"}})
    assert res["ok"] and res["id"].startswith("ACC")
    row = webdb.one("accounts", "account_id", res["id"])
    assert row["account_name"] == "Test Co" and row["created_by"] == USER
    assert any(r["action"] == "add" and r["new"] == "Test Co" for r in _changelog())

    res2 = server.saveRecord(USER, {"table": "Accounts", "rowNum": res["id"],
                                    "values": {"account_name": "Test Co 2", "type": "Corporate"}})
    assert res2["ok"]
    assert webdb.one("accounts", "account_id", res["id"])["account_name"] == "Test Co 2"
    edits = [r for r in _changelog() if r["action"] == "edit" and r["field"] == "account_name"]
    assert edits and edits[0]["old"] == "Test Co" and edits[0]["new"] == "Test Co 2"


def test_save_grant_add_and_edit():
    res = server.saveRecord(USER, {"table": "Grants", "values": {
        "account": "Test Co", "grant_name": "GenEd FY27", "status": "Sent",
        "grant_code": "TCO-ORG", "fy27_amount": "1000000", "currency": "INR"}})
    assert res["ok"] and res["id"].startswith("GR")
    assert webdb.one("grants", "grant_id", res["id"])["grant_name"] == "GenEd FY27"
    # Approved is gated on having a donor budget — flexible grants included, since 16 Sep
    # 2026. A budget line under the grant's code is what satisfies it.
    import sqlite3
    _c = sqlite3.connect(webdb.DB_PATH)
    _c.execute("CREATE TABLE IF NOT EXISTS budget_lines (grant_code TEXT, donor_name TEXT)")
    _c.execute("INSERT INTO budget_lines VALUES ('TCO-ORG','D')")
    _c.commit(); _c.close()
    res2 = server.saveRecord(USER, {"table": "Grants", "rowNum": res["id"],
                                    "values": {"grant_name": "GenEd FY27", "status": "Approved"}})
    assert res2["ok"]
    assert webdb.one("grants", "grant_id", res["id"])["status"] == "Approved"


def test_save_contact_add_and_edit():
    res = server.saveRecord(USER, {"table": "Contacts", "values": {
        "account": "Test Co", "full_name": "Jane Doe", "primary_email": "jane@test.example.com",
        "job_title": "CSR Head"}})
    assert res["ok"] and res["id"].startswith("C")
    assert webdb.one("contacts", "contact_id", res["id"])["full_name"] == "Jane Doe"
    res2 = server.saveRecord(USER, {"table": "Contacts", "rowNum": res["id"],
                                    "values": {"full_name": "Jane Doe", "job_title": "CSR Lead"}})
    assert res2["ok"]
    assert webdb.one("contacts", "contact_id", res["id"])["job_title"] == "CSR Lead"


def test_save_task_add_and_edit():
    res = server.saveRecord(USER, {"table": "Tasks", "values": {
        "title": "Call donor", "assignee": "AK", "deadline": "2026-06-01"}})
    assert res["ok"] and res["id"].startswith("TASK")
    row = webdb.one("tasks", "task_id", res["id"])
    assert row["title"] == "Call donor" and row["status"] == "Open"  # auto-defaults Open


def test_create_task_helper():
    res = server.createTask(USER, {"title": "Send proposal", "assignee": "AK"})
    assert res["ok"] and webdb.one("tasks", "task_id", res["id"])["title"] == "Send proposal"


# --- setTaskStatus ------------------------------------------------------------
def test_set_task_status():
    tid = server.createTask(USER, {"title": "x", "assignee": "AK"})["id"]
    assert server.setTaskStatus(USER, tid, "Done")["ok"]
    assert webdb.one("tasks", "task_id", tid)["status"] == "Done"
    assert any(r["row_id"] == tid and r["action"] == "status" for r in _changelog())


# --- addNote (donor + contact) ------------------------------------------------
def test_add_donor_note():
    aid = server.saveRecord(USER, {"table": "Accounts", "values": {"account_name": "NoteCo"}})["id"]
    assert server.addNote(USER, "Donor_Profile", "account_id", aid, "met at gala")["ok"]
    assert webdb.rows("donor_notes", '"account_id"=?', (aid,))[0]["note"] == "met at gala"


def test_add_contact_note():
    cid = server.saveRecord(USER, {"table": "Contacts", "values": {"full_name": "X"}})["id"]
    assert server.addNote(USER, "Contact_Profile", "contact_id", cid, "warm intro")["ok"]
    assert webdb.rows("contact_notes", '"contact_id"=?', (cid,))[0]["note"] == "warm intro"


def test_add_note_empty_rejected():
    with pytest.raises(ValueError):
        server.addNote(USER, "Donor_Profile", "account_id", "ACC-1", "   ")


# --- addInstruction -----------------------------------------------------------
def test_add_instruction():
    res = server.addInstruction(USER, "Every morning summarise overdue grants")
    assert res["ok"] and res["id"].startswith("INS")
    ins = webdb.one("instructions", "instruction_id", res["id"])
    assert ins["status"] == "pending" and ins["user"] == USER


# --- getChangelog -------------------------------------------------------------
def test_get_changelog_sorted_desc():
    server.saveRecord(USER, {"table": "Accounts", "values": {"account_name": "A"}})
    log = server.getChangelog(USER)
    assert isinstance(log, list) and log
    ts = [r.get("ts", "") for r in log]
    assert ts == sorted(ts, reverse=True)


# --- getFormConfig (add + edit prefill) ---------------------------------------
def test_get_form_config_add():
    cfg = server.getFormConfig(USER, "Accounts")
    names = {f["name"] for f in cfg["fields"]}
    assert "account_name" in names
    assert all(f["value"] == "" for f in cfg["fields"])  # blank add form
    # team ref pulls active members as {value: initials, label: name} options
    poc = next(f for f in cfg["fields"] if f["name"] == "fr_poc")
    assert "AK" in {o["value"] for o in poc["options"]}


def test_get_form_config_edit_prefills():
    aid = server.saveRecord(USER, {"table": "Accounts", "values": {
        "account_name": "Prefill Co", "type": "Foundation"}})["id"]
    cfg = server.getFormConfig(USER, "Accounts", aid)
    vals = {f["name"]: f["value"] for f in cfg["fields"]}
    assert vals["account_name"] == "Prefill Co" and vals["type"] == "Foundation"


def test_get_form_config_unknown_table():
    with pytest.raises(ValueError):
        server.getFormConfig(USER, "Bogus")


# --- account discord_channel (new editable field) -----------------------------
def test_save_account_discord_channel():
    res = server.saveRecord(USER, {"table": "Accounts", "values": {
        "account_name": "DiscordCo", "discord_channel": "#discordco"}})
    assert webdb.one("accounts", "account_id", res["id"])["discord_channel"] == "#discordco"
    cfg = server.getFormConfig(USER, "Accounts", res["id"])
    assert "discord_channel" in {f["name"] for f in cfg["fields"]}


# --- needs-attention owner (mapped from the account) --------------------------
def test_get_todos_annotates_owner():
    server.saveRecord(USER, {"table": "Accounts", "values": {"account_name": "OwnerCo", "fr_poc": "AK"}})
    server.saveRecord(USER, {"table": "Tasks", "values": {
        "title": "Follow up", "account": "OwnerCo", "assignee": "AK"}})
    res = server.getTodos(USER)
    assert any(t.get("owner") == "AK" for t in res["items"])


def test_inline_edit_registries_present_and_apply():
    # Regression: a cleanup once deleted the _INLINE_EDIT / _BULK_FIELDS dicts that sit
    # between two functions, leaving setInlineField/bulkSetInlineField with a NameError at
    # call time (tests passed because none exercised them). Lock both down.
    assert server._INLINE_EDIT.get("grant") and server._INLINE_EDIT.get("account")
    assert server._BULK_FIELDS
    aid = server.saveRecord(USER, {"table": "Accounts", "values": {"account_name": "InlineCo"}})["id"]
    res = server.setInlineField(USER, "account", aid, "priority", "H")
    assert res["ok"] and res["value"] == "H"
    assert webdb.one("accounts", "account_id", aid)["priority"] == "H"
