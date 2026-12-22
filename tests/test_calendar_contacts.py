"""Calendar → contacts, account domains learnt from contacts, and the overlay precedence fix.

A corporate funder (Oct 2026): the team met them by calendar invite; the CRM added no
people and no emails, because contacts only came from email and the account had no domain."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import account_domains  # noqa: E402
import calendar_ingest  # noqa: E402
import link_orphan_contacts  # noqa: E402
import person_gate  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def gate_keeps_all(monkeypatch):
    # The real gate asks the LLM about inconclusive addresses; offline, keep everyone.
    monkeypatch.setattr(person_gate, "screen", lambda cands, webdb=None: ({e: "test" for e in cands}, {}))


def _contact(email):
    return next((c for c in webdb.rows("contacts") if (c.get("primary_email") or "").lower() == email), None)


def _meeting(title, *emails, attendees_named=None):
    att = [{"email": e, "name": (attendees_named or {}).get(e, "")} for e in emails]
    return {"id": "X", "summary": title, "start": "2026-10-01T10:00:00+00:00",
            "end": "2026-10-01T11:00:00+00:00", "attendees": att}


def test_outside_attendees_of_a_team_meeting_become_contacts(crm_full, gate_keeps_all):
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"domain": "example.org"})
    ev = _meeting("Example review", "owner@avantifellows.org", "steve@example.org", "pat@newco.test",
                  "friend@gmail.com", "room-1@resource.calendar.google.com",
                  attendees_named={"steve@example.org": "Steve Rao"})
    res = calendar_ingest.contacts_from_events("system", [ev])
    steve = _contact("steve@example.org")
    assert steve["full_name"] == "Steve Rao"
    assert not (steve["account"] or "")                     # a domain says where he works, not more
    assert webdb.one("institutions", "institution_id", steve["institution_id"])["legal_name"] == "Example Foundation"
    assert not (_contact("pat@newco.test")["account"] or "")             # unknown org → unlinked
    assert _contact("friend@gmail.com") is None                        # personal guest skipped
    assert _contact("room-1@resource.calendar.google.com") is None      # a room is not a person
    assert res["contacts_added"] == 2 and res["linked"] == 0             # the team member isn't added


def test_a_guest_beside_a_contact_of_the_account_joins_it(crm_full, gate_keeps_all):
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"domain": "example.org"})
    server.saveRecord("system", {"table": "Contacts", "values": {
        "full_name": "Ravi Test", "primary_email": "ravi@example.org", "account": "Example Foundation"}})
    calendar_ingest.contacts_from_events("system", [_meeting(
        "Quarterly review", "owner@avantifellows.org", "ravi@example.org", "steve@example.org")])
    assert _contact("steve@example.org")["account"] == "Example Foundation"


def test_the_meeting_title_names_the_account_when_the_domain_is_unknown(crm_full, gate_keeps_all):
    acc = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    ev = _meeting(f"{acc['account_name']} <> Avanti Fellows", "owner@avantifellows.org", "ana@acme-rt.com")
    calendar_ingest.contacts_from_events("system", [ev])
    assert _contact("ana@acme-rt.com")["account"] == acc["account_name"]


def test_meetings_without_the_team_or_too_big_add_nobody(crm_full, gate_keeps_all):
    no_team = _meeting("External", "a@x-corp.test", "b@y-corp.test")
    big = _meeting("Webinar", "owner@avantifellows.org", *[f"p{i}@crowd.org" for i in range(20)])
    res = calendar_ingest.contacts_from_events("system", [no_team, big])
    assert res["contacts_added"] == 0


def test_an_existing_contact_is_never_touched(crm_full, gate_keeps_all):
    calendar_ingest.contacts_from_events("system", [_meeting("t", "owner@avantifellows.org", "pat@newco.test")])
    n = len(webdb.rows("contacts"))
    calendar_ingest.contacts_from_events("system", [_meeting("t", "owner@avantifellows.org", "pat@newco.test")])
    assert len(webdb.rows("contacts")) == n


def test_the_first_runs_mistakes_are_not_repeated():
    """2026-10-05: the first run gave 37 individual donors their employer's domain, Google a
    bounce subdomain, and two organisations a stray single contact's domain."""
    accts = [{"account_id": "I1", "account_name": "Kiran Test", "type": "Individual", "domain": ""},
             {"account_id": "G", "account_name": "Google", "type": "Corporate", "domain": ""},
             {"account_id": "AG", "account_name": "Example Global Management", "type": "Corporate", "domain": ""},
             {"account_id": "P", "account_name": "Meera Sample", "type": "Foundation", "domain": ""},
             {"account_id": "Q", "account_name": "Acme Research and Technologies", "type": "Corporate", "domain": ""},
             {"account_id": "GS", "account_name": "Sample Capital", "type": "Corporate", "domain": ""}]
    contacts = [{"contact_id": "c1", "account": "Kiran Test", "primary_email": "t@ibm.test"},
                {"contact_id": "c2", "account": "Google", "primary_email": "comments-noreply@docos.bounces.google.com"},
                {"contact_id": "c3", "account": "Example Global Management", "primary_email": "x@projectz.test"},
                {"contact_id": "c4", "account": "Meera Sample", "primary_email": "r@aol.com"},
                {"contact_id": "c5", "account": "Acme Research and Technologies", "primary_email": "e@acme-rt.com"},
                {"contact_id": "c6", "account": "Sample Capital", "primary_email": "a@gs.test"},
                {"contact_id": "c7", "account": "Sample Capital", "primary_email": "b@gs.test"}]
    got = account_domains.inferred(accts, contacts, {"gmail.com", "google.com"})
    # Acme is recognisable from its name; gs.test isn't, but two contacts agree on it.
    assert got == {"Q": "acme-rt.com", "GS": "gs.test"}


def test_undo_blanks_only_the_batch_the_rules_now_reject(crm_full, monkeypatch):
    monkeypatch.setattr(server, "_is_admin", lambda u: True)
    webdb.insert("accounts", {"account_id": "ACC-IND-T", "account_name": "Kiran Test", "type": "Individual",
                              "domain": "ibm.test", "archived": ""})
    webdb.insert("accounts", {"account_id": "ACC-ART", "account_name": "Acme Research and Technologies",
                              "type": "Corporate", "domain": "acme-rt.com", "archived": ""})
    webdb.insert("contacts", {"contact_id": "C-T", "account": "Kiran Test", "primary_email": "t@ibm.test"})
    webdb.insert("contacts", {"contact_id": "C-Q", "account": "Acme Research and Technologies",
                              "primary_email": "e@acme-rt.com"})
    for aid, d in (("ACC-IND-T", "ibm.test"), ("ACC-ART", "acme-rt.com")):
        webdb.log_change("accounts", aid, "edit", "owner@x", [{"field": "domain", "old": "", "new": d}])
    batch = webdb.rows("changelog", "row_id='ACC-ART' AND field='domain'")[0]["ts"][:16]
    dry = account_domains.undoLearntDomains("owner@x", batch)
    assert dry["undo"] == 1 and dry["rows"] == ["Kiran Test → ibm.test"]
    assert webdb.one("accounts", "account_id", "ACC-IND-T")["domain"] == "ibm.test"   # dry run wrote nothing
    account_domains.undoLearntDomains("owner@x", batch, apply=True)
    assert webdb.one("accounts", "account_id", "ACC-IND-T")["domain"] == ""
    assert webdb.one("accounts", "account_id", "ACC-ART")["domain"] == "acme-rt.com"


def test_a_domain_is_learnt_only_when_the_contacts_agree():
    accts = [{"account_id": "A1", "account_name": "Acme", "domain": ""},
             {"account_id": "A2", "account_name": "Mixed", "domain": ""},
             {"account_id": "A3", "account_name": "Typed", "domain": "typed.test"},
             {"account_id": "A4", "account_name": "Taken", "domain": ""}]
    contacts = [{"account": "Acme", "primary_email": "a@acme-rt.com"},
                {"account": "Acme", "primary_email": "b@gmail.com"},        # free-mail ignored
                {"account": "Mixed", "primary_email": "a@one.test"},
                {"account": "Mixed", "primary_email": "b@two.test"},         # disagree → nothing
                {"account": "Typed", "primary_email": "x@other.test"},       # typed domain kept
                {"account": "Taken", "primary_email": "y@typed.test"},       # another account's
                {"account": "Acme, Mixed", "primary_email": "z@three.test"}]  # multi-account contact
    got = account_domains.inferred(accts, contacts, {"gmail.com"})
    assert got == {"A1": "acme-rt.com"}


def test_persist_writes_the_live_account_and_logs_it(crm_full):
    webdb.insert("accounts", {"account_id": "ACC-ART", "account_name": "Acme Research & Technologies",
                              "domain": "", "archived": ""})
    server.saveRecord("system", {"table": "Contacts", "values": {
        "full_name": "Ana A", "primary_email": "ana@acme-rt.com", "account": "Acme Research & Technologies"}})
    res = account_domains.persist("system")
    assert webdb.one("accounts", "account_id", "ACC-ART")["domain"] == "acme-rt.com"
    assert "Acme Research & Technologies → acme-rt.com" in res["examples"]
    assert any(r.get("row_id") == "ACC-ART" and r.get("field") == "domain"
               for r in webdb.rows("changelog"))


def test_a_typed_domain_beats_a_blank_nightly_snapshot(crm_full, monkeypatch):
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"domain": "typed.test"})
    monkeypatch.setattr(server, "_overlay_map", lambda t: {"ACC-EXAMPLE": {"domain": "", "summary": "S"}}
                        if t == "accounts" else {})
    a = next(r for r in server._rows("accounts") if r["account_id"] == "ACC-EXAMPLE")
    assert a["domain"] == "typed.test" and a["summary"] == "S"     # other overlays still apply


def test_a_hyphenated_domain_links_on_its_first_word():
    accts = [{"account_name": "Acme Research & Technologies", "domain": ""},
             {"account_name": "Example", "domain": ""}]
    cands, why = link_orphan_contacts.find_account("ana@acme-rt.com", accts)
    assert [a["account_name"] for a in cands] == ["Acme Research & Technologies"] and why == "domain_head_word"
