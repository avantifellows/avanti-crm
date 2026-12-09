"""account_people.py: who to talk to at an account — a contact's role there, plus the free-text
accounts.reach_notes. The crm_full fixture's Example Foundation (ACC-EXAMPLE) has C-1
linked as a contact. Bridge (connector) writes are tested in test_agent_rpc.py."""
import pytest

import account_people as ap

from tests.conftest import USER  # noqa: E402


def _contact(webdb, cid, name, account="Example Foundation"):
    webdb.insert("contacts", {"contact_id": cid, "account": account, "full_name": name,
                              "primary_email": f"{cid.lower()}@x.com", "created_by": "test",
                              "created_at": webdb.now_iso()})


def test_tag_shows_on_the_account_page_in_role_order(crm_full):
    import server
    import webdb
    _contact(webdb, "C-9", "Ekta Sharma")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-9", "gatekeeper_ea", True, "book his time through her")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "champion")
    r = ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "Decision maker")   # a label is accepted too
    assert [(x["contact_id"], x["role"]) for x in r["people"]] == \
        [("C-1", "decision_maker"), ("C-1", "champion"), ("C-9", "gatekeeper_ea")]
    page = server.getDonorFull(USER, "ACC-EXAMPLE")
    ekta = next(x for x in page["people"] if x["contact_id"] == "C-9")
    assert ekta["note"] == "book his time through her" and ekta["role_label"] == "EA"
    assert ekta["full_name"] == "Ekta Sharma"
    # re-tagging updates the note in place; removing drops only that role
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-9", "gatekeeper_ea", True, "EA to the chair")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "champion", False)
    assert [(x["contact_id"], x["role"], x["note"]) for x in ap.for_account("ACC-EXAMPLE")] == \
        [("C-1", "decision_maker", ""), ("C-9", "gatekeeper_ea", "EA to the chair")]
    with webdb._conn() as c:
        fields = [r[0] for r in c.execute("SELECT field FROM changelog WHERE table_name='accounts' "
                                          "AND row_id='ACC-EXAMPLE' AND field LIKE 'people:%'")]
    assert fields == ["people:gatekeeper_ea", "people:champion", "people:decision_maker",
                      "people:gatekeeper_ea", "people:champion"]


def test_one_lead_per_account_and_the_thank_you_list(crm_full):
    import webdb
    _contact(webdb, "C-8", "Leela Sample")
    _contact(webdb, "C-9", "Ekta Sharma")
    _contact(webdb, "C-7", "Ravi Finance")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "lead")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-8", "lead")          # moves the lead
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-8", "decision_maker")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-9", "gatekeeper_ea")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-7", "finance_compliance")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "to_cultivate")
    ps = ap.for_account("ACC-EXAMPLE")
    assert [x["contact_id"] for x in ps if x["role"] == "lead"] == ["C-8"]
    assert ps[0]["role"] == "lead" and ps[-1]["role"] == "to_cultivate"   # markers bracket the roles
    assert {x["contact_id"] for x in ps if x["thank_you"]} == {"C-8"}       # not EA, finance or cultivate-only
    with webdb._conn() as c:
        assert c.execute("SELECT COUNT(*) FROM changelog WHERE row_id='ACC-EXAMPLE' AND field='people:lead' "
                         "AND old='C-1' AND new=''").fetchone()[0] == 1   # the move is logged


def test_rejects_bad_role_and_unknown_records(crm_full):
    with pytest.raises(ValueError):
        ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "primary")   # retired 10 Nov
    with pytest.raises(ValueError):
        ap.setAccountPerson(USER, "ACC-NOPE", "C-1", "lead")
    with pytest.raises(ValueError):
        ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-NOPE", "lead")


def test_viewer_cannot_tag(crm_full, monkeypatch):
    import server
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        ap.setAccountPerson("viewer@x.test", "ACC-EXAMPLE", "C-1", "lead")


def test_reach_notes_is_inline_editable(crm_full):
    import server
    import webdb
    server.setInlineField(USER, "account", "ACC-EXAMPLE", "reach_notes", "Gift came through Pat; Sam is the relationship")
    assert webdb.one("accounts", "account_id", "ACC-EXAMPLE")["reach_notes"].startswith("Gift came through")
    assert server.getDonorFull(USER, "ACC-EXAMPLE")["account"]["reach_notes"].endswith("relationship")


def test_merges_carry_the_tags(crm_full):
    import webdb
    _contact(webdb, "C-9", "Leela Sample")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-9", "decision_maker", True, "thank-yous")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "decision_maker", True, "keeper note")
    webdb.merge_contact("C-9", "C-1", USER)            # same tag on both: one row, the keeper's note
    assert [(x["contact_id"], x["note"]) for x in ap.for_account("ACC-EXAMPLE")] == [("C-1", "keeper note")]
    webdb.insert("accounts", {"account_id": "ACC-KEEP", "account_name": "Example (keeper)"})
    webdb.merge_account("ACC-EXAMPLE", "ACC-KEEP", USER)
    assert [x["contact_id"] for x in ap.for_account("ACC-KEEP")] == ["C-1"]
    assert ap.for_account("ACC-EXAMPLE") == []


def test_role_column_sets_one_role_and_leaves_markers(crm_full):
    """The Contacts tab's Role dropdown: one of the six roles per person, swapping keeps the note,
    "" clears it, and the lead / to-cultivate markers are untouched."""
    import webdb
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "lead")
    ap.setAccountPerson(USER, "ACC-EXAMPLE", "C-1", "champion", True, "deal team")
    r = ap.setAccountPersonRole(USER, "ACC-EXAMPLE", "C-1", "decision_maker")
    assert [(x["role"], x["note"]) for x in r["people"]] == [("lead", ""), ("decision_maker", "deal team")]
    # picking the role already held changes nothing
    assert ap.setAccountPersonRole(USER, "ACC-EXAMPLE", "C-1", "Decision maker")["people"] == r["people"]
    r = ap.setAccountPersonRole(USER, "ACC-EXAMPLE", "C-1", "")
    assert [x["role"] for x in r["people"]] == ["lead"]
    with webdb._conn() as c:
        fields = [r[0] for r in c.execute("SELECT field FROM changelog WHERE table_name='accounts' "
                                          "AND row_id='ACC-EXAMPLE' AND field LIKE 'people:%'")]
    assert fields == ["people:lead", "people:champion", "people:champion", "people:decision_maker",
                      "people:decision_maker"]


def test_role_column_refuses_markers_bad_roles_and_viewers(crm_full, monkeypatch):
    import server
    with pytest.raises(ValueError):
        ap.setAccountPersonRole(USER, "ACC-EXAMPLE", "C-1", "lead")
    with pytest.raises(ValueError):
        ap.setAccountPersonRole(USER, "ACC-EXAMPLE", "C-1", "primary")
    with pytest.raises(ValueError):
        ap.setAccountPersonRole(USER, "ACC-EXAMPLE", "C-NOPE", "champion")
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        ap.setAccountPersonRole("viewer@x.org", "ACC-EXAMPLE", "C-1", "champion")
