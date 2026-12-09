"""Google Contacts → CRM pull (Phase 1): full then incremental sync into the private book, the
expired-sync-token fallback, and the admin-only phone plan built from every book."""
from __future__ import annotations

import json

import pytest

import contact_phones
import google_contacts as gc
import private_contacts as pc
import webdb

EDITOR = "ravi@avanti-staff.test"   # crm_full: an active editor, not an admin
OWNER = "me@example.org"


def person(rn, name="", email="", phone="", deleted=False, crm=False):
    p = {"resourceName": rn, "metadata": {"deleted": True} if deleted else {}}
    if name:
        p["names"] = [{"displayName": name, "givenName": name.split()[0]}]
    if email:
        p["emailAddresses"] = [{"value": email}]
    if phone:
        p["phoneNumbers"] = [{"value": phone}]
    if crm:
        p["clientData"] = [{"key": gc.CRM_KEY, "value": "C-9"}, {"key": gc.CREATED_KEY, "value": "1"}]
    p["memberships"] = [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/abc"}}]
    return p


class _Call:
    def __init__(self, fn):
        self.execute = fn


class FakePeople:
    """Mimics build('people','v1'): connections().list(**kw).execute() and contactGroups()."""

    def __init__(self, full, changes=None, expired=False):
        self.full, self.changes, self.expired, self.calls = full, changes or [], expired, []

    def people(self):
        return self

    def connections(self):
        return self

    def contactGroups(self):
        outer = self

        class G:
            def list(self, **kw):
                return _Call(lambda: {"contactGroups": [
                    {"resourceName": "contactGroups/abc", "formattedName": "Donors"},
                    {"resourceName": "contactGroups/myContacts", "formattedName": "My Contacts"}]})
        return G()

    def list(self, **kw):
        self.calls.append(kw)
        if kw.get("syncToken"):
            if self.expired:
                def boom():
                    raise RuntimeError('{"error": {"status": "FAILED_PRECONDITION", "reason": "EXPIRED_SYNC_TOKEN"}}')
                return _Call(boom)
            return _Call(lambda: {"connections": self.changes, "nextSyncToken": "t2"})
        assert kw.get("requestSyncToken") is True
        return _Call(lambda: {"connections": self.full, "nextSyncToken": "t1"})


def _book(owner=OWNER):
    with webdb._conn() as c:
        return {r["resource_name"]: dict(r) for r in c.execute(
            "SELECT * FROM private_contacts WHERE owner=?", (owner,))}


def test_full_then_incremental(crm_full):
    pc.replace_for_owner(OWNER, [{"first_name": "Old", "last_name": "", "full_name": "Old CSV row",
                                  "org": "", "title": "", "emails": "", "phones": "1", "city": "",
                                  "region": "", "country": "", "notes": "", "labels": ""}])
    svc = FakePeople([person("people/1", "Ada Lovelace", "ada@x.example.com", "+44 20 1"),
                      person("people/2", "Bob Smith", "bob@y.example.com"),
                      person("people/3", "Pushed By CRM", "c@z.example.com", crm=True),
                      person("people/4")])          # empty: skipped
    with webdb._conn() as c:   # a non-Google import in the same book must survive a full pull
        pc.insert(c, OWNER, {"first_name": "Li", "last_name": "", "full_name": "LinkedIn Lead", "org": "",
                             "title": "", "emails": "li@l.example.com", "phones": "", "city": "", "region": "",
                             "country": "", "notes": "", "labels": ""}, "linkedin-bayarea")
    out = gc.pull(svc, OWNER)
    book = _book()
    assert out["mode"] == "full" and set(book) == {"people/1", "people/2", ""}   # CSV row superseded
    assert book[""]["source"] == "linkedin-bayarea"
    assert book["people/1"]["labels"] == "Donors" and book["people/1"]["source"] == "google-api"

    svc.changes = [person("people/1", "Ada King", "ada@x.example.com", "+44 20 1"),   # edited
                   person("people/2", deleted=True),                         # deleted
                   person("people/5", "New Person", "new@n.example.com")]            # added
    out = gc.pull(svc, OWNER)
    book = _book()
    assert out == {"mode": "incremental", "contacts": 3, "changed": 2, "deleted": 1}
    assert set(book) == {"people/1", "people/5", ""} and book["people/1"]["full_name"] == "Ada King"
    assert svc.calls[-1]["syncToken"] == "t1"
    with webdb._conn() as c:
        assert tuple(c.execute("SELECT sync_token, status FROM google_sync_state WHERE owner=?",
                               (OWNER,)).fetchone()) == ("t2", "ok")


def test_expired_sync_token_falls_back_to_a_full_pull(crm_full):
    svc = FakePeople([person("people/1", "Ada", "ada@x.example.com")])
    gc.pull(svc, OWNER)
    svc.expired = True
    svc.full = [person("people/1", "Ada", "ada@x.example.com"), person("people/6", "Cy", "cy@c.example.com")]
    assert gc.pull(svc, OWNER)["mode"] == "full"
    assert set(_book()) == {"people/1", "people/6"}


def test_other_errors_are_loud(crm_full):
    class Broken(FakePeople):
        def list(self, **kw):
            def boom():
                raise RuntimeError("403 insufficient scope")
            return _Call(boom)
    with pytest.raises(RuntimeError, match="insufficient scope"):
        gc.pull(Broken([]), OWNER)


def test_search_spans_the_callers_identities_only(crm_full):
    gc.pull(FakePeople([person("people/1", "Ada Lovelace", "ada@x.example.com")]), "me.alt@gmail.example.com")
    assert pc.search({OWNER, "me.alt@gmail.example.com"}, "ada")["total"] == 1
    assert pc.search(OWNER, "ada")["total"] == 0
    assert pc.search({"someone@example.org"}, "ada")["results"] == []


def test_phone_plan_adds_from_every_book_never_replaces(crm_full):
    # C-1 (s@example.org) already has one number; two people's books know it, with one new number
    contact_phones.store("C-1", "+91 90000 00080", crm_full.user)
    gc.pull(FakePeople([person("people/1", "Steven", "S@example.org", "90000 00080 · +1 415 555 0100")]), OWNER)
    gc.pull(FakePeople([person("people/9", "Steve M", "s@example.org", "+14155550100")]), EDITOR)
    dry = gc.bookPhonesPlan(crm_full.user)
    assert dry["applied"] is False and dry["contacts"] == 1 and dry["numbers"] == 1
    item = dry["plan"][0]
    assert item["contact_id"] == "C-1" and item["add"] == "+1 415 555 0100" and item["books"] == 2
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == "+91 90000 00080"   # dry run wrote nothing

    gc.bookPhonesPlan(crm_full.user, apply=True)
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == "+91 90000 00080, +1 415 555 0100"
    assert gc.bookPhonesPlan(crm_full.user)["contacts"] == 0     # idempotent


def test_phone_plan_and_status_are_admin_only(crm_full):
    with pytest.raises(PermissionError):
        gc.bookPhonesPlan(EDITOR)
    with pytest.raises(PermissionError):
        gc.contactsSyncStatus(EDITOR)


def test_scope_detection_and_decline(crm_full, tmp_path):
    t = tmp_path / "token_x.json"
    t.write_text(json.dumps({"scopes": ["https://www.googleapis.com/auth/gmail.readonly"]}))
    assert not gc.has_scope(str(t))
    t.write_text(json.dumps({"scopes": [gc.SCOPE]}))
    assert gc.has_scope(str(t))
    assert not gc.declined(OWNER)
    gc.declineContacts(OWNER)
    assert gc.declined(OWNER) and gc.declined(OWNER.upper())


def test_kill_switch(crm_full, monkeypatch):
    monkeypatch.setattr(gc, "tokens", lambda: pytest.fail("must not look for tokens when disabled"))
    webdb.config_set("google_sync_disabled", "1")
    assert gc.sync_all() == 0


def test_phone_plan_skips_a_book_entry_matching_two_crm_contacts(crm_full):
    # a family card carrying both partners' emails must not hand its numbers to either of them
    webdb.insert("contacts", {"contact_id": "C-2", "account": "Example Foundation",
                              "full_name": "Partner Person", "primary_email": "p@home.example.com",
                              "created_by": "test", "created_at": webdb.now_iso()})
    gc.pull(FakePeople([{**person("people/1", "The Family", "s@example.org", "+91 90000 00001"),
                         "emailAddresses": [{"value": "s@example.org"}, {"value": "p@home.example.com"}]},
                        person("people/2", "Partner Person", "p@home.example.com", "+91 90000 00002")]), OWNER)
    plan, ambiguous = gc.phone_plan()
    assert [(p["contact_id"], p["add"]) for p in plan] == [("C-2", "+91 90000 00002")]
    assert ambiguous == [{"contacts": [("C-1", "Leela Nair"), ("C-2", "Partner Person")]}]
    assert gc.bookPhonesPlan(crm_full.user)["ambiguous"] == ambiguous
