"""Contact-field hygiene + the person gate.

These pin BOTH directions on purpose. The first cut of the name cleaner dropped
initials and re-cased everything, which would have corrupted 230 real contacts
('Ravi G Test' -> 'Ravi'); the first cut of the org rule let jammed compounds
through. A regression either way is silent and ships to donors.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contact_hygiene as H  # noqa: E402
import person_gate  # noqa: E402


def test_clean_full_name_preserves_initials_and_casing():
    for name in ("Ravi G Test", "Dev R Sample", "Bela Bose", "Sana van der Test",
                 "Tara G Bose", "Isha P Gill", "Hari and Sample"):
        assert H.clean_full_name(name)[0] == name, name


def test_clean_full_name_removes_only_mechanical_noise():
    assert H.clean_full_name("Ravi  Sample")[0] == "Ravi Sample"
    assert H.clean_full_name("Asha Test2")[0] == "Asha Test"
    assert H.clean_full_name("Kiran Example1")[0] == "Kiran Example"
    # a base32 token is not a name
    assert H.clean_full_name(
        "2 Geytgmzzgiztcnbxgaytcmzthf4rwqp5eowl44oxwnwsnyd7xsol2lhox5ta2a3zfmlkflyv3hii6"
    )[0] == "2"


def test_quotes_around_a_whole_name_go_and_apostrophes_stay():
    for raw in ("'Asha Example'", '"Asha Example"', "\u2018Asha Example\u2019", "\u201cAsha Example\u201d",
                " 'Asha Example' ", "\"'Asha Example'\""):
        assert H.unquote_name(raw) == "Asha Example", raw
    for name in ("O'Brien", "Rohan D'Souza", "'Kiran", "Kiran'", "'", ""):
        assert H.unquote_name(name) == name.strip(), name                  # no matching pair: untouched
    assert H.clean_full_name("'Meera Sample'") == ("Meera Sample", "quotes")


def test_a_contact_is_never_stored_with_its_name_in_quotes():
    import webdb                       # this module's own temp DB (conftest _module_db)
    webdb.ensure_schema()
    webdb.insert("contacts", {"contact_id": "C-q1", "full_name": "'Ravi Test'", "account": ""})
    assert webdb.one("contacts", "contact_id", "C-q1")["full_name"] == "Ravi Test"


def test_looks_mangled_catches_jammed_domain_stems():
    for org, dom in (("Acmetrusts", "acmetrusts.org"),
                     ("Samplealliance", "samplealliance.net"),
                     ("Povertyactionlab", "povertyactionlab.org"),
                     ("Acmejobsnetwork", "acmejobsnetwork.org"),
                     ("Exampleunstoppable", "exampleunstoppable.org")):
        assert H.looks_mangled(org, f"x@{dom}"), org


def test_looks_mangled_leaves_real_brands_alone():
    # 'Salesforce' and 'Samplerock' are 10 chars, exactly where a length-only rule breaks
    for org, dom in (("Google", "google.com"), ("Microsoft", "microsoft.com"),
                     ("Examplify", "examplify.com"), ("Salesforce", "salesforce.com"),
                     ("Samplerock", "samplerock.com"), ("IBM", "ibm.com"),
                     ("Acmeedge", "acmeedge.com")):
        assert not H.looks_mangled(org, f"x@{dom}"), org


def test_split_for_mailchimp_never_invents_a_surname():
    first, middle, last, flag = H.split_for_mailchimp("Hari S")
    assert (first, last) == ("Hari", "")      # lone initial is unusable as Last Name
    assert "initial-only" in flag
    first, _, last, flag = H.split_for_mailchimp("Ravi Test37")
    assert (first, last) == ("Ravi", "Test") and "digits-stripped" in flag


def test_person_gate_rule_rejects_non_people_without_an_llm():
    verdict, reason = person_gate.rule_verdict("hr@acme-advisory.example.in", 4, "Grant proposal")
    assert verdict is False and reason.startswith("rule:role")
    verdict, _ = person_gate.rule_verdict("abcxyz@12345678.brevosend.com", 3, "donation")
    assert verdict is False


def test_person_gate_needs_participants_and_work_context():
    # a real-looking human address on a fundraising thread with several people → create
    assert person_gate.rule_verdict(
        "tara@samplefoundation.test", 3, "Re: Grant proposal for FY27")[0] is True
    # same address, a 270-recipient blast → not a relationship
    assert person_gate.rule_verdict(
        "tara@samplefoundation.test", 270, "Provident Fund")[0] is False
    # clearly not work → rejected
    assert person_gate.rule_verdict(
        "tara@samplefoundation.test", 3, "Your order has shipped")[0] is False
    # ambiguous → defer to the LLM rather than guess
    assert person_gate.rule_verdict("tara@samplefoundation.test", 3, "Hello")[0] is None


def test_promote_discoveries_screens_non_people(tmp_path, monkeypatch):
    """promoteDiscoveries is the SECOND contact-creation path. It used to create a
    contact for any discovery with an unseen email, so shared mailboxes and campaign
    senders became 'donors'. The gate must block them there too, while a real person in
    the same batch still gets through.

    `discoveries` is a datastore (parquet) table, not sqlite, so _rows is stubbed —
    this test is about the gate decision, not about storage.
    """
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(tmp_path / "crm.sqlite"))
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "crm.sqlite"), raising=False)
    webdb.ensure_schema()
    import server

    discoveries = [
        {"discovery_id": "contact:hr@acme-advisory.example.in", "kind": "contact", "name": "Hr",
         "detail": "hr@acme-advisory.example.in", "why": "Grant proposal follow-up", "status": "new"},
        {"discovery_id": "contact:abcxyz@12345678.brevosend.com", "kind": "contact",
         "name": "Abcxyz", "detail": "abcxyz@12345678.brevosend.com",
         "why": "Grant proposal follow-up", "status": "new"},
        {"discovery_id": "contact:tara@samplefoundation.test", "kind": "contact",
         "name": "Noor Example", "detail": "tara@samplefoundation.test",
         "why": "Grant proposal follow-up", "status": "new"},
    ]

    def fake_rows(table, *a, **kw):
        return discoveries if table == "discoveries" else []
    monkeypatch.setattr(server, "_rows", fake_rows)

    created = []
    monkeypatch.setattr(server, "saveRecord",
                        lambda user, payload: created.append(payload["values"]["primary_email"]))
    monkeypatch.setattr(server, "createTask", lambda user, payload: None)

    res = server.promoteDiscoveries("system")
    assert "hr@acme-advisory.example.in" not in created
    assert "abcxyz@12345678.brevosend.com" not in created
    assert "tara@samplefoundation.test" in created
    assert res["rejected_not_person"] >= 2
