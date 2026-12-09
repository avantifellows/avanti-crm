"""A contact's partner is another contact, linked by id and kept two-way (partner_links.py)."""
import pytest

import partner_links
import server
import webdb


def _mk(name, **extra):
    r = server.saveRecord("u", {"table": "Contacts", "values": {"full_name": name, **extra}})
    return r["id"]


def _row(cid):
    return webdb.one("contacts", "contact_id", cid)


def _pid(cid):
    return (_row(cid).get("partner_id") or "").strip()


def _set_partner(cid, name, partner):
    # full-record save (mirrors the form): send both fields
    server.saveRecord("u", {"table": "Contacts", "rowNum": cid,
                            "values": {"full_name": name, "partner_id": partner}})


def test_picking_a_partner_links_both_ways_and_copies_names(crm_full):
    a, b = _mk("Asha One"), _mk("Ravi Two")
    _set_partner(a, "Asha One", b)
    assert _pid(a) == b and _pid(b) == a
    assert _row(a)["partner"] == "Ravi Two" and _row(b)["partner"] == "Asha One"


def test_changing_partner_clears_the_old_side(crm_full):
    a, b, c = _mk("Asha One"), _mk("Ravi Two"), _mk("Meera Three")
    _set_partner(a, "Asha One", b)
    _set_partner(a, "Asha One", c)
    assert _pid(a) == c and _pid(c) == a
    assert _pid(b) == "" and (_row(b).get("partner") or "") == ""


def test_clearing_partner_clears_both(crm_full):
    a, b = _mk("Asha One"), _mk("Ravi Two")
    _set_partner(a, "Asha One", b)
    _set_partner(a, "Asha One", "")
    assert _pid(a) == "" and _pid(b) == ""


def test_stealing_a_partner_frees_the_third(crm_full):
    a, b, c = _mk("Asha One"), _mk("Ravi Two"), _mk("Meera Three")
    _set_partner(a, "Asha One", b)
    _set_partner(c, "Meera Three", b)
    assert _pid(c) == b and _pid(b) == c
    assert _pid(a) == ""


def test_renaming_refreshes_the_partners_name_copy(crm_full):
    a, b = _mk("Asha One"), _mk("Ravi Two")
    _set_partner(a, "Asha One", b)
    _set_partner(a, "Asha Renamed", b)
    assert _row(b)["partner"] == "Asha Renamed"


def test_typed_name_links_the_one_contact_with_that_name(crm_full):
    b = _mk("Ravi Two")
    d = _mk("Dev Four", partner_id="Ravi Two")
    assert _pid(d) == b and _pid(b) == d


def test_typed_new_name_creates_the_partner_on_the_same_account(crm_full):
    d = _mk("Dev Four", account="Example Foundation", partner_id="Noor Newperson")
    g = _pid(d)
    assert g and _row(g)["full_name"] == "Noor Newperson"
    assert _row(g)["account"] == "Example Foundation" and _pid(g) == d


def test_ambiguous_or_one_word_names_are_refused_not_guessed(crm_full):
    _mk("Sam Same"), _mk("Sam Same")
    with pytest.raises(ValueError, match="2 contacts"):
        _mk("Dev Four", partner_id="Sam Same")
    with pytest.raises(ValueError, match="full name"):
        _mk("Dev Five", partner_id="Noor")


def test_migrate_links_names_and_prefers_the_same_account(crm_full):
    a = _mk("Asha Household", account="Household M")
    keep = _mk("Ravi Household", account="Household M")
    _mk("Ravi Household", account="Somewhere Else")     # a duplicate person on another account
    lone = _mk("Lone Name")
    webdb.update_fields("contacts", "contact_id", a, {"partner": "Ravi Household"})
    webdb.update_fields("contacts", "contact_id", lone, {"partner": "Nobody Known"})
    out = partner_links.migrate()
    assert _pid(a) == keep and _pid(keep) == a
    assert lone in out["unresolved"] and _pid(lone) == ""
    assert partner_links.migrate()["linked"] == 0          # idempotent


def test_migrate_breaks_a_name_tie_by_who_already_links_back(crm_full):
    sid = _mk("Zoya Example", account="Zoya Example")
    _mk("Zoya Example", account="Google")                # same name, someone else
    anj = _mk("Uday Sample", account="Uday Sample")
    webdb.update_fields("contacts", "contact_id", sid, {"partner": "Uday Sample"})
    webdb.update_fields("contacts", "contact_id", anj, {"partner": "Zoya Example"})
    partner_links.migrate()
    assert _pid(sid) == anj and _pid(anj) == sid


def test_merge_repoints_the_partner_at_the_keeper(crm_full):
    a, dup, keep = _mk("Asha One"), _mk("Ravi Two"), _mk("Ravi Two")
    _set_partner(a, "Asha One", dup)
    webdb.merge_contact(dup, keep, "u")
    assert _pid(a) == keep


def test_form_offers_contacts_and_shows_an_unlinked_name(crm_full):
    a = _mk("Asha One")
    webdb.update_fields("contacts", "contact_id", a, {"partner": "Old Typed Name"})
    f = {x["name"]: x for x in server.getFormConfig("u", "Contacts", a)["fields"]}["partner_id"]
    assert f["type"] == "ref" and f["allowCreate"] is True
    assert f["value"] == "Old Typed Name"
    assert any(o["value"] == a and o["label"].startswith("Asha One") for o in f["options"])


def test_merge_into_a_keeper_without_email_does_not_repeat_the_address(crm_full):
    keep, dup = _mk("Asha Example"), _mk("Asha Example", primary_email="ae@example.org")
    webdb.merge_contact(dup, keep, "u")
    r = _row(keep)
    assert r["primary_email"] == "ae@example.org" and "ae@example.org" not in (r.get("other_emails") or "")
