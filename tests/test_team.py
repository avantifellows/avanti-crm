"""Team/People model (Part II): names instead of initials + dept-filtered PoC pickers.

Pins: getFormConfig team-ref pickers filter by department + active and label with
names (value stays initials); getTeam lists everyone; saveTeamMember is admin-gated;
_team_name_map / webBootstrap expose names to the frontend.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server

VIEWER = "someone@avantifellows.org"   # allowed domain, not on the team → not admin


def _field(cfg, name):
    return next(f for f in cfg["fields"] if f["name"] == name)


def test_form_poc_pickers_filter_by_department(crm_full):
    # FR POC lives on the ACCOUNT (a grant carries no FR POC — server._grant_fr_poc);
    # Ops POC is still per-grant. Both pickers must filter to their own department.
    assert "fr_poc" not in {f["name"] for f in server.getFormConfig(crm_full.user, "Grants", None)["fields"]}
    fr = _field(server.getFormConfig(crm_full.user, "Accounts", None), "fr_poc")["options"]
    ops = _field(server.getFormConfig(crm_full.user, "Grants", None), "ops_poc")["options"]
    # options are {value: initials, label: name}
    assert all(isinstance(o, dict) and "value" in o and "label" in o for o in fr)
    fr_vals = {o["value"] for o in fr}
    ops_vals = {o["value"] for o in ops}
    assert "AS" in fr_vals and "RV" not in fr_vals       # Fundraising picker: AS, not Ops RV
    assert "RV" in ops_vals and "AS" not in ops_vals      # Ops picker: RV, not FR AS
    assert "ZZ" not in fr_vals                            # inactive excluded
    assert {o["value"]: o["label"] for o in fr}["AS"] == "Alex Sample"   # labelled by name


def test_team_name_map_and_bootstrap(crm_full):
    names = server._team_name_map()
    assert names["AS"] == "Alex Sample" and names["RV"] == "Ravi Ops"
    boot = server.webBootstrap(crm_full.user)
    assert boot["can_admin"] is True
    assert boot["team_names"]["AS"] == "Alex Sample"
    assert server.webBootstrap(VIEWER)["can_admin"] is False


def test_team_picker_options_dept_filter(crm_full):
    fr = server._team_picker_options("Fundraising")
    ops = server._team_picker_options("Operations")
    assert {o["value"] for o in fr} == {"AS"}     # AS=FR active; ZZ inactive excluded
    assert {o["value"] for o in ops} == {"RV"}    # RV=Ops
    assert all("label" in o and "value" in o for o in fr)
    # webBootstrap exposes the Fundraising list for client pickers (target-gift owner)
    assert server.webBootstrap(crm_full.user)["fr_people"] == fr


def test_account_form_drops_legacy_fields(crm_full):
    names = {f["name"] for f in server.getFormConfig(crm_full.user, "Accounts")["fields"]}
    assert "engagement_level" not in names and "as_vg" not in names   # legacy, removed
    # location is now the structured geoloc pair (geoname_id + location_note), not free text
    assert {"fr_poc", "board_poc", "fc_nfc", "priority", "geoname_id", "location_note"} <= names
    assert "location" not in names   # the old free-text combo is gone


def test_target_owner_name_to_initials_migration(crm_full):
    import webdb
    webdb.insert("team", {"initials": "SS", "name": "Sara Sample", "department": "Fundraising",
                          "role": "editor", "active": "1"})
    webdb.insert("target_gifts", {"target_id": "ACC-X:AF USA", "account_id": "ACC-X",
                                  "owner": "Sara Sample", "entity": "AF USA",
                                  "amount": 1000, "manual": "1"})
    webdb._migrate_target_gift_owners()
    assert webdb.one("target_gifts", "target_id", "ACC-X:AF USA")["owner"] == "SS"


def test_get_team_lists_all(crm_full):
    team = server.getTeam(crm_full.user)
    inits = {m["initials"] for m in team}
    assert {"AS", "RV", "ZZ"} <= inits
    zed = next(m for m in team if m["initials"] == "ZZ")
    assert zed["active"] != "1"            # inactive flagged, still listed


def test_get_team_shows_per_email_auth_status(crm_full, monkeypatch):
    import webdb
    # deterministic Gmail-auth: only the owner's slug "has a token"
    monkeypatch.setattr(server, "_authed_slugs", {server._token_slug("owner@avantifellows.org")})
    # simulate the owner having signed in (a user_activity row)
    with webdb._conn() as c:
        c.execute("INSERT INTO user_activity(email,last_seen,first_seen,total_visits) "
                  "VALUES(?,?,?,1)", ("owner@avantifellows.org", "2026-06-10T08:00:00",
                                      "2026-06-01T00:00:00"))
    team = server.getTeam(crm_full.user)
    asrow = next(m for m in team if m["initials"] == "AS")
    ids = {d["email"]: d for d in asrow["identities"]}
    assert ids["owner@avantifellows.org"]["is_primary"] is True
    assert ids["owner@avantifellows.org"]["signed_in"] is True
    assert ids["owner@avantifellows.org"]["gmail_authed"] is True
    # a member who never signed in / has no token shows both False
    rv = next(m for m in team if m["initials"] == "RV")
    assert rv["identities"][0]["signed_in"] is False
    assert rv["identities"][0]["gmail_authed"] is False


def test_save_team_member_admin_only(crm_full):
    # viewer (not admin) cannot write
    with pytest.raises(PermissionError):
        server.saveTeamMember(VIEWER, {"initials": "XX", "name": "Nope",
                                       "email": "x@avantifellows.org"})
    # admin can add, and it shows up
    res = server.saveTeamMember(crm_full.user, {"name": "Dora Sample",
                                                "email": "dora@avantifellows.org",
                                                "department": "Fundraising", "role": "editor"})
    # initials are GENERATED from the name — the caller no longer supplies them.
    # First + last initial.
    assert res["ok"] and res["initials"] == "DS"
    assert any(m["initials"] == "DS" for m in server.getTeam(crm_full.user))
    assert server._team_name_map()["DS"] == "Dora Sample"


def test_save_requires_only_a_name_email_optional(crm_full):
    """Initials used to be required input. They are generated now, so a name is all there is."""
    with pytest.raises(ValueError):
        server.saveTeamMember(crm_full.user, {"initials": "X"})     # no name
    # email is optional (external, no-login members like AE)
    res = server.saveTeamMember(crm_full.user, {"name": "No Email"})
    assert res["ok"] and res["initials"] == "NE"                    # derived from the name


def test_edit_keys_on_initials_and_preserves_linked_emails(crm_full):
    import webdb
    # a self-linked extra email lives in other_emails
    webdb.update_fields("team", "initials", "RV", {"other_emails": "ravi.alt@x.org"})
    # editing (orig_initials=RV) updates the same row and must NOT blank other_emails
    server.saveTeamMember(crm_full.user, {"orig_initials": "RV", "initials": "RV",
                                          "name": "Ravi New", "email": "ravi@avantifellows.org"})
    rows = [m for m in server.getTeam(crm_full.user) if m["initials"] == "RV"]
    assert len(rows) == 1 and rows[0]["name"] == "Ravi New"
    assert "ravi.alt@x.org" in (webdb.one("team", "initials", "RV").get("other_emails") or "")


def test_new_member_cannot_take_over_an_existing_one(crm_full):
    """An ADD must never resolve to an existing row.

    This test existed while the bug shipped, and passed — because it sent
    `orig_initials="NEW"`, a sentinel the real client never sends. `_openTeamForm` sets
    `window._tmOrig = ''`, so a real add carries an EMPTY orig, and the old server did
    `orig = payload.orig_initials or ini` — turning that into the new member's own initials,
    so an add became an edit of whoever held them.

    Since initials are generated (Phase 2) the payload's `initials` is ignored entirely, so
    the guarantee is now stronger than "rejected": a clash cannot be expressed.
    """
    import webdb
    before = webdb.one("team", "initials", "AS")
    server.saveTeamMember(crm_full.user, {"orig_initials": "", "initials": "AS",
                                          "name": "Imposter One", "email": "imp@x.org"})
    after = webdb.one("team", "initials", "AS")
    assert after["name"] == before["name"] and after["email"] == before["email"]
    assert webdb.one("team", "email", "imp@x.org")["initials"] != "AS"


def test_add_does_not_cascade_over_an_incumbents_records(crm_full):
    """The full 2026-08-31 incident: add-as-edit, then a rename dragging the donors along.

    A new member was added as "SP", silently overwrote an incumbent's row, and correcting the
    initials to "SHP" then ran the rename cascade — moving the incumbent's 21 accounts to them.
    Reproduced here in miniature: the add must fail, so the rename never happens and the
    incumbent's records never move.
    """
    import webdb
    webdb._migrate_team_ids()
    tid = webdb.one("team", "initials", "AS")["team_id"]
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"fr_poc": tid})
    server.saveTeamMember(crm_full.user, {"orig_initials": "", "initials": "AS",
                                          "name": "Newcomer", "email": "new@x.org"})
    # the incumbent still owns it: the newcomer got their own handle AND their own id
    assert webdb.one("accounts", "account_id", "ACC-EXAMPLE")["fr_poc"] == tid
    assert webdb.one("team", "email", "new@x.org")["team_id"] != tid


def test_editing_a_missing_member_is_rejected(crm_full):
    """An edit naming a row that does not exist used to fall through to an INSERT, which is
    how a typo in the handle could quietly create a second member."""
    with pytest.raises(ValueError):
        server.saveTeamMember(crm_full.user, {"orig_initials": "ZZZ", "initials": "ZZZ",
                                              "name": "Ghost", "email": "ghost@x.org"})


def test_initials_rename_touches_no_records(crm_full):
    """Renaming initials must rewrite NOTHING — that is the point of team_id.

    This test used to assert the opposite: that a rename cascaded across every stamped
    record. That cascade is what moved 21 donor accounts to the wrong person on 2026-08-31.
    Records now carry the member's stable id, so initials are a label and changing one is a
    display edit.
    """
    import webdb
    webdb.ensure_columns("team", ["team_id"])
    webdb._migrate_team_ids()          # fixture rows are inserted after startup ran it
    tid = (webdb.one("team", "initials", "RV") or {}).get("team_id")
    assert tid and tid.startswith("TM-")
    webdb.update_fields("grants", "grant_id", "GR-1", {"ops_poc": tid})

    server.saveTeamMember(crm_full.user, {"orig_initials": "RV", "initials": "RO",
                                          "name": "Ravi Ops", "email": "ravi@avantifellows.org",
                                          "department": "Operations", "role": "editor"})

    g = webdb.one("grants", "grant_id", "GR-1")
    assert g["ops_poc"] == tid                    # untouched — no cascade ran
    # initials are FROZEN now (Phase 2), so the handle stays RV and the id stays the same
    assert webdb.one("team", "initials", "RV")["team_id"] == tid
    # and the grant still shows a NAME, resolved through the id
    assert server._team_name_map()[tid] == "Ravi Ops"


def test_attach_identity_self_service(crm_full):
    # a logged-in member links one of their own other emails (proven via OAuth upstream)
    ok, _ = server._attach_identity("owner@avantifellows.org", "owner@avantifellowsusa.org")
    assert ok
    assert server.member_for_email("owner@avantifellowsusa.org").get("initials") == "AS"
    # can't steal an email that's another member's
    ok2, _ = server._attach_identity("owner@avantifellows.org", "ravi@avantifellows.org")
    assert not ok2
    # re-linking your own is a friendly no-op
    ok3, _ = server._attach_identity("owner@avantifellows.org", "owner@avantifellowsusa.org")
    assert ok3


def test_finance_department_is_in_neither_owner_picker(crm_full):
    res = server.saveTeamMember(crm_full.user, {"name": "Fina Example", "email": "fina@example.org",
                                                "department": "Finance", "role": "finance"})
    me = next(m for m in server.getTeam(crm_full.user) if m["initials"] == res["initials"])
    assert (me["department"], me["role"]) == ("Finance", "finance")
    for dept in ("Fundraising", "Operations"):
        assert me["team_id"] not in {o["value"] for o in server._team_picker_options(dept)}
    assert me["team_id"] in {o["value"] for o in server._team_picker_options()}


def test_team_form_offers_the_server_departments():
    """The list is written in server.ENUMS and again in the Team form. A department missing from
    the form would show as Fundraising there, and the next save would write that."""
    html = (ROOT / "apps_script" / "Preview.html").read_text()
    offered = re.search(r"sel\('tmDept',\[([^\]]*)\]", html).group(1)
    assert re.findall(r"'([^']+)'", offered) == server.ENUMS["department"]
