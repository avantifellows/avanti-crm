"""EA to: contacts.ea_to_contact_id, whose executive assistant a contact is (ea_links.py).
Fake people only (public repo)."""
import pytest

import account_people
import ea_links
import server
import webdb

from tests.conftest import USER


def _mk(name, **extra):
    return server.saveRecord(USER, {"table": "Contacts", "values": {"full_name": name, **extra}})["id"]


def _ea(cid):
    return (webdb.one("contacts", "contact_id", cid).get("ea_to_contact_id") or "").strip()


def _form_values(cid):
    """What the Edit form sends: every field getFormConfig returns (EDIT is full-record)."""
    return {f["name"]: f["value"] for f in server.getFormConfig(USER, "Contacts", cid)["fields"] if not f["auto"]}


def test_picker_links_and_both_pages_show_it(crm_full):
    boss, ea = _mk("Asha Example"), _mk("Ravi Test", job_title="Executive Assistant")
    r = ea_links.setContactEA(USER, ea, boss)
    assert r["ok"] and r["ea_to"] == {"id": boss, "name": "Asha Example"}
    assert _ea(ea) == boss
    assert server.getContactFull(USER, ea)["ea"]["ea_to"]["name"] == "Asha Example"
    assert server.getContactFull(USER, boss)["ea"] == {
        "ea_to": None, "eas": [{"id": ea, "name": "Ravi Test", "job_title": "Executive Assistant"}]}
    with webdb._conn() as c:
        log = c.execute("SELECT field, old, new FROM changelog WHERE table_name='contacts' AND row_id=? "
                        "AND field='ea_to_contact_id'", (ea,)).fetchall()
    assert [tuple(x) for x in log] == [("ea_to_contact_id", "", boss)]
    ea_links.setContactEA(USER, ea, "")
    assert _ea(ea) == "" and server.getContactFull(USER, boss)["ea"]["eas"] == []


def test_refuses_self_loop_archived_and_unknown(crm_full):
    a, b = _mk("Asha Example"), _mk("Ravi Test")
    with pytest.raises(ValueError, match="own EA"):
        ea_links.setContactEA(USER, a, a)
    ea_links.setContactEA(USER, b, a)
    with pytest.raises(ValueError, match="already this contact's EA"):
        ea_links.setContactEA(USER, a, b)
    gone = _mk("Meera Sample")
    webdb.update_fields("contacts", "contact_id", gone, {"archived": "1"})
    with pytest.raises(ValueError):
        ea_links.setContactEA(USER, a, gone)
    with pytest.raises(ValueError):
        ea_links.setContactEA(USER, a, "C-NOPE")
    assert _ea(a) == ""


def test_typed_name_resolves_only_when_unique(crm_full):
    a, b = _mk("Asha Example"), _mk("Ravi Test")
    assert ea_links.resolve("asha  example", b) == a
    _mk("Asha Example")
    with pytest.raises(ValueError, match="2 contacts"):
        ea_links.resolve("Asha Example", b)


def test_edit_form_round_trips_and_sets_it(crm_full):
    boss, ea = _mk("Asha Example"), _mk("Ravi Test")
    vals = _form_values(ea)
    assert "ea_to_contact_id" in vals
    field = next(f for f in server.getFormConfig(USER, "Contacts", ea)["fields"] if f["name"] == "ea_to_contact_id")
    assert field["type"] == "ref" and not field["allowCreate"]
    assert {"value": boss, "label": "Asha Example"} in field["options"]
    server.saveRecord(USER, {"table": "Contacts", "rowNum": ea, "values": dict(vals, ea_to_contact_id=boss)})
    assert _ea(ea) == boss
    # an unrelated edit through the form keeps the link (the form sends the field back)
    vals = _form_values(ea)
    server.saveRecord(USER, {"table": "Contacts", "rowNum": ea, "values": dict(vals, job_title="EA")})
    assert _ea(ea) == boss
    # a create can set it too
    ea2 = _mk("Dev Sample", ea_to_contact_id=boss)
    assert _ea(ea2) == boss


def test_account_page_says_whom_an_ea_assists(crm_full):
    boss = _mk("Asha Example", account="Example Foundation")
    ea = _mk("Ravi Test", account="Example Foundation")
    ea_links.setContactEA(USER, ea, boss)
    account_people.setAccountPerson(USER, "ACC-EXAMPLE", ea, "ea")
    account_people.setAccountPerson(USER, "ACC-EXAMPLE", boss, "decision_maker")
    rows = {x["contact_id"]: x for x in server.getDonorFull(USER, "ACC-EXAMPLE")["people"]}
    assert rows[ea]["ea_to_contact_id"] == boss and rows[ea]["ea_to_name"] == "Asha Example"
    assert rows[boss]["ea_to_contact_id"] == "" and rows[boss]["ea_to_name"] == ""


def test_legacy_role_key_is_accepted_and_migrated(crm_full):
    ea = _mk("Ravi Test", account="Example Foundation")
    assert account_people.role_key("gatekeeper_ea") == "ea"
    with webdb._conn() as c:
        c.execute("INSERT INTO account_people (account_id, contact_id, role, note) VALUES "
                  "('ACC-EXAMPLE', ?, 'gatekeeper_ea', 'book through him')", (ea,))
        c.execute("INSERT INTO account_people (account_id, contact_id, role, note) VALUES "
                  "('ACC-EXAMPLE', 'C-1', 'gatekeeper_ea', 'old')")
        c.execute("INSERT INTO account_people (account_id, contact_id, role, note) VALUES "
                  "('ACC-EXAMPLE', 'C-1', 'ea', 'new')")
    account_people.migrate()
    assert account_people.migrate() == 0   # idempotent
    with webdb._conn() as c:
        rows = sorted(tuple(r) for r in c.execute("SELECT contact_id, role, note FROM account_people"))
    assert rows == sorted([(ea, "ea", "book through him"), ("C-1", "ea", "new")])


def test_merge_moves_the_link_to_the_keeper(crm_full):
    keep, dup = _mk("Asha Example"), _mk("Asha Example")
    ea = _mk("Ravi Test")
    other = _mk("Dev Sample")
    ea_links.setContactEA(USER, ea, dup)
    ea_links.setContactEA(USER, dup, other)   # the dup was itself someone's EA
    webdb.merge_contact(dup, keep, USER)
    assert _ea(ea) == keep
    assert _ea(keep) == other


def test_connector_previews_then_writes(crm_full):
    boss, ea = _mk("Asha Example"), _mk("Ravi Test")
    p = ea_links.agentSetEA(USER, ea, boss)
    assert p["preview"] and p["ea_to"] == "Asha Example" and _ea(ea) == ""
    done = ea_links.agentSetEA(USER, ea, boss, True, p["if_unchanged"])
    assert done["ok"] and _ea(ea) == boss
    import apierrors
    with pytest.raises(apierrors.UserError):
        ea_links.agentSetEA(USER, ea, ea)


def test_editing_an_ea_whose_person_was_archived_still_saves(crm_full):
    boss, ea = _mk("Asha Example"), _mk("Ravi Test")
    ea_links.setContactEA(USER, ea, boss)
    webdb.update_fields("contacts", "contact_id", boss, {"archived": "1"})
    vals = _form_values(ea)
    server.saveRecord(USER, {"table": "Contacts", "rowNum": ea, "values": dict(vals, job_title="EA")})
    assert _ea(ea) == boss
