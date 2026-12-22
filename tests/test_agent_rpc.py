"""agent_rpc: the Avanti connector's bridge to the CRM's own RPCs (/api/agent/*).

Auth is tested here, never on staging: staging runs login-free as an owner-admin, so every negative
case would "pass" there for the wrong reason (WRITE-ACCESS-PLAN.md, build order)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import agent_rpc  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402

from tests.conftest import USER as ME  # noqa: E402
VIEWER = "viewer@avantifellows.org"
OTHER = "editor@avantifellows.org"
TOKEN = "t0ken"
_REAL_LOOPBACK = agent_rpc._loopback
HDR = {"Authorization": f"Bearer {TOKEN}", "X-Acting-User": ME}


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setenv("AVANTI_AGENT_TOKEN", TOKEN)
    monkeypatch.setattr(agent_rpc, "_loopback", lambda req: True)   # TestClient's peer is "testclient"
    webdb.ensure_schema()
    with webdb._conn() as c:
        for tid, ini, email, role, aw in (("TM-1", "AS", ME, "admin", "1"), ("TM-2", "VW", VIEWER, "viewer", "1"),
                                          ("TM-3", "ED", OTHER, "editor", "")):
            c.execute("INSERT INTO team (team_id, initials, name, email, role, active, agent_write) "
                      "VALUES (?,?,?,?,?,'1',?)", (tid, ini, ini, email, role, aw))
        c.execute("INSERT INTO events (event_id, name) VALUES ('EV-T', 'Bay evening')")
        c.execute("INSERT INTO accounts (account_id, account_name, priority) VALUES ('ACC-T', 'Test Foundation', '')")
    return p


def _call(method, *args, headers=HDR):
    return TestClient(server.app).post("/api/agent/rpc", json={"method": method, "args": list(args)},
                                       headers=headers)


def _contact(**vals):
    return server.saveRecord(ME, {"table": "Contacts", "values": {"full_name": "Asha Guest", **vals}})["id"]


def _log(table):
    with webdb._conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT user, field, old, new, source FROM changelog WHERE table_name=? ORDER BY rowid", (table,))]


# --- gates -------------------------------------------------------------------------------------
def test_refuses_without_token_loopback_or_agent_write(db, monkeypatch):
    assert _call("listEvents", headers={"X-Acting-User": ME}).status_code == 403
    assert _call("listEvents", headers={**HDR, "Authorization": "Bearer wrong"}).status_code == 403
    for who in ("", "unknown", OTHER, "stranger@avantifellows.org"):   # OTHER: editor without agent_write
        r = _call("listEvents", headers={**HDR, "X-Acting-User": who})
        assert r.status_code == 403, who
    assert "Team page" in _call("listEvents", headers={**HDR, "X-Acting-User": OTHER}).json()["error"]
    monkeypatch.setattr(agent_rpc, "_loopback", lambda req: False)
    assert _call("listEvents").status_code == 403


def test_loopback_check_reads_the_peer():
    class R:
        def __init__(self, host): self.client, self.headers = type("C", (), {"host": host})(), {}
    assert _REAL_LOOPBACK(R("127.0.0.1")) and _REAL_LOOPBACK(R("::1"))
    assert not _REAL_LOOPBACK(R("198.51.100.7"))          # Cloudflare / the internet
    assert not _REAL_LOOPBACK(type("N", (), {"client": None})())


def test_break_glass_admin_gets_no_bypass(db):
    with webdb._conn() as c:
        c.execute("UPDATE team SET agent_write='' WHERE email=?", (ME,))
    assert server._is_bootstrap_admin(ME)
    assert _call("listEvents").status_code == 403


def test_prod_with_no_token_fails_closed(db, monkeypatch):
    monkeypatch.delenv("AVANTI_AGENT_TOKEN")
    monkeypatch.setenv("AVANTI_ENV", "production")
    assert _call("listEvents", headers={"X-Acting-User": ME}).status_code == 403


def _fr():
    """OTHER becomes a fundraising editor with "Can edit from Claude": the editor tier."""
    with webdb._conn() as c:
        c.execute("UPDATE team SET agent_write='1' WHERE email=?", (OTHER,))
    return {**HDR, "X-Acting-User": OTHER}


def test_every_rpc_is_a_read_in_a_group_or_never(db):
    """An RPC that is not a plain read and sits in no group is a hole: someone added an RPC and nobody
    decided whether a chat may call it. Put it in a group in agent_permissions.py (or NEVER)."""
    import agent_permissions as ap
    grouped = set(ap.GROUP_OF)
    reads = {n for n in server.RPC if n in agent_rpc.ALLOW_READS
             or (n in server._READ_OK and n not in agent_rpc.DENY_READS)}
    unclassified = set(server.RPC) - reads - grouped - ap.NEVER
    assert not unclassified, f"put in a group in agent_permissions.py: {sorted(unclassified)}"
    seen = {}
    for g, (_, _, _, ms) in ap.GROUPS.items():
        for m in ms:
            assert m not in seen, f"{m} is in {seen[m]} and {g}"
            seen[m] = g
    assert not (grouped & ap.NEVER)
    assert not ((grouped | ap.NEVER) - set(server.RPC)), "names that are not RPCs (renamed or removed?)"


def test_default_grid_is_what_the_owner_asked_for(db):
    """8 Dec 2026: FR may WhatsApp anyone, tag money, do receipts, clean up and send; imports and
    adjustments are finance + admin; AI-heavy jobs and admin settings stay with admins."""
    import agent_permissions as ap
    g = ap.grid()
    on = {k: {t for t, v in row.items() if v} for k, row in g.items()}
    assert on == {"whatsapp": {"editor", "admin"}, "edits": {"editor", "admin"}, "more_edits": {"editor", "admin"}, "contact_photos": {"editor", "admin"},
                  "grant_money": {"editor", "finance", "admin"}, "bank_tagging": {"editor", "finance", "admin"},
                  "receipts": {"editor", "finance", "admin"}, "money_admin": {"finance", "admin"},
                  "cleanup": {"editor", "admin"}, "outbound": {"editor", "admin"},
                  "ai_jobs": {"admin"}, "admin_settings": {"admin"}}


def test_tiers_come_from_the_team_row():
    t = agent_rpc.tier_of
    assert t({"role": "admin", "agent_write": "1"}) == "admin"
    assert t({"role": "editor", "agent_write": "1"}) == t({"role": "", "agent_write": "1"}) == "editor"
    assert t({"role": "finance", "agent_write": ""}) == "finance"
    assert t({"role": "viewer", "agent_write": "1"}) == "" and t({"role": "admin", "agent_write": ""}) == ""


def test_fr_can_tag_receipt_clean_and_send_but_not_import_or_ai(db, monkeypatch):
    fr = _fr()
    seen = []
    for m in ("mapDonation", "sendReceipt", "mergeAccount", "sendCalendarInvite", "importChaseCSV",
              "assistantChat"):
        monkeypatch.setitem(server.RPC, m, lambda user, *a, _m=m: seen.append((_m, user)) or {"ok": True})
    for m in ("mapDonation", "sendReceipt", "mergeAccount", "sendCalendarInvite"):
        r = _call(m, "x", headers=fr)
        assert r.status_code == 200, (m, r.json())
    assert seen == [(m, OTHER) for m in ("mapDonation", "sendReceipt", "mergeAccount", "sendCalendarInvite")]
    for m in ("importChaseCSV", "assistantChat", "refreshMoneyFeeds", "addDepositAdjustment"):
        r = _call(m, headers=fr)
        assert r.status_code == 403 and "Claude permissions" in r.json()["error"], m
    assert [m for m, _ in seen if m in ("importChaseCSV", "assistantChat")] == []


def test_admin_gets_everything_but_never(db, monkeypatch):
    seen = []
    for m in ("assistantChat", "importChaseCSV", "mergeAccount"):
        monkeypatch.setitem(server.RPC, m, lambda user, *a, _m=m: seen.append(_m) or {"ok": True})
    for m in ("assistantChat", "importChaseCSV", "mergeAccount"):
        assert _call(m, "x").status_code == 200, m
    assert seen == ["assistantChat", "importChaseCSV", "mergeAccount"]
    for m in sorted(agent_rpc.NEVER & set(server.RPC)):
        r = _call(m)
        assert r.status_code == 403 and "admins included" in r.json()["error"], m


def test_viewer_and_refusals(db):
    viewer = {**HDR, "X-Acting-User": VIEWER}
    assert _call("listEvents", headers=viewer).status_code == 200            # reads: website perms
    for m in ("agentAddNote", "mapDonation", "agentWhatsappLinks"):           # a viewer has no tier
        r = _call(m, "x", headers=viewer)
        assert r.status_code == 403 and "role" in r.json()["error"], m
    for m in ("saveTeamMember", "setAgentPermission", "searchPrivateContacts", "getContactPhone"):
        assert _call(m).status_code == 403, m


def test_grid_change_takes_effect_and_is_logged(db, monkeypatch):
    fr = _fr()
    monkeypatch.setitem(server.RPC, "mergeAccount", lambda user, *a: {"ok": True})
    assert _call("mergeAccount", "A", headers=fr).status_code == 200
    assert server.RPC["setAgentPermission"](ME, "cleanup", "editor", False) == {
        "ok": True, "group": "cleanup", "tier": "editor", "allowed": False}
    r = _call("mergeAccount", "A", headers=fr)
    assert r.status_code == 403 and "Clean-up" in r.json()["error"]
    assert _log("agent_permissions") == [{"user": ME, "field": "allowed", "old": "1", "new": "", "source": "web"}]
    server.RPC["setAgentPermission"](ME, "cleanup", "editor", "1")
    assert _call("mergeAccount", "A", headers=fr).status_code == 200


def test_only_admins_see_or_change_the_grid(db):
    with pytest.raises(PermissionError):
        server.RPC["setAgentPermission"](OTHER, "cleanup", "editor", False)
    with pytest.raises(PermissionError):
        server.RPC["getAgentPermissions"](OTHER)
    with pytest.raises(ValueError):
        server.RPC["setAgentPermission"](ME, "everything", "editor", True)
    _fr()
    d = server.RPC["getAgentPermissions"](ME)
    assert [t["members"] for t in d["tiers"]] == [["ED"], [], ["AS"]]
    assert [x["label"] for x in d["locked"]] == ["Reading", "Never"]
    assert "setAgentPermission" in d["locked"][1]["methods"]
    assert _call("setAgentPermission", "cleanup", "editor", False).status_code == 403   # never from a chat


# --- the three trip edits ---------------------------------------------------------------------
def test_rsvp_logged_under_the_person_as_agent(db):
    cid = _contact()
    r = _call("setEventAttendance", "EV-T", cid, "rsvped")
    assert r.status_code == 200 and r.json()["result"]["status"] == "rsvped"
    assert _log("event_attendance")[-1] == {"user": ME, "field": "status", "old": "", "new": "rsvped",
                                            "source": "agent"}


def test_note_appends_and_skips_a_retry(db, monkeypatch):
    cid = _contact()
    assert _call("agentAddNote", cid, "Met at the Bay evening").json()["result"] == {"ok": True}
    assert _call("agentAddNote", cid, "Met at the Bay evening").json()["result"]["duplicate"] is True
    assert _call("agentAddNote", "ACC-T", "Wants the FY27 proposal").status_code == 200
    with webdb._conn() as c:
        assert c.execute("SELECT COUNT(*) FROM contact_notes WHERE contact_id=?", (cid,)).fetchone()[0] == 1
        assert c.execute("SELECT user FROM donor_notes WHERE account_id='ACC-T'").fetchone()[0] == ME
    assert _call("agentAddNote", "C-NOPE", "x").json()["error"] == "no account or contact C-NOPE"


def test_note_on_an_account_whose_id_is_not_acc(db):
    """AF USA accounts carry USA-… ids; a note on one must land on the account, and its
    author must be able to delete it again (both used to treat the id as a contact)."""
    with webdb._conn() as c:
        c.execute("INSERT INTO accounts (account_id, account_name, priority) VALUES ('USA-EXAMPLE', 'Example Fund US', '')")
    assert _call("agentAddNote", "USA-EXAMPLE", "Declined for 2027").json()["result"] == {"ok": True}
    with webdb._conn() as c:
        ts = c.execute("SELECT ts FROM donor_notes WHERE account_id='USA-EXAMPLE'").fetchone()[0]
        assert c.execute("SELECT COUNT(*) FROM contact_notes WHERE contact_id='USA-EXAMPLE'").fetchone()[0] == 0
    assert _call("agentDeleteNote", "USA-EXAMPLE", ts, True).json()["result"]["ok"]


def test_next_steps_preview_then_confirm_replaces(db):
    prev = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "Send the proposal"}).json()["result"]
    assert prev["preview"] and prev["diff"] == [{"field": "next_steps", "old": "", "new": "Send the proposal"}]
    assert webdb.one("accounts", "account_id", "ACC-T")["next_steps"] in (None, "")   # preview wrote nothing
    ok = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "Send the proposal"}, True, prev["if_unchanged"])
    assert ok.json()["result"]["ok"]
    prev2 = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "Call after Diwali"}).json()["result"]
    _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "Call after Diwali"}, True, prev2["if_unchanged"])
    assert webdb.one("accounts", "account_id", "ACC-T")["next_steps"] == "Call after Diwali"
    assert [r["new"] for r in _log("accounts")] == ["Send the proposal", "Call after Diwali"]


# --- agentPatch rules -------------------------------------------------------------------------
def test_patch_writes_only_sent_fields_even_beside_stale_enums(db):
    """The reason agentPatch is not a saveRecord re-submit: a row holding a value the enum no longer
    allows (143 tasks with status 'open' on prod) must still take an edit to another field."""
    cid = _contact(job_title="CFO", linkedin="https://linkedin.com/in/asha")
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET priority='Legacy-Value' WHERE contact_id=?", (cid,))
    p = _call("agentPatch", "Contacts", cid, {"job_title": "CEO"}).json()["result"]
    r = _call("agentPatch", "Contacts", cid, {"job_title": "CEO"}, True, p["if_unchanged"])
    assert r.status_code == 200, r.text
    row = webdb.one("contacts", "contact_id", cid)
    assert (row["job_title"], row["linkedin"], row["priority"], row["full_name"]) == \
        ("CEO", "https://linkedin.com/in/asha", "Legacy-Value", "Asha Guest")


def test_patch_refuses_stale_fingerprint(db):
    p = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "A"}).json()["result"]
    with webdb._conn() as c:
        c.execute("UPDATE accounts SET next_steps='someone else' WHERE account_id='ACC-T'")
    r = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "A"}, True, p["if_unchanged"])
    assert r.status_code == 400 and "preview again" in r.json()["error"]
    assert webdb.one("accounts", "account_id", "ACC-T")["next_steps"] == "someone else"


def test_patch_refuses_fields_outside_the_allowlist_and_bad_enums(db):
    for t, f in (("Accounts", "archived"), ("Accounts", "kb_status"), ("Grants", "review_status")):
        r = _call("agentPatch", t, "X", {f: "1"})
        assert r.status_code == 400 and "not editable" in r.json()["error"], f
    r = _call("agentPatch", "Accounts", "ACC-T", {"priority": "Whenever"})
    assert r.status_code == 400 and "invalid priority" in r.json()["error"]
    r = _call("agentPatch", "Accounts", "ACC-T", {"fr_poc": "Nobody Atall"})
    assert r.status_code == 400 and "no team member" in r.json()["error"]


def test_saverecord_is_create_only_with_an_allowlist(db):
    cid = _contact()
    r = _call("saveRecord", {"table": "Contacts", "id": cid, "values": {"job_title": "CEO"}})
    assert r.status_code == 400 and "agentPatch" in r.json()["error"]
    r = _call("saveRecord", {"table": "Institutions", "values": {"legal_name": "x"}})
    assert r.status_code == 400 and "can create" in r.json()["error"]
    r = _call("saveRecord", {"table": "Accounts", "values": {"account_name": "New Co", "summary": "x"}})
    assert r.status_code == 400 and "summary" in r.json()["error"]
    r = _call("saveRecord", {"table": "Contacts", "values": {"full_name": "New Person", "job_title": "CTO"}})
    assert r.status_code == 200 and r.json()["result"]["id"]
    r = _call("saveRecord", {"table": "Tasks", "values": {"title": "Call back", "assignee": "AS"}})
    assert r.status_code == 200, r.text
    with webdb._conn() as c:
        assert c.execute("SELECT assignee FROM tasks WHERE title='Call back'").fetchone()[0] == "TM-1"


def test_args_must_be_a_list_and_false_strings_stay_off(db):
    r = TestClient(server.app).post("/api/agent/rpc", json={"method": "listEvents", "args": "ACC-T"}, headers=HDR)
    assert r.status_code == 400
    assert _call("setArchived", "Accounts", "ACC-T", "false").status_code == 200
    assert (webdb.one("accounts", "account_id", "ACC-T")["archived"] or "") == ""
    assert _call("setArchived", "Accounts", "ACC-T", True).status_code == 200
    assert webdb.one("accounts", "account_id", "ACC-T")["archived"] == "1"


def test_confirm_cannot_swap_the_previewed_value(db):
    p = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "A"}).json()["result"]
    r = _call("agentPatch", "Accounts", "ACC-T", {"next_steps": "B"}, True, p["if_unchanged"])
    assert r.status_code == 400 and (webdb.one("accounts", "account_id", "ACC-T")["next_steps"] or "") == ""


def test_unmatched_place_is_parked_in_location_note(db):
    p = _call("agentPatch", "Accounts", "ACC-T", {"geoname_id": "Zzyzx Nowhereville"}).json()["result"]
    assert {"field": "location_note", "old": "", "new": "Zzyzx Nowhereville"} in p["diff"]


def test_staging_without_a_token_is_refused(db, monkeypatch):
    monkeypatch.delenv("AVANTI_AGENT_TOKEN")
    monkeypatch.setenv("AVANTI_ENV", "staging")
    # 503 from the gate (no sign-in configured, test_staging.py); the route itself refuses too.
    assert _call("listEvents", headers={"X-Acting-User": ME}).status_code == 503
    assert agent_rpc.token_ok(None, False) is False
    monkeypatch.setenv("AVANTI_ENV", "local")
    assert _call("listEvents", headers={"X-Acting-User": ME}).status_code == 200


def test_reads_that_write_or_leak_are_refused(db):
    _fr()
    for m in ("assistantChat", "helpChat"):           # AI: admins only
        assert _call(m, headers={**HDR, "X-Acting-User": OTHER}).status_code == 403, m
    assert _call("searchPrivateContacts").status_code == 403           # never, admins included
    assert {m for m in agent_rpc.DENY_READS if m not in agent_rpc.NEVER} <= set(
        __import__("agent_permissions").GROUP_OF)                      # each is gated by its group instead


def test_note_dedupe_is_a_one_day_window(db):
    cid = _contact()
    with webdb._conn() as c:
        c.execute("INSERT INTO contact_notes (contact_id, ts, user, note) VALUES (?, '2026-01-01T00:00:00+00:00', ?, ?)",
                  (cid, ME, "Left voicemail"))
    assert _call("agentAddNote", cid, "Left voicemail").json()["result"] == {"ok": True}


def test_log_change_on_an_unmigrated_db(tmp_path, monkeypatch):
    import sqlite3
    p = str(tmp_path / "old.sqlite")
    with sqlite3.connect(p) as c:
        c.execute('CREATE TABLE changelog (ts TEXT, "user" TEXT, table_name TEXT, row_id TEXT, action TEXT, '
                  'field TEXT, old TEXT, new TEXT)')
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    webdb.log_change("accounts", "ACC-1", "edit", ME, [{"field": "x", "old": "", "new": "y"}])
    with sqlite3.connect(p) as c:
        assert c.execute("SELECT COUNT(*) FROM changelog").fetchone()[0] == 1


def test_website_edits_stay_source_web(db):
    server.setInlineField(ME, "account", "ACC-T", "priority", "")
    assert all(r["source"] == "web" for r in _log("accounts"))


def test_methods_lists_only_what_is_callable(db):
    d = TestClient(server.app).get("/api/agent/methods", headers=HDR).json()
    ms = {m["method"]: m for m in d["methods"]}
    assert d["you"] == ME and d["editor"] is True
    assert ms["setEventAttendance"]["args"] == ["event_id", "contact_id", "status"]
    assert ms["agentPatch"]["read"] is False and ms["listEvents"]["read"] is True
    fr = {m["method"] for m in TestClient(server.app).get("/api/agent/methods", headers=_fr()).json()["methods"]}
    assert {"mapDonation", "mergeAccount", "agentWhatsappLinks"} <= fr
    assert not {"importChaseCSV", "assistantChat", "saveTeamMember", "searchPrivateContacts"} & fr


def test_team_page_sets_and_keeps_the_flag(db):
    server.saveTeamMember(ME, {"orig_initials": "ED", "name": "ED", "email": OTHER, "role": "editor",
                               "agent_write": "1"})
    assert webdb.one("team", "team_id", "TM-3")["agent_write"] == "1"
    server.saveTeamMember(ME, {"orig_initials": "ED", "name": "ED", "email": OTHER, "role": "editor"})
    assert webdb.one("team", "team_id", "TM-3")["agent_write"] == "1"     # a payload without it keeps it
    assert next(m for m in server.getTeam(ME) if m["team_id"] == "TM-3")["agent_write"] == "1"
    assert {"field": "agent_write", "old": "", "new": "1", "user": ME} in [
        {k: r[k] for k in ("field", "old", "new", "user")} for r in webdb.rows("changelog", "table_name='team'")]


# --- partner, rename, delete-own-note, contact flags (29 Oct 2026: the connector could do none) ---
def test_set_partner_links_both_ways_and_clears(db):
    a, b = _contact(full_name="Rohan Sample"), _contact(full_name="Dev Sample")
    prev = _call("agentSetPartner", a, b).json()["result"]
    assert prev["preview"] and prev["partner"] == "Dev Sample"
    assert not (webdb.one("contacts", "contact_id", a)["partner_id"] or "")      # preview wrote nothing
    assert _call("agentSetPartner", a, b, True, prev["if_unchanged"]).json()["result"]["ok"]
    assert webdb.one("contacts", "contact_id", a)["partner_id"] == b
    assert webdb.one("contacts", "contact_id", b)["partner_id"] == a
    assert webdb.one("contacts", "contact_id", b)["partner"] == "Rohan Sample"
    assert "own partner" in _call("agentSetPartner", a, a).json()["error"]
    clear = _call("agentSetPartner", a, "").json()["result"]
    _call("agentSetPartner", a, "", True, clear["if_unchanged"])
    assert not (webdb.one("contacts", "contact_id", b)["partner_id"] or "")


def test_rename_carries_tasks_and_the_partners_copy(db):
    s = _contact(full_name="Kiran", account="Test Foundation")
    t = _contact(full_name="Meera Sample")
    p = _call("agentSetPartner", s, t).json()["result"]
    _call("agentSetPartner", s, t, True, p["if_unchanged"])
    with webdb._conn() as c:
        c.execute("INSERT INTO tasks (task_id, title, account, contact, assignee, status) "
                  "VALUES ('TASK-X', 'Follow up', 'Test Foundation', 'Kiran', 'TM-1', 'Open')")
        c.execute("INSERT INTO tasks (task_id, title, account, contact, assignee, status) "
                  "VALUES ('TASK-Y', 'Other Kiran', 'Elsewhere', 'Kiran', 'TM-1', 'Open')")
    prev = _call("agentRenameContact", s, "Kiran  Example").json()["result"]
    assert prev["new_name"] == "Kiran Example" and prev["tasks_carried"] == 1
    assert _call("agentRenameContact", s, "Kiran Example", True, prev["if_unchanged"]).json()["result"]["ok"]
    assert webdb.one("contacts", "contact_id", s)["full_name"] == "Kiran Example"
    assert webdb.one("tasks", "task_id", "TASK-X")["contact"] == "Kiran Example"
    assert webdb.one("tasks", "task_id", "TASK-Y")["contact"] == "Kiran"          # another account's Kiran
    assert webdb.one("contacts", "contact_id", t)["partner"] == "Kiran Example"


def test_delete_note_only_your_own(db):
    cid = _contact()
    _call("agentAddNote", cid, "Meant for Sam, not Joe")
    with webdb._conn() as c:
        ts = c.execute("SELECT ts FROM contact_notes WHERE contact_id=?", (cid,)).fetchone()[0]
        c.execute("INSERT INTO contact_notes (contact_id, ts, user, note) VALUES (?, '2026-01-01T00:00:00', ?, 'theirs')",
                  (cid, OTHER))
    assert _call("agentDeleteNote", cid, ts).json()["result"]["note"] == "Meant for Sam, not Joe"
    assert _call("agentDeleteNote", cid, ts, True).json()["result"]["ok"]
    assert "only its author" in _call("agentDeleteNote", cid, "2026-01-01T00:00:00", True).json()["error"]
    with webdb._conn() as c:
        assert [r[0] for r in c.execute("SELECT note FROM contact_notes WHERE contact_id=?", (cid,))] == ["theirs"]


def test_contact_flags_and_travel_are_patchable_and_validated(db):
    cid = _contact()
    patch = {"avanti_alum": "1", "collaborator": "1", "travels_to": "Delhi, Mumbai", "introduced_by": "Ravi"}
    prev = _call("agentPatch", "Contacts", cid, patch).json()["result"]
    assert _call("agentPatch", "Contacts", cid, patch, True, prev["if_unchanged"]).json()["result"]["ok"]
    row = webdb.one("contacts", "contact_id", cid)
    assert (row["avanti_alum"], row["collaborator"], row["travels_to"]) == ("1", "1", "Delhi, Mumbai")
    assert "invalid avanti_alum" in _call("agentPatch", "Contacts", cid, {"avanti_alum": "yes"}).json()["error"]
    created = _call("saveRecord", {"table": "Contacts", "values": {"full_name": "Noor Example", "collaborator": "1"}})
    assert webdb.one("contacts", "contact_id", created.json()["result"]["id"])["collaborator"] == "1"



def test_goes_by_is_on_the_form_inline_and_patchable(db):
    """goes_by is the name a message greets the contact by ("Shar" for Bina); blank means
    their first name. Every write path a person or an agent uses must reach it."""
    assert "goes_by" in [f["name"] for f in server.SCHEMA["Contacts"]["fields"]]
    cid = _contact(goes_by="Ash")                                       # the web form
    assert server.getContactProfile(ME, cid)["contact"]["goes_by"] == "Ash"
    server.setInlineField(ME, "contact", cid, "goes_by", "Asha-ji")      # the contact page
    assert webdb.one("contacts", "contact_id", cid)["goes_by"] == "Asha-ji"
    prev = _call("agentPatch", "Contacts", cid, {"goes_by": "Shar"}).json()["result"]   # the connector
    assert _call("agentPatch", "Contacts", cid, {"goes_by": "Shar"}, True, prev["if_unchanged"]).json()["result"]["ok"]
    assert webdb.one("contacts", "contact_id", cid)["goes_by"] == "Shar"
    created = _call("saveRecord", {"table": "Contacts", "values": {"full_name": "Mira Gill", "goes_by": "Mimi"}})
    assert webdb.one("contacts", "contact_id", created.json()["result"]["id"])["goes_by"] == "Mimi"
    assert webdb.one("contacts", "contact_id", _contact())["goes_by"] == ""   # SCHEMA default: blank string

def test_account_people_and_reach_notes_through_the_connector(db):
    """'These two are Example's champions': agentSetAccountPeople previews, then writes on confirm;
    reach_notes goes through agentPatch like any account field."""
    a, b = _contact(account="Test Foundation"), _contact(full_name="Ekta EA")   # b: not linked to the account
    want = [{"contact_id": a, "role": "champion"}, {"contact_id": b, "role": "ea", "note": "EA"}]
    prev = _call("agentSetAccountPeople", "ACC-T", want).json()["result"]
    assert prev["preview"] and [c["action"] for c in prev["changes"]] == ["add", "add"]
    assert len(prev["warnings"]) == 1 and "Ekta EA" in prev["warnings"][0]
    import account_people
    assert account_people.for_account("ACC-T") == []                     # preview wrote nothing
    stale = prev["if_unchanged"]
    done = _call("agentSetAccountPeople", "ACC-T", want, True, stale).json()["result"]
    assert done["ok"] and {(x["contact_id"], x["role"]) for x in done["people"]} == {(a, "champion"), (b, "ea")}
    assert {r["source"] for r in _log("accounts") if r["field"].startswith("people:")} == {"agent"}
    # the same fingerprint cannot be replayed once the tags moved
    assert "preview again" in _call("agentSetAccountPeople", "ACC-T", want, True, stale).json()["error"]
    rm = [{"contact_id": b, "role": "ea", "remove": True}]
    p2 = _call("agentSetAccountPeople", "ACC-T", rm).json()["result"]
    _call("agentSetAccountPeople", "ACC-T", rm, True, p2["if_unchanged"])
    assert [x["contact_id"] for x in account_people.for_account("ACC-T")] == [a]
    assert "invalid role" in _call("agentSetAccountPeople", "ACC-T", [{"contact_id": a, "role": "boss"}]).json()["error"]
    two = [{"contact_id": a, "role": "lead"}, {"contact_id": b, "role": "lead"}]
    assert "at most one lead" in _call("agentSetAccountPeople", "ACC-T", two).json()["error"]
    p4 = _call("agentSetAccountPeople", "ACC-T", [{"contact_id": a, "role": "lead"}]).json()["result"]
    _call("agentSetAccountPeople", "ACC-T", [{"contact_id": a, "role": "lead"}], True, p4["if_unchanged"])
    p5 = _call("agentSetAccountPeople", "ACC-T", [{"contact_id": b, "role": "lead"}]).json()["result"]
    assert p5["changes"][0]["replaces_lead"] == [a]   # the preview says who loses it
    # free text
    p3 = _call("agentPatch", "Accounts", "ACC-T", {"reach_notes": "Go through Ekta"}).json()["result"]
    _call("agentPatch", "Accounts", "ACC-T", {"reach_notes": "Go through Ekta"}, True, p3["if_unchanged"])
    assert webdb.one("accounts", "account_id", "ACC-T")["reach_notes"] == "Go through Ekta"


# --- the finance role ---------------------------------------------------------------------------
FIN = "finance@avantifellows.org"


@pytest.fixture
def fin(db):
    with webdb._conn() as c:
        c.execute("INSERT INTO team (team_id, initials, name, email, role, active, agent_write) "
                  "VALUES ('TM-4','FN','FN',?,'finance','1','')", (FIN,))
    return {**HDR, "X-Acting-User": FIN}


def test_finance_tier_gets_money_and_receipts_only(db, fin, monkeypatch):
    seen = []
    monkeypatch.setitem(server.RPC, "setTxnStatus",
                        lambda user, did, status="": seen.append((user, server._is_editor(user))) or {"ok": True})
    r = _call("setTxnStatus", "DON-1", "done", headers=fin)
    assert r.status_code == 200, r.json()
    assert seen == [(FIN, True)]                                   # money RPC's own editor check passes
    assert not server._is_editor(FIN)                              # ...only for that call
    assert _call("agentAddNote", "ACC-T", "x", headers=fin).status_code == 403          # no general edits
    assert _call("mergeAccount", "A", "B", headers=fin).status_code == 403              # no clean-up
    assert _call("listEvents", headers=fin).status_code == 200                           # reads
    for m in ("sendReceipt", "importChaseCSV", "addDepositAdjustment"):                  # money + receipts
        assert agent_rpc.method_ok(server, m, {"tier": "finance"}), m
    assert _call("stripeFcStart", headers=fin).status_code == 403                        # never


def test_finance_elevation_is_bound_to_the_caller(db):
    tok = agent_rpc.FINANCE_CALL.set(FIN)
    try:
        assert agent_rpc.finance_call_for(FIN) and agent_rpc.finance_call_for(FIN.upper())
        assert not agent_rpc.finance_call_for(VIEWER) and not server._is_editor(VIEWER)
    finally:
        agent_rpc.FINANCE_CALL.reset(tok)
    assert not agent_rpc.finance_call_for("")


def test_methods_lists_money_for_finance_only(db, fin):
    c = TestClient(server.app)
    d = c.get("/api/agent/methods", headers=fin).json()
    names = {m["method"] for m in d["methods"]}
    assert d["finance"] and not d["editor"] and {"mapDonation", "importChaseCSV"} <= names and "agentPatch" not in names
    d = c.get("/api/agent/methods", headers=_fr()).json()
    names = {m["method"] for m in d["methods"]}
    assert not d["finance"] and d["editor"] and {"mapDonation", "agentPatch"} <= names
    assert "importChaseCSV" not in names


def test_finance_patches_grant_money_and_nothing_else(db, fin):
    with webdb._conn() as c:
        c.execute("INSERT INTO grants (grant_id, grant_name, account, entity, currency, fy27_amount) "
                  "VALUES ('G-T', 'Test grant', 'Test Foundation', 'AF India', 'INR', '100')")
    r = _call("agentPatchGrantMoney", "G-T", {"fy27_amount": "₹6,00,000"}, False, headers=fin).json()["result"]
    assert r["diff"] == [{"field": "fy27_amount", "old": "100", "new": "600000"}]
    r = _call("agentPatchGrantMoney", "G-T", {"fy27_amount": "₹6,00,000"}, True, r["if_unchanged"],
              r["money_confirmation"], headers=fin)
    assert r.status_code == 200 and webdb.one("grants", "grant_id", "G-T")["fy27_amount"] == "600000"
    assert _log("grants")[-1] == {"user": FIN, "field": "fy27_amount", "old": "100", "new": "600000",
                                  "source": "agent"}
    for bad in ({"fy27_amount": "six lakh"}, {"status": "Signed"}, {"entity": "Nowhere"}):
        assert _call("agentPatchGrantMoney", "G-T", bad, False, headers=fin).status_code == 400, bad
    assert _call("agentPatchGrantMoney", "G-T", {"fy27_amount": "1"}, False,
                 headers={**HDR, "X-Acting-User": VIEWER}).status_code == 403   # viewer: no tier
    assert _call("agentPatch", "Grants", "G-T", {"fy27_amount": "1"}, False, headers=fin).status_code == 403


# --- "almost anything" (12 Nov 2026): owners by any name, links, renames, the comms plan -------------
def _patched(table, rid, patch):
    p = _call("agentPatch", table, rid, patch)
    assert p.status_code == 200, p.text
    prev = p.json()["result"]   # money previews carry a phrase the confirm must echo (tested on its own below)
    r = _call("agentPatch", table, rid, patch, True, prev["if_unchanged"], prev.get("money_confirmation", ""))
    assert r.status_code == 200, r.text
    return r.json()["result"]


def _refused(table, rid, patch, why):
    r = _call("agentPatch", table, rid, patch)
    assert r.status_code == 400 and why in r.json()["error"], (patch, r.text)


@pytest.fixture
def people(db):
    with webdb._conn() as c:
        for tid, ini, name, email, other, active in (
                ("TM-5", "VG", "Asha Example", "asha@avantifellows.org", "asha@avantifellowsusa.org", "1"),
                ("TM-6", "VK", "Ravi Test", "ravi@avantifellows.org", "", "1"),
                ("TM-7", "VSH", "Asha Bose", "ashab@avantifellows.org", "", "1"),
                ("TM-8", "OL", "Old Leaver", "old@avantifellows.org", "", "")):
            c.execute("INSERT INTO team (team_id, initials, name, email, other_emails, role, active) "
                      "VALUES (?,?,?,?,?,'editor',?)", (tid, ini, name, email, other, active))
        c.execute("INSERT INTO grants (grant_id, grant_name, account, status) "
                  "VALUES ('G-T', 'Scholarships 2026', 'Test Foundation', 'Sent')")
        c.execute("INSERT INTO tasks (task_id, title, account, \"grant\", assignee, status) "
                  "VALUES ('TASK-T', 'Send report', 'Test Foundation', 'Scholarships 2026', 'TM-1', 'Open')")
        c.execute("INSERT INTO comms_engagements (engagement_id, account, account_id, title, status) "
                  "VALUES ('CE-T', 'Test Foundation', 'ACC-T', 'Field visit', 'Confirmed')")
        c.execute("INSERT INTO accounts (account_id, account_name) VALUES ('ACC-2', 'Other Trust')")


def test_owners_resolve_by_any_name_a_chat_has(db, people):
    cid = _contact()
    for table, rid, field in (("Accounts", "ACC-T", "fr_poc"), ("Contacts", cid, "owner"), ("Grants", "G-T", "ops_poc"),
                              ("Tasks", "TASK-T", "assignee"), ("CommsEngagements", "CE-T", "owner")):
        for given, tid in (("Ravi", "TM-6"), ("Asha Example", "TM-5"), ("asha@avantifellowsusa.org", "TM-5"),
                           ("RAVI@avantifellows.org", "TM-6"), ("vk", "TM-6"), ("TM-1", "TM-1")):
            _patched(table, rid, {field: given})
            assert webdb.one(server._TBL[table], server.SCHEMA[table]["key"], rid)[field] == tid, (field, given)
        _refused(table, rid, {field: "Asha"}, "Asha Example, Asha Bose")        # ambiguous first name
        _refused(table, rid, {field: "Old Leaver"}, "not an active team member")
        _refused(table, rid, {field: "Nobody"}, "no team member")


def test_account_rename_carries_every_link(db, people):
    cid = _contact(account="Test Foundation")
    r = _patched("Accounts", "ACC-T", {"account_name": "Test Foundation Trust"})
    assert r["links_carried"] == 4                                   # grant, task, contact, comms row
    assert webdb.one("grants", "grant_id", "G-T")["account"] == "Test Foundation Trust"
    assert webdb.one("tasks", "task_id", "TASK-T")["account"] == "Test Foundation Trust"
    assert webdb.one("contacts", "contact_id", cid)["account"] == "Test Foundation Trust"
    assert webdb.one("comms_engagements", "engagement_id", "CE-T")["account"] == "Test Foundation Trust"
    assert _log("accounts")[-1]["field"] == "refs" and _log("accounts")[-1]["source"] == "agent"
    _refused("Accounts", "ACC-T", {"account_name": "other trust"}, "already called")
    _refused("Accounts", "ACC-T", {"account_name": "A, B"}, "comma")
    _refused("Accounts", "ACC-T", {"account_name": ""}, "required")


def test_grant_rename_carries_its_tasks_and_grant_fields_validate(db, people):
    p = _call("agentPatch", "Grants", "G-T", {"grant_name": "Scholarships FY27"}).json()["result"]
    assert p["tasks_carried"] == 1
    _patched("Grants", "G-T", {"grant_name": "Scholarships FY27"})
    assert webdb.one("tasks", "task_id", "TASK-T")["grant"] == "Scholarships FY27"
    assert _log("tasks")[-1] == {"user": ME, "field": "grant", "old": "Scholarships 2026",
                                 "new": "Scholarships FY27", "source": "agent"}
    _refused("Grants", "G-T", {"grant_name": " "}, "required")
    _patched("Grants", "G-T", {"likelihood": "High", "comms_cadence": "Quarterly", "start_date": "2026-04-01",
                               "end_date": "2027-03-31", "mou_link": "https://drive/x", "period": "FY27",
                               "mou_summary": "Two cohorts", "rejection_reason": "", "comms_q2": "Visit post"})
    g = webdb.one("grants", "grant_id", "G-T")
    assert (g["likelihood"], g["comms_cadence"], g["start_date"], g["mou_link"], g["comms_q2"]) == \
        ("High", "Quarterly", "2026-04-01", "https://drive/x", "Visit post")
    _refused("Grants", "G-T", {"likelihood": "Certain"}, "invalid likelihood")
    _refused("Grants", "G-T", {"comms_cadence": "Weekly"}, "invalid comms_cadence")
    _refused("Grants", "G-T", {"decision_date": "next Friday"}, "YYYY-MM-DD")


def test_record_links_take_an_id_or_a_name(db, people):
    cid = _contact()
    _patched("Contacts", cid, {"account": "ACC-T, other trust", "organisation": "Acme Trust"})
    row = webdb.one("contacts", "contact_id", cid)
    assert (row["account"], row["organisation"]) == ("Test Foundation, Other Trust", "Acme Trust")
    _refused("Contacts", cid, {"account": "Test Foundation, Ghost Co"}, "no live account 'Ghost Co'")
    _patched("Tasks", "TASK-T", {"account": "Other Trust", "grant": "G-T", "contact": "asha guest",
                                 "deadline": "2026-12-01"})
    t = webdb.one("tasks", "task_id", "TASK-T")
    assert (t["account"], t["grant"], t["contact"], t["deadline"]) == \
        ("Other Trust", "Scholarships 2026", "Asha Guest", "2026-12-01")
    _refused("Tasks", "TASK-T", {"grant": "No Such Grant"}, "no live grant")
    _refused("Tasks", "TASK-T", {"contact": "C-NOPE"}, "no live contact")
    _refused("Tasks", "TASK-T", {"deadline": "Friday"}, "YYYY-MM-DD")
    _refused("Tasks", "TASK-T", {"assignee": ""}, "required")
    with webdb._conn() as c:
        c.execute("UPDATE accounts SET archived='1' WHERE account_id='ACC-2'")
    _refused("Tasks", "TASK-T", {"account": "Other Trust"}, "no live account")


def test_comms_rows_link_by_id_and_creates_still_resolve(db, people):
    _patched("CommsEngagements", "CE-T", {"account": "Other Trust", "grant": "Scholarships 2026"})
    ce = webdb.one("comms_engagements", "engagement_id", "CE-T")
    assert (ce["account"], ce["account_id"], ce["grant_id"]) == ("Other Trust", "ACC-2", "G-T")
    _patched("CommsEngagements", "CE-T", {"grant": ""})
    assert webdb.one("comms_engagements", "engagement_id", "CE-T")["grant_id"] == ""
    _refused("CommsEngagements", "CE-T", {"grant": "Ghost grant"}, "no live grant")
    r = _call("saveRecord", {"table": "CommsEngagements", "values": {"account": "ACC-T", "grant": "G-T",
                                                                     "title": "Results post", "owner": "Ravi"}})
    assert r.status_code == 200, r.text
    new = webdb.one("comms_engagements", "engagement_id", r.json()["result"]["id"])
    assert (new["account"], new["account_id"], new["grant_id"], new["owner"]) == \
        ("Test Foundation", "ACC-T", "G-T", "TM-6")


def test_creates_validate_links_and_names(db, people):
    r = _call("saveRecord", {"table": "Contacts", "values": {"full_name": "New Person", "account": "Ghost Co"}})
    assert r.status_code == 400 and "no live account" in r.json()["error"]
    r = _call("saveRecord", {"table": "Accounts", "values": {"account_name": "test foundation"}})
    assert r.status_code == 400 and "already called" in r.json()["error"]
    r = _call("saveRecord", {"table": "Tasks", "values": {"title": "Chase MoU", "assignee": "Asha Example",
                                                          "account": "ACC-T", "grant": "Scholarships 2026"}})
    assert r.status_code == 200, r.text
    t = webdb.one("tasks", "task_id", r.json()["result"]["id"])
    assert (t["assignee"], t["account"], t["grant"]) == ("TM-5", "Test Foundation", "Scholarships 2026")


def test_comms_plan_and_event_host(db, people):
    cid = _contact()
    _patched("Accounts", "ACC-T", {"comms_core_donor": "1", "comms_engagement": "TBD", "comms_poc": cid,
                                   "sm_handles": "https://linkedin.com/company/x"})
    a = webdb.one("accounts", "account_id", "ACC-T")
    assert (a["comms_core_donor"], a["comms_engagement"], a["comms_poc"]) == ("1", "TBD", cid)
    _refused("Accounts", "ACC-T", {"comms_core_donor": "yes"}, "invalid comms_core_donor")
    _refused("Accounts", "ACC-T", {"comms_engagement": "Huge"}, "invalid comms_engagement")
    _refused("Accounts", "ACC-T", {"comms_poc": "C-NOPE"}, "no live contact")
    _patched("Events", "EV-T", {"host": "Meera Sample"})
    assert webdb.one("events", "event_id", "EV-T")["host"] == "Meera Sample"


def test_money_through_agent_patch(db, people):
    """Opened 12 Nov 2026 for anyone with "Can edit from Claude": amounts, carry, books, code, cost
    centre, the grant's account, an account's type and FC/NFC, and grant creates."""
    with webdb._conn() as c:
        c.execute("UPDATE grants SET grant_code='TF-SCH', entity='AF India', currency='INR' WHERE grant_id='G-T'")
        c.execute("INSERT INTO grants (grant_id, grant_name, account, grant_code, archived) "
                  "VALUES ('G-OLD', 'Old', 'Test Foundation', 'TF-NEW', '1')")
        c.execute("INSERT INTO grants (grant_id, grant_name, account, grant_code) "
                  "VALUES ('G-LIVE', 'Live', 'Other Trust', 'OT-1')")
    _patched("Grants", "G-T", {"fy27_amount": "₹6,00,000", "fy26_carry": "1,500", "fy31_amount": "10",
                               "entity": "AF USA", "currency": "USD", "account": "ACC-2", "grant_code": "TF-NEW"})
    g = webdb.one("grants", "grant_id", "G-T")
    assert (g["fy27_amount"], g["fy26_carry"], g["fy31_amount"], g["entity"], g["currency"], g["account"],
            g["grant_code"]) == ("600000", "1500", "10", "AF USA", "USD", "Other Trust", "TF-NEW")
    assert webdb.one("grants", "grant_id", "G-OLD")["grant_code"] != "TF-NEW"     # archived dup parked
    _refused("Grants", "G-T", {"fy27_amount": "six lakh"}, "not a number")
    _refused("Grants", "G-T", {"entity": "AF UK"}, "invalid entity")
    _refused("Grants", "G-T", {"currency": "EUR"}, "invalid currency")
    _refused("Grants", "G-T", {"grant_code": "OT-1"}, "already used")
    _refused("Grants", "G-T", {"grant_code": ""}, "required")
    _refused("Grants", "G-T", {"account": "Ghost Co"}, "no live account")
    _patched("Accounts", "ACC-T", {"type": "Foundation", "fc_nfc": "FC"})
    a = webdb.one("accounts", "account_id", "ACC-T")
    assert (a["type"], a["fc_nfc"]) == ("Foundation", "FC")
    _refused("Accounts", "ACC-T", {"type": "Prospect"}, "invalid type")
    _refused("Accounts", "ACC-T", {"fc_nfc": "Maybe"}, "invalid fc_nfc")
    create = {"table": "Grants", "values": {"account": "Test Foundation", "grant_name": "FY28 renewal",
                                            "grant_code": "TF-28", "fy27_amount": "2,00,000",
                                            "entity": "AF India", "currency": "INR", "status": "Sent"}}
    r = _call("saveRecord", create)
    assert r.status_code == 409 and r.json()["money"], r.text     # a grant with money needs its own yes
    r = _call("saveRecord", {**create, "money_confirmation": r.json()["money_confirmation"]})
    assert r.status_code == 200, r.text
    new = webdb.one("grants", "grant_id", r.json()["result"]["id"])
    assert (new["fy27_amount"], new["grant_code"], new["account"]) == ("200000", "TF-28", "Test Foundation")
    r = _call("saveRecord", {"table": "Grants", "values": {"account": "Test Foundation", "grant_name": "Dup",
                                                           "grant_code": "TF-28"}})
    assert r.status_code == 400 and "already used" in r.json()["error"]
    assert _log("grants")[0]["source"] == "agent"


def test_grant_create_keeps_every_field_it_was_sent(db, people):
    """9 Dec 2026: a grant created from Claude with fy28_amount, dates and period came back
    {"ok": true} with all four blank, because saveRecord kept only the short create form's fields
    (fy26/fy27 money). The create must write what it was given, money confirmation and all."""
    create = {"table": "Grants", "values": {
        "account": "Test Foundation", "grant_name": "Durgapur CoE FY28 (renewal)", "grant_code": "TF-COE2",
        "status": "Sent", "entity": "AF India", "currency": "INR", "fy28_amount": "35,00,000",
        "fy28_carry": "1,000", "start_date": "2027-04-01", "end_date": "2028-03-31", "period": "FY28",
        "likelihood": "", "ops_poc": "TM-6", "notes": "renewal"}}
    r = _call("saveRecord", create)
    assert r.status_code == 409 and "fy28_amount (blank) -> 3500000 INR" in r.json()["money_confirmation"], r.text
    r = _call("saveRecord", {**create, "money_confirmation": r.json()["money_confirmation"]})
    assert r.status_code == 200, r.text
    gid = r.json()["result"]["id"]
    g = webdb.one("grants", "grant_id", gid)
    assert (g["fy28_amount"], g["fy28_carry"], g["start_date"], g["end_date"], g["period"], g["ops_poc"]) == \
        ("3500000", "1000", "2027-04-01", "2028-03-31", "FY28", "TM-6")
    with webdb._conn() as c:   # the add changelog records what was written, money included
        logged = {r[0]: r[1] for r in c.execute(
            "SELECT field, new FROM changelog WHERE table_name='grants' AND row_id=?", (gid,))}
    assert logged["fy28_amount"] == "3500000" and logged["start_date"] == "2027-04-01"


def test_save_record_refuses_rather_than_drops_a_field(db, people):
    """Errors must be loud: a key saveRecord will not write fails the whole call and names it."""
    with pytest.raises(server._apierrors.UserError, match="would not save bogus_col"):
        server.saveRecord(ME, {"table": "Grants", "values": {"account": "Test Foundation", "grant_name": "X",
                                                             "grant_code": "TF-X", "bogus_col": "1"}})
    with pytest.raises(server._apierrors.UserError, match="would not save start_date"):   # edit = form only
        server.saveRecord(ME, {"table": "Grants", "id": "G-T", "values": {"account": "Test Foundation",
                                                                          "grant_name": "S", "start_date": "2027-01-01"}})
    with pytest.raises(server._apierrors.UserError, match="would not save champion_override"):   # machine-set
        server.saveRecord(ME, {"table": "Contacts", "values": {"full_name": "Z", "champion_override": "1"}})
    with pytest.raises(server._apierrors.UserError, match="invalid value"):   # extras are enum-checked too
        server.saveRecord(ME, {"table": "Grants", "values": {"account": "Test Foundation", "grant_name": "Y",
                                                             "grant_code": "TF-Y", "likelihood": "Certain-ish"}})
    with webdb._conn() as c:
        assert not c.execute("SELECT 1 FROM grants WHERE grant_name IN ('X','Y')").fetchone()
    assert webdb.one("grants", "grant_id", "G-T")["grant_name"] == "Scholarships 2026"   # edit wrote nothing
    # The bridge says so too (400 with the reason), instead of ok-and-dropped.
    r = _call("saveRecord", {"table": "Accounts", "values": {"account_name": "New Co", "summary": "x"}})
    assert r.status_code == 400 and "summary" in r.json()["error"]


def test_every_connector_create_field_is_one_save_record_writes(db):
    """No drift: whatever the connector lets a create send, saveRecord must write (or this fails)."""
    import save_fields
    for table, extra in agent_rpc.CREATE_EXTRA.items():
        form = {f["name"] for f in server.SCHEMA[table]["fields"]}
        lost = (agent_rpc.FIELDS[table] | extra) - form - save_fields.create_extras(table)
        assert not lost, f"{table}: the connector accepts {sorted(lost)} on a create but saveRecord would not save them"


def test_money_needs_its_own_specific_confirmation(db, people):
    """12 Nov 2026: money edits must be confirmed specifically. The preview spells out every
    old -> new (with the currency), and confirm=True without that exact phrase writes nothing."""
    with webdb._conn() as c:
        c.execute("UPDATE grants SET currency='INR', fy27_amount='100' WHERE grant_id='G-T'")
    patch = {"fy27_amount": "₹6,00,000", "notes": "renewal agreed"}
    p = _call("agentPatch", "Grants", "G-T", patch).json()["result"]
    assert p["money"] is True and "specifically" in p["ask"]
    assert p["money_confirmation"] == "CONFIRM MONEY on grant Scholarships 2026 (G-T): fy27_amount 100 INR -> 600000 INR"
    for phrase in ("", "yes", p["money_confirmation"].replace("600000", "60000")):
        r = _call("agentPatch", "Grants", "G-T", patch, True, p["if_unchanged"], phrase)
        assert r.status_code == 400 and "specific confirmation" in r.json()["error"], phrase
    g = webdb.one("grants", "grant_id", "G-T")
    assert (g["fy27_amount"], g["notes"] or "") == ("100", "")              # nothing written, notes included
    r = _call("agentPatch", "Grants", "G-T", patch, True, p["if_unchanged"], p["money_confirmation"])
    assert r.status_code == 200 and webdb.one("grants", "grant_id", "G-T")["fy27_amount"] == "600000"
    # non-money edits are unchanged: no phrase in the preview, none needed to confirm
    q = _call("agentPatch", "Grants", "G-T", {"notes": "call in Jan"}).json()["result"]
    assert "money_confirmation" not in q
    assert _call("agentPatch", "Grants", "G-T", {"notes": "call in Jan"}, True, q["if_unchanged"]).status_code == 200
    # an account's type / FC-NFC is money too (receipt template, FCRA class)
    a = _call("agentPatch", "Accounts", "ACC-T", {"fc_nfc": "FC"}).json()["result"]
    assert a["money_confirmation"].endswith("fc_nfc (blank) -> FC")
    assert _call("agentPatch", "Accounts", "ACC-T", {"fc_nfc": "FC"}, True, a["if_unchanged"]).status_code == 400
    # the methods list tells the chat about the rule where it looks
    d = TestClient(server.app).get("/api/agent/methods", headers=HDR).json()
    doc = next(m for m in d["methods"] if m["method"] == "agentPatch")
    assert "money_confirmation" in doc["args"] and "specific confirmation" in doc["doc"]


def test_machine_and_receipt_fields_stay_out(db, people):
    cid = _contact()
    for table, rid, f in (("Accounts", "ACC-T", "giving_vehicle"), ("Accounts", "ACC-T", "receipt_cc"),
                          ("Accounts", "ACC-T", "champion_override"), ("Accounts", "ACC-T", "institution"),
                          ("Grants", "G-T", "review_status"), ("Grants", "G-T", "fr_poc"),
                          ("Contacts", cid, "comm_status"), ("Contacts", cid, "full_name"),
                          ("Contacts", cid, "partner_id"), ("Contacts", cid, "receipt_role"),
                          ("Contacts", cid, "mail_status")):
        _refused(table, rid, {f: "x"}, "not editable")


def test_methods_lists_the_patchable_fields(db):
    d = TestClient(server.app).get("/api/agent/methods", headers=HDR).json()
    doc = next(m["doc"] for m in d["methods"] if m["method"] == "agentPatch")
    assert "Accounts: account_name" in doc and "fr_poc" in doc and "first name" in doc


# --- WhatsApp links (contact_phones.agentWhatsappLinks) ------------------------------------------
def test_whatsapp_links_for_an_admin_or_fr(db):
    import contact_phones
    a = _contact(full_name="Asha Rao", goes_by="Ash")
    b = _contact(full_name="Ben Cole")
    n = _contact(full_name="No Phone")
    contact_phones.store(a, "+91 90000 00547, 90000 12345", ME)
    contact_phones.store(b, "‪+1 (857) 555‑0117‬", ME)
    r = _call("agentWhatsappLinks", [a, b, n, "C-nope"], "Hi {name} & co?")
    assert r.status_code == 200, r.text
    got = {e["contact_id"]: e for e in r.json()["result"]["contacts"]}
    assert got[a]["links"] == [{"phone": "+91 90000 00547",
                                "url": "https://wa.me/919000000547?text=Hi%20Ash%20%26%20co%3F"}]
    assert got[a]["skipped"][0]["phone"] == "90000 12345"   # no country code: never guessed
    assert got[b]["links"][0]["url"] == "https://wa.me/18575550117?text=Hi%20Ben%20%26%20co%3F"
    assert got[n]["error"] == "no phone number on file" and got["C-nope"]["error"] == "no such contact"
    r = _call("agentWhatsappLinks", [a], "", "91")
    assert [x["url"] for x in r.json()["result"]["contacts"][0]["links"]] == [
        "https://wa.me/919000000547", "https://wa.me/919000012345"]
    r = _call("agentWhatsappLinks", [b], "hi", headers=_fr())      # FR may WhatsApp any contact
    assert r.status_code == 200 and r.json()["result"]["contacts"][0]["links"][0]["url"].startswith("https://wa.me/1857")


def test_whatsapp_links_refused_to_viewers_and_people_without_the_flag(db):
    import contact_phones
    a = _contact()
    contact_phones.store(a, "+91 90000 00547", ME)
    with pytest.raises(Exception, match="editor"):
        contact_phones.agentWhatsappLinks(VIEWER, [a])
    r = _call("agentWhatsappLinks", [a], "hi", headers={**HDR, "X-Acting-User": VIEWER})
    assert r.status_code == 403 and "9821" not in r.text
    r = _call("agentWhatsappLinks", [a], "hi", headers={**HDR, "X-Acting-User": OTHER})   # no agent_write
    assert r.status_code == 403 and "9821" not in r.text


def test_whatsapp_number_rules():
    import contact_phones as cp
    assert cp._wa_number("+44 20 7946 0958", "") == ("442079460958", "")
    assert cp._wa_number("0044 20 7946 0958", "") == ("442079460958", "")
    assert cp._wa_number("919000000547", "") == ("919000000547", "")
    assert cp._wa_number("09000000547", "91") == ("919000000547", "")
    assert cp._wa_number("9000000547", "")[0] == ""


# --- the Cloudflare gate (8 Dec 2026) -----------------------------------------
def test_loopback_refuses_requests_that_came_through_cloudflare():
    """cloudflared hands crm.avantifellows.org to localhost:8080, so the internet arrives as 127.0.0.1."""
    class R:
        def __init__(self, headers):
            self.client = type("C", (), {"host": "127.0.0.1"})()
            self.headers = headers
    assert _REAL_LOOPBACK(R({"authorization": "Bearer x", "x-acting-user": ME}))
    for h in ("cf-connecting-ip", "cf-ray", "x-forwarded-for"):
        assert not _REAL_LOOPBACK(R({h: "203.0.113.9"})), h
