"""Editing a contact in place (contact_edit.py): one field at a time, with what the form's save did
around it. Fake people only (public repo)."""
import pytest

import contact_edit
import email_rekey
import server
import webdb
from apierrors import Forbidden, UserError

from tests.conftest import USER
from tests.test_email_rekey import _emails, _seed

VIEWER = "viewer@avantifellows.org"


def _mk(name, **extra):
    return server.saveRecord(USER, {"table": "Contacts", "values": {"full_name": name, **extra}})["id"]


def _row(cid):
    return webdb.one("contacts", "contact_id", cid)


def _log(cid, field):
    with webdb._conn() as c:
        return [tuple(r) for r in c.execute(
            "SELECT action, old, new FROM changelog WHERE table_name='contacts' AND row_id=? AND field=? "
            "ORDER BY rowid", (cid, field)).fetchall()]


def _set(cid, field, value, **kw):
    return contact_edit.setContactField(USER, cid, field, value, **kw)


@pytest.fixture
def viewer(crm_full):
    webdb.insert("team", {"initials": "VW", "name": "Asha Viewer", "email": VIEWER, "other_emails": "",
                          "discord_id": "", "department": "Operations", "role": "viewer", "active": "1"})
    return VIEWER


# --- one field, nothing else, old value logged ---------------------------------------------------
def test_one_field_changes_and_every_other_stays(crm_full):
    cid = _mk("Asha Example", account="Example Foundation", job_title="Trustee", notes="Met at an event",
              travels_to="Delhi", primary_email="asha@example.org")
    before = dict(_row(cid))
    assert _set(cid, "job_title", "  Programme Director ")["value"] == "Programme Director"
    after = dict(_row(cid))
    assert after.pop("job_title") == "Programme Director" and before.pop("job_title") == "Trustee"
    assert after == before, "a one-field save must never blank the others"
    assert _log(cid, "job_title")[-1] == ("edit", "Trustee", "Programme Director")


def test_every_form_field_can_be_saved(crm_full):
    """Whatever the form offers, the page can save: a field added to the form later is covered too."""
    boss, spouse, cid = _mk("Meera Sample"), _mk("Ravi Test"), _mk("Asha Example")
    special = {"account": "example foundation", "primary_email": "asha@example.org",
               "other_emails": "a@example.com; b@example.com", "linkedin": "linkedin.com/in/asha-example",
               "partner_id": spouse, "ea_to_contact_id": boss, "geoname_id": "Mumbai", "avanti_alum": "1",
               "collaborator": "1", "priority": "H", "owner": "AS", "board_poc": "AS", "institution": "Sample Corp"}
    for f in server.SCHEMA["Contacts"]["fields"]:
        if not f.get("auto"):
            r = _set(cid, f["name"], special.get(f["name"], "Text for " + f["name"]), confirmed=True)
            assert r["ok"], f["name"]
    c = _row(cid)
    assert c["account"] == "Example Foundation" and c["other_emails"] == "a@example.com, b@example.com"
    assert c["linkedin"] == "https://linkedin.com/in/asha-example" and c["geoname_id"].isdigit()
    assert c["partner_id"] == spouse and c["ea_to_contact_id"] == boss and c["institution_id"]
    for f in ("goes_by", "talking_point", "travels_to", "location_note", "education", "work_history",
              "profile_summary", "introduced_by", "notes"):
        assert c[f] == "Text for " + f


def test_saving_the_same_value_logs_nothing(crm_full):
    _set("C-1", "job_title", "Trustee")
    _set("C-1", "job_title", "Trustee")
    assert len(_log("C-1", "job_title")) == 1


# --- who may ------------------------------------------------------------------------------------
def test_a_viewer_is_refused(viewer):
    assert not server._rpc_allowed("setContactField", viewer) and not server._rpc_allowed("getContactChoices", viewer)
    with pytest.raises(Forbidden):
        contact_edit.setContactField(viewer, "C-1", "job_title", "Chair")
    with pytest.raises(Forbidden):
        contact_edit.getContactChoices(viewer)
    assert not (_row("C-1")["job_title"] or "")


def test_fields_off_the_form_are_refused(crm_full):
    for field in ("archived", "phone", "contact_id", "partner", "institution_id", "created_by"):
        with pytest.raises(UserError):
            _set("C-1", field, "1")


def test_phones_never_reach_a_non_admin(crm_full):
    import contact_phones
    contact_phones.setContactPhone(USER, "C-1", "90000 00001")
    page = server.getContactFull("ravi@avantifellows.org", "C-1")
    assert "90000 00001" not in repr(page)
    with pytest.raises(PermissionError):
        contact_phones.getContactPhone("ravi@avantifellows.org", "C-1")
    assert "90000 00001" not in repr(webdb.rows("changelog"))


# --- emails and accounts: the mail follows -------------------------------------------------------
def test_an_email_change_re_files_the_mail(crm_full):
    _seed(webdb)
    webdb.update_fields("contacts", "contact_id", "C-ASHA", {"account": "Acme Trust", "primary_email": "old@example.org",
                                                             "other_emails": ""})
    r = _set("C-ASHA", "primary_email", "asha@example.org")
    assert r["ok"] and r["emails"] > 0
    assert _emails(webdb)["m1"]["matched_account_ids"] == "ACC-ACME"
    assert _set("C-ASHA", "other_emails", "asha.alt@example.net")["emails"] > 0
    assert _emails(webdb)["m2"]["matched_account_ids"] == "ACC-ACME"


def test_an_account_change_re_files_the_mail(crm_full):
    _seed(webdb)
    assert _set("C-ASHA", "account", "acme trust")["emails"] > 0
    assert _row("C-ASHA")["account"] == "Acme Trust"
    assert _emails(webdb)["m1"]["matched_account_ids"] == "ACC-ACME"


def test_set_inline_field_re_files_the_mail_too(crm_full):
    """The bug at the source: primary_email was on the inline whitelist, but nothing re-keyed."""
    _seed(webdb)
    webdb.update_fields("contacts", "contact_id", "C-ASHA", {"account": "Acme Trust", "primary_email": "old@example.org",
                                                             "other_emails": ""})
    server.setInlineField(USER, "contact", "C-ASHA", "primary_email", "asha@example.org")
    assert _emails(webdb)["m1"]["matched_account_ids"] == "ACC-ACME"


def test_other_inline_edits_leave_the_mail_alone(crm_full, monkeypatch):
    monkeypatch.setattr(email_rekey, "rekey", lambda cid: pytest.fail("no address changed"))
    server.setInlineField(USER, "contact", "C-1", "job_title", "Chair")
    _set("C-1", "notes", "Prefers mornings")


def test_unknown_or_archived_account_is_refused_and_an_old_name_survives(crm_full):
    with pytest.raises(UserError, match="No live account"):
        _set("C-1", "account", "Example Foundation, Nowhere Trust")
    webdb.update_fields("contacts", "contact_id", "C-1", {"account": "Gone Trust, Example Foundation"})
    assert _set("C-1", "account", "Gone Trust")["value"] == "Gone Trust", "removing one keeps the other as it was"
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"archived": "1"})
    with pytest.raises(UserError):
        _set("C-1", "account", "Gone Trust, Example Foundation")


def test_an_address_on_another_contact_asks_first(crm_full):
    cid = _mk("Asha Example", primary_email="asha@example.org")
    for field in ("primary_email", "other_emails"):
        r = _set(cid, field, "S@example.org")       # C-1's address, in another case
        assert r["needs_confirm"] and not r["ok"] and "Leela Nair" in r["message"]
    assert _row(cid)["primary_email"] == "asha@example.org" and not _row(cid)["other_emails"]
    assert _set(cid, "other_emails", "s@example.org", confirmed=True)["ok"]
    assert _set(cid, "other_emails", "s@example.org, b@example.com")["ok"], "asked once, not on every later edit"
    webdb.update_fields("contacts", "contact_id", "C-1", {"archived": "1"})
    assert _set(_mk("Ravi Test"), "primary_email", "asha.new@example.org")["ok"]


def test_emails_must_be_addresses(crm_full):
    for field, bad in (("primary_email", "asha at example"), ("other_emails", "a@example.org, nope"),
                       ("primary_email", "a@example.org, b@example.org")):
        with pytest.raises(UserError):
            _set("C-1", field, bad)
    assert _row("C-1")["primary_email"] == "s@example.org"
    assert _set("C-1", "primary_email", "")["value"] == ""


# --- the name -----------------------------------------------------------------------------------
def test_a_rename_carries_tasks_and_the_partners_copy(crm_full):
    spouse = _mk("Ravi Test")
    _set("C-1", "partner_id", spouse)
    mine = server.saveRecord(USER, {"table": "Tasks", "values": {
        "title": "Call", "account": "Example Foundation", "contact": "Leela Nair"}})["id"]
    other = server.saveRecord(USER, {"table": "Tasks", "values": {
        "title": "Call", "account": "Neha Example", "contact": "Leela Nair"}})["id"]
    r = _set("C-1", "full_name", " Leela   Example ")
    assert r["ok"] and r["tasks_carried"] == 1 and r["value"] == "Leela Example"
    assert webdb.one("tasks", "task_id", mine)["contact"] == "Leela Example"
    assert webdb.one("tasks", "task_id", other)["contact"] == "Leela Nair", "another account's namesake"
    assert _row(spouse)["partner"] == "Leela Example"
    assert _log("C-1", "full_name")[-1] == ("edit", "Leela Nair", "Leela Example")
    with pytest.raises(UserError, match="needs a name"):
        _set("C-1", "full_name", "  ")


# --- links to other records ------------------------------------------------------------------------
def test_partner_links_both_ways_and_asks_before_it_creates_or_displaces(crm_full):
    a, b, c = _mk("Asha Example"), _mk("Ravi Test"), _mk("Meera Sample")
    assert _set(a, "partner_id", b)["ok"]
    assert _row(b)["partner_id"] == a and _row(a)["partner"] == "Ravi Test"
    r = _set(c, "partner_id", b)
    assert r["needs_confirm"] and "Asha Example" in r["message"] and _row(b)["partner_id"] == a
    assert _set(c, "partner_id", b, confirmed=True)["ok"]
    assert _row(b)["partner_id"] == c and not _row(a)["partner_id"]
    n = len(webdb.rows("contacts"))
    assert _set(a, "partner_id", "Dev Sample")["needs_confirm"] and len(webdb.rows("contacts")) == n
    made = _set(a, "partner_id", "Dev Sample", confirmed=True)
    assert made["created"] == "Dev Sample" and _row(made["value"])["partner_id"] == a
    with pytest.raises(UserError, match="own partner"):
        _set(a, "partner_id", a)
    assert _set(a, "partner_id", "")["ok"] and not _row(made["value"])["partner_id"]


def test_ea_to_refusals_say_why(crm_full):
    a, b = _mk("Asha Example"), _mk("Ravi Test")
    assert _set(b, "ea_to_contact_id", a)["ea"]["ea_to"]["name"] == "Asha Example"
    with pytest.raises(UserError, match="already this contact's EA"):
        _set(a, "ea_to_contact_id", b)
    assert _log(b, "ea_to_contact_id") == [("edit", "", a)]


def test_a_new_institution_asks_first_and_the_old_one_is_logged(crm_full):
    r = _set("C-1", "institution", "Sample Corp")
    assert r["needs_confirm"] and not webdb.rows("institutions")
    first = _set("C-1", "institution", "Sample Corp", confirmed=True)
    assert first["created"] == "Sample Corp" and _row("C-1")["institution_id"] == first["value"]
    cid = _mk("Asha Example")
    assert _set(cid, "institution", "sample corp") == {"ok": True, "field": "institution",
                                                      "value": first["value"], "created": ""}
    _set("C-1", "institution", "")
    assert not _row("C-1")["institution_id"]
    assert _log("C-1", "institution_id")[-1] == ("set-institution", first["value"], "(cleared)")


# --- values that must be what they claim ---------------------------------------------------------
@pytest.mark.parametrize("typed, stored", [
    ("linkedin.com/in/asha", "https://linkedin.com/in/asha"),
    ("https://in.linkedin.com/in/asha/", "https://in.linkedin.com/in/asha/"),
    ("  www.linkedin.com/in/asha ", "https://www.linkedin.com/in/asha"), ("", "")])
def test_linkedin_is_stored_as_a_link(crm_full, typed, stored):
    assert _set("C-1", "linkedin", typed)["value"] == stored


@pytest.mark.parametrize("bad", ["Asha Example", "javascript:alert(1)", "https://example.com/in/asha",
                                 "https://linkedin.com.example.org/in/a", "linkedin.com", "https://linkedin.com/in/a b",
                                 "javascript://linkedin.com/in/%0aalert(1)", "https://[bad"])
def test_anything_else_is_not_a_linkedin_link(crm_full, bad):
    with pytest.raises(UserError, match="LinkedIn"):
        _set("C-1", "linkedin", bad)


def test_flags_enums_and_places(crm_full):
    for field, bad in (("collaborator", "0"), ("avanti_alum", "yes"), ("priority", "Urgent"),
                       ("geoname_id", "Nowhere At All")):
        with pytest.raises(UserError):
            _set("C-1", field, bad)
    assert _set("C-1", "geoname_id", "Mumbai")["shown"].startswith("Mumbai")
    assert _set("C-1", "geoname_id", "")["shown"] == ""
    assert _set("C-1", "collaborator", "1")["value"] == "1" and _set("C-1", "collaborator", "")["value"] == ""
    assert _row("C-1")["collaborator"] == ""


# --- archive ------------------------------------------------------------------------------------------
def test_archive_and_restore(crm_full):
    server.setArchived(USER, "Contacts", "C-1", True)
    assert _row("C-1")["archived"] == "1" and "Leela Nair" == server.getContactFull(USER, "C-1")["contact"]["full_name"]
    assert _set("C-1", "notes", "Left the foundation")["ok"], "an archived contact's page still edits, as its form did"
    server.setArchived(USER, "Contacts", "C-1", False)
    assert _row("C-1")["archived"] == ""


def test_choices_are_live_accounts_and_institutions(crm_full):
    webdb.update_fields("accounts", "account_id", "ACC-IND-VIVEK", {"archived": "1"})
    _set("C-1", "institution", "Sample Corp", confirmed=True)
    assert contact_edit.getContactChoices(USER) == {"accounts": ["Example Foundation"], "institutions": ["Sample Corp"]}
