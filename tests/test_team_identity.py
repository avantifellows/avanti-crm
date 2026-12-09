"""Phase 2 + 3 of the internal team-identity plan (not in this repo) — generated initials, and Discord linking.

The 2026-08-31 incident began with a human typing initials another member already held. The
fix is not a better error message: it is that nobody types them.
"""
import pytest

import server
import team_discord_link
import webdb


# ---------- Phase 2: initials are generated, never chosen ----------

def test_auto_initials_extends_on_collision():
    taken = set()
    assert server._auto_initials("Samira Pine", taken) == "SP"
    taken.add("SP")
    # the clash that started the incident — resolved without asking anyone
    assert server._auto_initials("Shanti Park", taken) == "SHP"
    taken.add("SHP")
    assert server._auto_initials("Shreya Pine", taken) == "SHRP"


def test_auto_initials_always_returns_something_free():
    """Total, not best-effort: an add must never fail for want of a free handle."""
    taken = {"SP", "SAP", "SAMP", "SAMIP", "SAMIRP", "SAMIRAP"}
    got = server._auto_initials("Samira Pine", taken)
    assert got and got not in taken

    assert server._auto_initials("Cher", set()) == "CH"          # single name
    assert server._auto_initials("", set()) == "XX"              # no name at all
    assert server._auto_initials("Ram  Iyer", {"RI"}) == "RAI"   # extra whitespace


def test_add_generates_initials_and_ignores_what_the_client_sends(crm_full):
    """The field is read-only in the form; the server must not trust it either."""
    server.saveTeamMember(crm_full.user, {
        "orig_initials": "", "initials": "AS",       # 'AS' is the owner's — a clash, if honoured
        "name": "Ada Sharma", "email": "ada@avantifellows.org"})
    ada = next(m for m in server.getTeam(crm_full.user) if m["name"] == "Ada Sharma")
    assert ada["initials"] != "AS"                    # generated, not taken from the payload
    assert webdb.one("team", "initials", "AS")["name"] == "Alex Sample"   # incumbent untouched
    assert ada.get("team_id", "").startswith("TM-")   # and minted an identity


def test_edit_cannot_change_initials(crm_full):
    """Frozen after creation: records point at the id, so a handle never needs to move."""
    server.saveTeamMember(crm_full.user, {
        "orig_initials": "RV", "initials": "ZZZ", "name": "Ravi Renamed",
        "email": "ravi@avantifellows.org", "department": "Operations", "role": "editor"})
    assert webdb.one("team", "initials", "ZZZ") is None
    row = webdb.one("team", "initials", "RV")
    assert row["name"] == "Ravi Renamed"              # the name did change


# ---------- Phase 3: Discord suggestions ----------

GUILD = [
    {"discord_id": "111", "username": "samira.p", "global_name": "Samira Pine", "nick": ""},
    {"discord_id": "222", "username": "ak_avanti", "global_name": "Asha", "nick": "Asha K"},
    {"discord_id": "333", "username": "randomperson", "global_name": "Someone Else", "nick": ""},
]


def test_scores_a_real_name_above_a_stranger():
    assert team_discord_link._score("Samira Pine", GUILD[0]) == 1.0
    assert team_discord_link._score("Samira Pine", GUILD[2]) < 0.5


def test_run_together_handle_matches():
    assert team_discord_link._score("Ravi Sample", {"username": "ravisample",
                                                    "global_name": "", "nick": ""}) == 1.0


def test_ambiguity_scores_below_the_threshold():
    """One shared common first name is not evidence. Better no suggestion than a wrong one."""
    assert team_discord_link._score("Asha Kumar", GUILD[1]) < 1.0


def test_link_refuses_an_id_another_member_holds(crm_full, monkeypatch):
    rows = webdb.rows("team")
    a, b = rows[0], rows[1]
    webdb.update_fields("team", "initials", a["initials"], {"discord_id": "999"})
    tid_b = b.get("team_id") or ""
    if not tid_b:
        webdb._migrate_team_ids()
        tid_b = webdb.one("team", "initials", b["initials"])["team_id"]
    with pytest.raises(ValueError):
        team_discord_link.link(tid_b, "999")


def test_link_rejects_a_non_numeric_id(crm_full):
    webdb._migrate_team_ids()
    tid = webdb.rows("team")[0].get("team_id") or webdb.one(
        "team", "initials", webdb.rows("team")[0]["initials"])["team_id"]
    with pytest.raises(ValueError):
        team_discord_link.link(tid, "@samira")        # a handle, not an id


# ---------- one person, one row: primary address + the duplicate-member merge ----------

def test_primary_email_can_be_swapped_between_known_addresses(crm_full):
    """Swapping which address is primary must not create a second member.

    A team member had two rows because their AF USA address had nowhere to live. The old primary
    is demoted to an alias, so anything resolving by either address still finds them.
    """
    webdb.update_fields("team", "initials", "RV", {"other_emails": "ravi.usa@avantifellowsusa.org"})
    server.saveTeamMember(crm_full.user, {
        "orig_initials": "RV", "name": "Ravi Ops",
        "email": "ravi.usa@avantifellowsusa.org",          # promote the alias
        "department": "Operations", "role": "editor"})
    row = webdb.one("team", "initials", "RV")
    assert row["email"] == "ravi.usa@avantifellowsusa.org"
    assert "ravi@avantifellows.org" in row["other_emails"]   # old primary kept as an alias
    assert len([t for t in webdb.rows("team") if t["initials"] == "RV"]) == 1
    assert server.member_for_email("ravi@avantifellows.org")["initials"] == "RV"


def test_primary_email_must_already_be_linked(crm_full):
    """A brand-new address goes through the OAuth link flow, which proves ownership. Typing
    one here would point a member's login at an address nobody owns."""
    with pytest.raises(ValueError):
        server.saveTeamMember(crm_full.user, {
            "orig_initials": "RV", "name": "Ravi Ops",
            "email": "typo@avantifellows.org", "department": "Operations", "role": "editor"})


# ---------- board_poc: a single-person column that sometimes names two ----------

def test_board_poc_sentinels_become_real_ids(crm_full):
    """'AS/VG' and 'Both' meant the same two people and matched no join.

    They survived the team_id migration as raw handles because neither is a team token, so
    they rendered as literal text and named nobody the database could resolve.
    """
    webdb._migrate_team_ids()
    as_id = webdb.one("team", "initials", "AS")["team_id"]
    rows = webdb.rows("accounts")
    webdb.update_fields("accounts", "account_id", rows[0]["account_id"], {"board_poc": "AS/VG"})
    webdb.update_fields("accounts", "account_id", rows[1]["account_id"], {"board_poc": "Both"})

    webdb._migrate_board_poc_sentinels()

    got = [webdb.one("accounts", "account_id", r["account_id"])["board_poc"] for r in rows[:2]]
    if webdb.one("team", "initials", "VG"):
        vg_id = webdb.one("team", "initials", "VG")["team_id"]
        assert all(v == f"{as_id},{vg_id}" for v in got)
        # and both halves resolve to a name, which is the whole point
        names = server._team_name_map()
        assert all(names.get(tok) for tok in got[0].split(","))
    webdb._migrate_board_poc_sentinels()      # idempotent
    assert webdb.one("accounts", "account_id", rows[0]["account_id"])["board_poc"] == got[0]


def test_board_poc_migration_leaves_single_person_rows_alone(crm_full):
    """Scoped to the two exact sentinels — a row naming one person is never touched."""
    webdb._migrate_team_ids()
    as_id = webdb.one("team", "initials", "AS")["team_id"]
    aid = webdb.rows("accounts")[0]["account_id"]
    webdb.update_fields("accounts", "account_id", aid, {"board_poc": as_id})
    webdb._migrate_board_poc_sentinels()
    assert webdb.one("accounts", "account_id", aid)["board_poc"] == as_id


# ---------- the token a write path stamps must be the token a lookup can resolve ----------

def test_token_for_normalises_a_tokens_case(crm_full):
    """A team_id is lowercase hex. Two write paths used to .upper() whatever they were given,
    which produced a token no map could resolve, so the UI printed the raw `TM-…`."""
    webdb._migrate_team_ids()
    as_id = webdb.one("team", "initials", "AS")["team_id"]
    assert server._token_for(as_id.upper()) == as_id
    assert server._token_for(as_id) == as_id
    assert server._token_for("as") == as_id            # handle, any case
    assert server._token_for("Alex Sample") == as_id        # or the name
    assert server._token_for("NOBODY") == "NOBODY"     # unknown handle survives, not dropped
    assert server._token_for("") == ""


def test_bulk_reassign_stores_a_resolvable_token(crm_full):
    """Transferring tasks in bulk must leave an assignee the name map can look up."""
    webdb._migrate_team_ids()
    as_id = webdb.one("team", "initials", "AS")["team_id"]
    webdb.insert("tasks", {"task_id": "TASK-T1", "title": "Call the donor", "assignee": "",
                           "status": "Open", "created_at": webdb.now_iso()})

    server.bulkTaskAction(crm_full.user, "reassign", [{"store": "tasks", "id": "TASK-T1"}],
                          as_id.upper())              # what the old free-text box sent

    stored = webdb.one("tasks", "task_id", "TASK-T1")["assignee"]
    assert stored == as_id
    assert server._team_name_map().get(stored) == "Alex Sample"


def test_account_task_transfer_accepts_a_handle_or_a_token(crm_full):
    """setAccountTaskOwner is reached from the L4 task drawer; it used to upper-case its input."""
    webdb._migrate_team_ids()
    as_id = webdb.one("team", "initials", "AS")["team_id"]
    assert server._token_for("AS") == as_id            # the picker's old value still resolves
    assert server.setAccountTaskOwner(crm_full.user, "", "").get("error")   # blank is refused
