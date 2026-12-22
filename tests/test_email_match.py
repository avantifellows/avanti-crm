"""An email domain says where a person works; the account needs something clearer (email_match.py)."""
import pandas as pd
import pytest

import calendar_match
import email_match as em
import link_orphan_contacts
import link_profiles
import server
import webdb
from tests.conftest import USER

CO = "Example Foundation"


def _mk(name, **v):
    return server.saveRecord(USER, {"table": "Contacts", "values": {"full_name": name, **v}})["id"]


def _c(cid):
    return webdb.one("contacts", "contact_id", cid)


@pytest.fixture
def co(crm_full):
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"domain": "example.org"})
    return webdb.one("accounts", "account_id", "ACC-EXAMPLE")


def _placer(mail=()):
    return em.Placer(webdb.rows("accounts"), webdb.rows("contacts"), list(mail))


MAIL = [{"sender": "Asha <asha@example.org>", "to_recipients": "owner@avantifellows.org", "cc_recipients": "ravi@example.org"}]


def test_a_domain_alone_gives_the_institution(co):
    got = _placer().place("asha@example.org", co)
    assert got["account"] == "" and got["institution"]


def test_a_colleague_on_the_same_mail_or_meeting_gives_the_account(co):
    _mk("Ravi Test", account=CO, primary_email="ravi@example.org")
    assert _placer(MAIL).place("asha@example.org", co)["account"] == CO
    assert _placer().place("asha@example.org", co, beside=["ravi@example.org"])["account"] == CO
    assert _placer(MAIL).place("someone@example.org", co)["account"] == "", "only for who was on it"


def test_not_at_a_company_whose_people_give_themselves(co):
    _mk("Ravi Test", account=CO, primary_email="ravi@example.org")
    webdb.insert("institutions", {"institution_id": "INST-EX", "legal_name": "Example Group", "domain": "example.org"})
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"institution_id": "INST-EX"})
    webdb.insert("accounts", {"account_id": "ACC-IND", "account_name": "Meera Sample", "type": "Individual",
                              "institution_id": "INST-EX"})
    co = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    p = _placer(MAIL)
    assert p.employers == {"ACC-EXAMPLE"}
    assert p.place("asha@example.org", co) == {"account": "", "institution": "Example Group", "why": "institution"}
    assert p.place("asha@example.org", co, named=True)["account"] == CO, "a meeting titled with its name is about it"


def test_free_mail_and_no_match_give_nothing(co):
    p = _placer()
    assert p.place("asha@gmail.com")["institution"] == p.place("a@unknown.test")["institution"] == ""
    assert p.place("a@gmail.com", co, named=True) == {"account": CO, "institution": "", "why": "title"}


def test_the_nightly_job_links_the_institution_making_it_once(co):
    a, b = _mk("Asha Example", primary_email="asha@example.org"), _mk("Kiran Test", primary_email="kiran@example.org")
    before = len(webdb.rows("institutions"))
    dry = link_orphan_contacts.run()
    assert dry["institution"] >= 2 and not _c(a)["institution_id"], "the preview writes nothing"
    link_orphan_contacts.run(apply=True)
    iid = _c(a)["institution_id"]
    assert iid and iid == _c(b)["institution_id"] == webdb.one("accounts", "account_id", "ACC-EXAMPLE")["institution_id"]
    assert not _c(a)["account"] and len(webdb.rows("institutions")) == before + 1
    assert link_orphan_contacts.run(apply=True)["institution"] == 0, "a second run has nothing to do"


def test_an_institution_a_person_chose_is_kept(co):
    webdb.insert("institutions", {"institution_id": "INST-Z", "legal_name": "Sample Corp", "domain": ""})
    cid = _mk("Asha Example", primary_email="asha@example.org")
    server.setContactInstitution(USER, cid, "INST-Z")
    link_orphan_contacts.run(apply=True)
    assert _c(cid)["institution_id"] == "INST-Z"


# --- filing mail and meetings -----------------------------------------------------------------------
def _accts(**extra):
    return pd.DataFrame([{"account_id": "CO", "account_name": "Acme", "account_type": "Corporate", "domain": "acme.test", "institution_id": "I"},
                         {"account_id": "P", "account_name": "Asha Example", "account_type": "Individual", "domain": None, **extra}])


def test_mail_files_by_domain_except_at_an_employer_of_donors():
    e2a = {"ravi@acme.test": "CO", "meera@acme.test": "CO", "asha@acme.test": "P"}
    assert link_profiles.build_domain_map(_accts(institution_id=None), e2a)[0] == {"acme.test": "CO"}
    dmap, shared = link_profiles.build_domain_map(_accts(institution_id="I"), e2a)
    assert dmap == {} and "acme.test" in shared


def test_a_meeting_there_needs_one_of_its_own_contacts():
    ev = {"attendees": [{"email": "ravi@acme.test"}, {"email": "owner@avantifellows.org"}]}
    live, team = {"CO": [{"grant_id": "G", "fr_poc": "AS"}]}, {"owner@avantifellows.org": "AS"}
    assert calendar_match.match_event(ev, {}, live, team) is None
    assert calendar_match.match_event(ev, {}, live, team, {"ravi@acme.test": "CO"})["account_id"] == "CO"
