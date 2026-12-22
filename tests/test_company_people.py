"""People at a company who are prospects themselves (company_people.py): their own account, linked to
the company's institution, and their tasks on it. Fake names only (public repo)."""
import json
import pathlib
import shutil
import subprocess

import pytest

import account_people
import company_people as cp
import giving_history
import link_orphan_contacts
import server
import webdb
from apierrors import Forbidden, UserError
from tests.conftest import USER

CO = "Example Foundation"      # conftest's ACC-EXAMPLE


def _mk(table, **values):
    return server.saveRecord(USER, {"table": table, "values": values})["id"]


def _c(cid):
    return webdb.one("contacts", "contact_id", cid)


def _t(tid):
    return webdb.one("tasks", "task_id", tid)


@pytest.fixture
def asha(crm_full):
    """Asha works at the company; the company is at an institution and has owners."""
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE",
                        {"institution_id": "INST-EX", "domain": "example.org", "fr_poc": "TM-1", "board_poc": "TM-2"})
    webdb.insert("institutions", {"institution_id": "INST-EX", "legal_name": "Example Group", "domain": "example.org"})
    return _mk("Contacts", full_name="Asha Example", account=CO, primary_email="asha@example.org")


# --- the button ----------------------------------------------------------------------------------
def test_the_plan_writes_nothing(asha):
    _mk("Tasks", title="Call Asha Example about mentoring", account=CO, assignee="AS")
    before = (len(webdb.rows("accounts")), len(webdb.rows("changelog")))
    p = cp.makeIndividualAccount(USER, asha)
    assert p["needs_confirm"] and p["name"] == "Asha Example" and p["institution"] == "Example Group"
    assert [t["title"] for t in p["tasks"]] == ["Call Asha Example about mentoring"] and p["keep"] is False
    assert (len(webdb.rows("accounts")), len(webdb.rows("changelog"))) == before


def test_it_makes_the_account_and_moves_the_person_and_their_tasks(asha):
    mine = _mk("Tasks", title="Send the note", contact="Asha Example", account=CO, assignee="AS")
    named = _mk("Tasks", title="Asha Example: set up a call", account=CO, assignee="AS")
    other = _mk("Tasks", title="Send the board paperwork", account=CO, assignee="AS")
    grant = _mk("Tasks", title="Ask Asha Example for the UC", account=CO, assignee="AS")
    webdb.update_fields("tasks", "task_id", grant, {"grant": "Some Grant"})
    r = cp.makeIndividualAccount(USER, asha, confirm=True)
    a = webdb.one("accounts", "account_id", r["account_id"])
    assert (a["account_name"], a["type"], a["institution_id"]) == ("Asha Example", "Individual", "INST-EX")
    assert (a["fr_poc"], a["board_poc"]) == ("TM-1", "TM-2")
    assert _c(asha)["account"] == "Asha Example" and _c(asha)["institution_id"] == "INST-EX"
    assert _t(mine)["account"] == _t(named)["account"] == "Asha Example" and r["tasks_moved"] == 2
    assert _t(other)["account"] == _t(grant)["account"] == CO, "the company's own work stays with it"


def test_an_unticked_task_stays_and_a_grant_contact_can_stay_too(asha):
    tid = _mk("Tasks", title="Asha Example: reports", account=CO, assignee="AS")
    account_people.setAccountPerson(USER, "ACC-EXAMPLE", asha, "decision_maker")
    assert cp.makeIndividualAccount(USER, asha)["keep"] is True, "someone with a role there stays by default"
    cp.makeIndividualAccount(USER, asha, name="Asha & Ravi Example", task_ids=[], confirm=True)
    assert _c(asha)["account"] == f"Asha & Ravi Example, {CO}"     # her own first: her mail files there
    assert _t(tid)["account"] == CO


def test_an_account_she_already_has_is_used_not_doubled(asha):
    have = _mk("Accounts", account_name="Asha Example", type="Individual")
    assert cp.makeIndividualAccount(USER, asha)["existing"] == have
    r = cp.makeIndividualAccount(USER, asha, confirm=True)
    assert r["account_id"] == have and _c(asha)["account"] == "Asha Example"
    assert webdb.one("accounts", "account_id", have)["institution_id"] == "INST-EX"
    with pytest.raises(UserError, match="already has an individual account"):
        cp.makeIndividualAccount(USER, asha, confirm=True)


def test_a_company_with_no_institution_gets_one(crm_full):
    cid = _mk("Contacts", full_name="Ravi Test", account=CO)
    r = cp.makeIndividualAccount(USER, cid, confirm=True)
    iid = webdb.one("accounts", "account_id", r["account_id"])["institution_id"]
    assert iid and iid == webdb.one("accounts", "account_id", "ACC-EXAMPLE")["institution_id"] == _c(cid)["institution_id"]


def test_refusals(asha, monkeypatch):
    with pytest.raises(UserError, match="not a person"):
        cp.makeIndividualAccount(USER, asha, name=CO, confirm=True)
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(Forbidden):
        cp.makeIndividualAccount("viewer@example.org", asha)


# --- a new task goes where the person is ------------------------------------------------------------
def test_a_new_task_about_someone_with_their_own_account_goes_there(asha):
    cp.makeIndividualAccount(USER, asha, confirm=True)
    r = server.saveRecord(USER, {"table": "Tasks", "values": {"title": "Call", "contact": "Asha Example",
                                                              "account": CO, "assignee": "AS"}})
    assert r["moved_to"] == "Asha Example" == _t(r["id"])["account"]
    plain = server.saveRecord(USER, {"table": "Tasks", "values": {"title": "Call", "account": CO, "assignee": "AS"}})
    assert plain["moved_to"] == "" and _t(plain["id"])["account"] == CO


def test_it_stays_for_a_grant_or_someone_who_still_works_with_the_company(asha):
    cp.makeIndividualAccount(USER, asha, confirm=True)
    f = {"account": CO, "contact": "Asha Example"}
    assert cp.task_account(f) == "Asha Example"
    assert cp.task_account({**f, "grant": "Some Grant"}) == CO
    server.assignContact(USER, asha, CO)
    assert cp.task_account(f) == CO
    assert cp.task_account({"account": "", "contact": "Asha Example"}) == ""


# --- the company page ------------------------------------------------------------------------------
def test_the_company_page_lists_its_people_and_a_person_page_does_not(asha):
    tid = _mk("Tasks", title="Asha Example: call", account=CO, deadline="2026-12-30", assignee="AS")
    aid = cp.makeIndividualAccount(USER, asha, confirm=True)["account_id"]
    lead = _mk("Contacts", full_name="Cold Lead")
    server.setContactInstitution(USER, lead, "INST-EX")
    i = server.getDonorFull(USER, "ACC-EXAMPLE")["institution"]
    assert i["no_account"] == 1 and i["member_count"] == 1
    assert i["people"] == [{"account_id": aid, "account_name": "Asha Example", "fr_poc": "TM-1", "stage": "Contact",
                            "next_step": {"task_id": tid, "title": "Asha Example: call", "deadline": "2026-12-30",
                                          "assignee": "AS"}}]
    assert i["people"][0]["next_step"] == giving_history.next_steps(webdb.rows("accounts"), {aid})[aid]
    mine = server.getDonorFull(USER, aid)["institution"]
    assert mine["legal_name"] == "Example Group" and mine["people"] == []


def test_the_contact_page_knows_which_account_is_theirs(asha):
    assert [a["type"] for a in server.getContactFull(USER, asha)["accounts"]] == [
        webdb.one("accounts", "account_id", "ACC-EXAMPLE")["type"]]
    cp.makeIndividualAccount(USER, asha, confirm=True)
    assert [a["type"] for a in server.getContactFull(USER, asha)["accounts"]] == ["Individual"]


# --- taken off stays off ----------------------------------------------------------------------------
def test_taken_off_follows_the_last_change(asha):
    server.unassignContact(USER, asha, CO)
    assert (asha, CO) in cp.taken_off()
    server.assignContact(USER, asha, CO)
    assert (asha, CO) not in cp.taken_off()


def test_the_nightly_job_never_puts_someone_back(asha):
    webdb.insert("emails", {"message_id": "m1", "sender": "asha@example.org", "to_recipients": "ravi@example.org"}) \
        if webdb.has_table("emails") else None
    _mk("Contacts", full_name="Ravi Test", account=CO, primary_email="ravi@example.org")
    server.unassignContact(USER, asha, CO)
    link_orphan_contacts.run(apply=True)
    assert not _c(asha)["account"] and _c(asha)["institution_id"] == "INST-EX"


# --- the card and the dialog, under node --------------------------------------------------------------
MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_card():
    js = r"""
var window=globalThis;function esc(s){return String(s==null?'':s).replace(/</g,'&lt;');}var aesc=esc;
function _aHead(t,s){return '<h>'+t+'|'+s+'</h>';}function _stageChip(s){return '['+s+']';}function _who(x){return x||'';}
""" + (MODS / "ui_table.js").read_text() + (MODS / "company_people.js").read_text() + r"""
var p={institution:{institution_id:'I',legal_name:'Example Group',no_account:2,people:[
 {account_id:'A1',account_name:'Asha <Example>',stage:'Pipeline',fr_poc:'AS',next_step:{title:'Call her',deadline:'2026-12-30'}},
 {account_id:'A2',account_name:'Ravi Test',stage:'Contact',fr_poc:'',next_step:null}]}};
console.log(JSON.stringify([_companyPeopleCard(p),_companyPeopleCard({institution:null}),
  _companyPeopleCard({institution:{people:[],no_account:0}})]));
"""
    out = subprocess.run(["node", "-"], input=js, capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    card, none, empty = json.loads(out.stdout)
    for want in ("Asha &lt;Example>", "[Pipeline]", "Call her", "2026-12-30", "None", "2 more contacts at Example Group"):
        assert want in card, want
    assert none == empty == ""
