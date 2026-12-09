"""CRM → Google Contacts push (Phase 2), against a fake People API book that applies Google's
write semantics (updatePersonFields replaces exactly the named fields; a stale etag is refused).
Covers: the dry run writes nothing; link before create (our key, email, phone); field rules and
the notes block; nothing on a local contact is lost (the round trip); phones only for admins;
leaving the push set only leaves the group; stale etags; backups and restore; the write budget;
and that outside prod the real client cannot write at all."""
from __future__ import annotations

import copy
import json

import pytest
from tests.conftest import USER  # noqa: E402

import contact_phones
import google_contacts as gc
import webdb

ADMIN = USER   # crm_full: admin
EDITOR = "ravi@avanti-staff.test"    # crm_full: editor, not an admin
GROUP_RN = "contactGroups/avcrm"


class _Call:
    def __init__(self, fn):
        self.execute = fn


class HttpErr(Exception):
    def __init__(self, status, content):
        super().__init__(content)
        self.resp = type("R", (), {"status": status})()
        self.content = content.encode()


class FakeBook:
    """One user's Google Contacts. people/connections/contactGroups as googleapiclient spells them."""

    def __init__(self, people=(), groups=None):
        self.people_ = {p["resourceName"]: self._tag(copy.deepcopy(p)) for p in people}
        self.groups = dict(groups or {})
        self.writes, self.n, self.fail_429_after = [], 100, None
        self.allow_delete = False

    def _tag(self, p):
        p["etag"] = p.get("etag") or f"e-{p['resourceName']}-0"
        return p

    def _bump(self, p):
        rn, v = p["resourceName"], int(p["etag"].rsplit("-", 1)[1]) + 1
        p["etag"] = f"e-{rn}-{v}"

    def _write(self, what):
        if self.fail_429_after is not None and len(self.writes) >= self.fail_429_after:
            raise HttpErr(429, "RESOURCE_EXHAUSTED")
        self.writes.append(what)

    # svc.people() / svc.contactGroups() / .connections() / .members() all return self
    def people(self):
        return self

    def connections(self):
        return self

    def members(self):
        return self

    def contactGroups(self):
        outer = self

        class G:
            def list(self, **kw):
                return _Call(lambda: {"contactGroups": [{"resourceName": rn, "formattedName": nm}
                                                        for rn, nm in outer.groups.items()]})

            def create(self, body):
                def go():
                    outer._write(("createGroup", body))
                    outer.groups[GROUP_RN] = body["contactGroup"]["name"]
                    return {"resourceName": GROUP_RN}
                return _Call(go)

            def members(self):
                return outer
        return G()

    def list(self, **kw):
        assert not kw.get("syncToken")
        return _Call(lambda: {"connections": [copy.deepcopy(p) for p in self.people_.values()
                                              if not p.get("_deleted")]})

    def get(self, resourceName, personFields):
        return _Call(lambda: copy.deepcopy(self.people_[resourceName]))

    def _apply(self, rn, person, fields):
        cur = self.people_[rn]
        if person.get("etag") != cur["etag"]:
            raise HttpErr(400, "Request person.etag is different than the current person.etag")
        for f in fields:
            if person.get(f):
                cur[f] = copy.deepcopy(person[f])
            else:
                cur.pop(f, None)
        self._bump(cur)
        return cur

    def batchUpdateContacts(self, body):
        def go():
            fields = body["updateMask"].split(",")
            stale = [rn for rn, p in body["contacts"].items() if p.get("etag") != self.people_[rn]["etag"]]
            if stale:
                raise HttpErr(400, "Request person.etag is different than the current person.etag")
            self._write(("batchUpdate", sorted(body["contacts"]), body["updateMask"]))
            return {"updateResult": {rn: {"person": copy.deepcopy(self._apply(rn, p, fields))}
                                     for rn, p in body["contacts"].items()}}
        return _Call(go)

    def updateContact(self, resourceName, updatePersonFields, body):
        def go():
            self._write(("update", resourceName, updatePersonFields))
            return copy.deepcopy(self._apply(resourceName, body, updatePersonFields.split(",")))
        return _Call(go)

    def batchCreateContacts(self, body):
        def go():
            self._write(("batchCreate", len(body["contacts"])))
            out = []
            for c in body["contacts"]:
                self.n += 1
                p = self._tag({"resourceName": f"people/new{self.n}", **copy.deepcopy(c["contactPerson"])})
                self.people_[p["resourceName"]] = p
                out.append({"person": copy.deepcopy(p), "status": {}})
            return {"createdPeople": out}
        return _Call(go)

    def modify(self, resourceName, body):
        def go():
            self._write(("modify", resourceName, body))
            for rn in body.get("resourceNamesToAdd", []):
                ms = self.people_[rn].setdefault("memberships", [])
                ms.append({"contactGroupMembership": {"contactGroupResourceName": resourceName}})
                self._bump(self.people_[rn])
            for rn in body.get("resourceNamesToRemove", []):
                p = self.people_[rn]
                p["memberships"] = [m for m in p.get("memberships", [])
                                    if m["contactGroupMembership"]["contactGroupResourceName"] != resourceName]
                self._bump(p)
            return {}
        return _Call(go)

    def deleteContact(self, **kw):
        raise AssertionError("sync must never delete a Google contact")

    def batchDeleteContacts(self, body):
        """Only the merged-away duplicates' queue deletes, and only where a test allows it."""
        if not self.allow_delete:
            raise AssertionError("sync must never delete a Google contact")

        def go():
            self._write(("batchDelete", sorted(body["resourceNames"])))
            for rn in body["resourceNames"]:
                del self.people_[rn]
            return {}
        return _Call(go)

    def in_group(self, rn):
        return gc._in_group(self.people_[rn], GROUP_RN)


def contact(cid, name, email="", other="", title="", org="", linkedin="", blurb="", account="", archived=""):
    webdb.insert("contacts", {"contact_id": cid, "account": account, "full_name": name, "primary_email": email,
                              "other_emails": other, "job_title": title, "organisation": org, "linkedin": linkedin,
                              "profile_summary": blurb, "archived": archived, "created_by": "test",
                              "created_at": webdb.now_iso()})


@pytest.fixture
def crm(crm_full, monkeypatch):
    monkeypatch.setattr(gc, "PAUSE", 0)
    monkeypatch.setattr(gc, "BACKOFF", 0)
    with webdb._conn() as c:   # only the contacts each test makes
        c.execute("DELETE FROM contacts")
    return crm_full


def _links(owner=ADMIN):
    with webdb._conn() as c:
        return {r["contact_id"]: dict(r) for r in c.execute(
            "SELECT * FROM google_contact_links WHERE owner=?", (owner,))}


def rich_person():
    """A personal contact with everything a phone can hold, matching C-R by its work email."""
    return {"resourceName": "people/rich", "etag": "e-people/rich-0",
            "names": [{"displayName": "Pri R", "givenName": "Pri", "familyName": "R",
                       "metadata": {"primary": True}}],
            "nicknames": [{"value": "PR"}],
            "emailAddresses": [{"value": "noor@home.example.com", "type": "home"}, {"value": "Noor@acme.example.com"}],
            "phoneNumbers": [{"value": "+91 90000 11111", "type": "mobile"}],
            "organizations": [{"name": "OldCo", "title": "Analyst", "current": True}],
            "biographies": [{"value": "met at the Bangalore dinner", "contentType": "TEXT_PLAIN"}],
            "urls": [{"value": "https://priya.blog"}],
            "addresses": [{"city": "Bengaluru", "country": "India"}],
            "birthdays": [{"date": {"month": 4, "day": 2}}],
            "events": [{"date": {"year": 2020, "month": 1, "day": 1}, "type": "anniversary"}],
            "relations": [{"person": "Arjun", "type": "spouse"}],
            "userDefined": [{"key": "tshirt", "value": "M"}],
            "photos": [{"url": "https://x/photo.jpg"}],
            "memberships": [{"contactGroupMembership": {"contactGroupResourceName": "contactGroups/family"}}],
            "clientData": [{"key": "other-app", "value": "keep"}]}


def test_dry_run_writes_nothing_and_reports(crm):
    contact("C-A", "Ada Lovelace", "ada@x.example.com", title="CEO", org="Engines")       # links by email
    contact("C-B", "Bob Smith", "bob@y.example.com")                                       # new
    contact("C-P", "Phone Only", "")                                               # links by phone
    contact_phones.store("C-P", "+91 90000 22222", ADMIN)
    contact("C-D", "Dee Dupe", "dee@z.example.com")                                        # two Google entries
    book = FakeBook([
        {"resourceName": "people/1", "names": [{"displayName": "Ada L"}], "emailAddresses": [{"value": "ADA@x.example.com"}]},
        {"resourceName": "people/2", "names": [{"displayName": "Phone O."}], "phoneNumbers": [{"value": "090000 22222"}]},
        {"resourceName": "people/3", "names": [{"displayName": "Dee"}], "emailAddresses": [{"value": "dee@z.example.com"}]},
        {"resourceName": "people/4", "names": [{"displayName": "Dee Z"}], "emailAddresses": [{"value": "dee@z.example.com"}]},
    ])
    before = copy.deepcopy(book.people_)
    out = gc.push(book, ADMIN, admin=True, live=False)
    assert book.writes == [] and book.people_ == before and _links() == {}
    c = out["counts"]
    assert (c["link"], c["create"], c["possible_duplicates"], c["group"]) == (3, 1, 1, "to create")
    assert out["report"]["possible_duplicates"][0]["also"] == ["Dee Z"]
    sample = {s["contact_id"]: s for s in out["report"]["sample_updates"]}
    assert sample["C-A"]["changes"]["name"] == ["Ada L", "Ada Lovelace"] and sample["C-A"]["linking"]
    assert out["report"]["sample_creates"][0]["name"] == "Bob Smith"
    st = gc._state(ADMIN)
    assert st["push_mode"] == "dry-run" and json.loads(st["push_report"])["counts"]["create"] == 1


def test_live_push_links_creates_and_is_idempotent(crm):
    contact("C-A", "Ada Lovelace", "ada@x.example.com", other="ada@work.example.org", title="CEO", org="Engines",
            linkedin="https://www.linkedin.com/in/ada/", blurb="Funds girls in STEM.")
    contact("C-B", "Bob Smith", "bob@y.example.com", title="Director", org="Y Corp", blurb="Met in NY.")
    book = FakeBook([{"resourceName": "people/1", "names": [{"displayName": "Ada L"}],
                      "emailAddresses": [{"value": "ada@x.example.com"}],
                      "urls": [{"value": "linkedin.com/in/ada"}]}])
    out = gc.push(book, ADMIN, admin=True, live=True)
    assert out["counts"]["created"] == 1 and out["counts"]["updated"] == 1
    assert len(book.people_) == 2   # Ada linked, not duplicated
    ada = book.people_["people/1"]
    assert ada["names"] == [{"givenName": "Ada", "familyName": "Lovelace"}]
    assert {"value": "Ada L"} in ada["nicknames"]
    assert [e["value"] for e in ada["emailAddresses"]] == ["ada@x.example.com", "ada@work.example.org"]
    assert len(ada["urls"]) == 1   # the same LinkedIn URL in another spelling is not added twice
    assert ada["biographies"][0]["value"] == f"{gc.BLOCK_START}\nFunds girls in STEM.\n{gc.BLOCK_END}"
    assert {"key": gc.CRM_KEY, "value": "C-A"} in ada["clientData"]
    assert not any(x["key"] == gc.CREATED_KEY for x in ada["clientData"])   # linked, not created: stays in the private book
    assert book.in_group("people/1")
    bob = next(p for rn, p in book.people_.items() if rn != "people/1")
    assert book.in_group(bob["resourceName"]) and bob["organizations"][0] == {"name": "Y Corp", "title": "Director", "current": True}
    assert {"key": gc.CREATED_KEY, "value": "1"} in bob["clientData"]
    assert set(_links()) == {"C-A", "C-B"} and all(l["in_group"] == "1" for l in _links().values())

    n = len(book.writes)
    again = gc.push(book, ADMIN, admin=True, live=True)
    assert len(book.writes) == n and again["counts"]["unchanged"] == 2   # hashes match: nothing sent

    gc._set_state(ADMIN, live="")   # links lost (say the table was reset): our key relinks, no duplicate
    with webdb._conn() as c:
        c.execute("DELETE FROM google_contact_links")
    gc.push(book, ADMIN, admin=True, live=True)
    assert len(book.people_) == 2 and set(_links()) == {"C-A", "C-B"}


def test_round_trip_keeps_every_local_field(crm):
    """Every field of a richly filled personal contact survives a push. The only changes allowed
    are the CRM-owned single values, and their old versions must still be on the contact."""
    contact("C-R", "Noor Raman", "noor@acme.example.com", other="p.raman@acme.example.org", title="Head of CSR", org="Acme",
            linkedin="https://linkedin.com/in/priyaraman", blurb="Leads Acme's education giving.")
    contact_phones.store("C-R", "+91 90000 11111, +1 415 555 0100", ADMIN)
    book = FakeBook([rich_person()], groups={"contactGroups/family": "Family"})
    orig = copy.deepcopy(book.people_["people/rich"])
    gc.push(book, ADMIN, admin=True, live=True)
    after = book.people_["people/rich"]
    for f in ("addresses", "birthdays", "events", "relations", "userDefined", "photos"):
        assert after[f] == orig[f], f
    assert {"contactGroupResourceName": "contactGroups/family"} in [m["contactGroupMembership"] for m in after["memberships"]]
    assert book.in_group("people/rich")
    strip = lambda xs: [{k: v for k, v in x.items() if k != "metadata"} for x in xs]
    # lists: every original entry kept, CRM values appended
    assert after["emailAddresses"][:2] == strip(orig["emailAddresses"])
    assert [e["value"] for e in after["emailAddresses"][2:]] == ["p.raman@acme.example.org"]
    assert after["phoneNumbers"][0] == orig["phoneNumbers"][0]
    assert [p["value"] for p in after["phoneNumbers"][1:]] == ["+1 415 555 0100"]   # +91 90000 11111 already there
    assert after["urls"][0] == orig["urls"][0] and after["urls"][1]["value"].endswith("/priyaraman")
    assert {"key": "other-app", "value": "keep"} in after["clientData"]
    # single values: overwritten, the old one kept
    assert after["names"] == [{"givenName": "Noor", "familyName": "Raman"}]
    assert [n["value"] for n in after["nicknames"]] == ["PR", "Pri R"]
    assert after["organizations"] == [{"name": "Acme", "title": "Head of CSR", "current": True},
                                      {"name": "OldCo", "title": "Analyst", "current": False}]
    assert after["biographies"][0]["value"] == (f"{gc.BLOCK_START}\nLeads Acme's education giving.\n{gc.BLOCK_END}\n"
                                                "met at the Bangalore dinner")
    # and the original is backed up whole
    with webdb._conn() as c:
        saved = [json.loads(r[0]) for r in c.execute("SELECT person_json FROM google_contact_backup")]
    assert saved == [orig]

    # the blurb changes in the CRM: only the block moves, the user's text stays
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET profile_summary='Now on the board.' WHERE contact_id='C-R'")
    gc.push(book, ADMIN, admin=True, live=True)
    assert book.people_["people/rich"]["biographies"][0]["value"] == (
        f"{gc.BLOCK_START}\nNow on the board.\n{gc.BLOCK_END}\nmet at the Bangalore dinner")
    assert [n["value"] for n in book.people_["people/rich"]["nicknames"]] == ["PR", "Pri R"]   # no second nickname


def test_phones_go_only_to_admins_and_only_admins_match_by_phone(crm):
    contact("C-P", "Pat Phone", "pat@p.example.com")
    contact("C-Q", "Quin Rao", "")
    contact("C-M", "Ravi Iyer", "")
    contact_phones.store("C-P", "+91 90000 00001", ADMIN)
    contact_phones.store("C-Q", "+91 90000 00002", ADMIN)
    contact_phones.store("C-M", "+91 90000 00003", ADMIN)
    entries = [{"resourceName": "people/q", "names": [{"displayName": "Quin"}], "phoneNumbers": [{"value": "9000000002"}]},
               {"resourceName": "people/mom", "names": [{"displayName": "Mom"}], "phoneNumbers": [{"value": "9000000003"}]}]
    # a non-admin: no numbers pushed, and no matching on one (it would reveal whose number it is)
    book = FakeBook(entries)
    gc.push(book, EDITOR, admin=False, live=True)
    assert not any(p.get("phoneNumbers") for rn, p in book.people_.items() if rn not in ("people/q", "people/mom"))
    assert len(book.people_) == 5 and not book.in_group("people/q")
    # an admin: numbers pushed; a phone match links when the names agree, never renames "Mom"
    admin_book = FakeBook(entries)
    out = gc.push(admin_book, ADMIN, admin=True, live=True)
    assert admin_book.in_group("people/q") and admin_book.people_["people/q"]["names"][0]["familyName"] == "Rao"
    assert admin_book.people_["people/mom"]["names"] == [{"displayName": "Mom"}] and not admin_book.in_group("people/mom")
    assert out["counts"]["possible_duplicates"] == 1 and len(admin_book.people_) == 4
    assert sorted(x["value"] for p in admin_book.people_.values() for x in p.get("phoneNumbers", [])
                  if p["resourceName"] not in ("people/q", "people/mom")) == ["+91 90000 00001", "+91 90000 00003"]


def test_excluded_contacts_and_leaving_the_set(crm):
    webdb.insert("accounts", {"account_id": "ACC-BIN", "account_name": "Binned Trust", "archived": "1"})
    contact("C-K", "Kept", "k@k.example.com", account="Binned Trust, Example Foundation")   # one live account
    contact("C-X", "Binned Only", "x@x.example.com", account="Binned Trust")
    contact("C-Y", "Archived Contact", "y@y.example.com", archived="1")
    contact("C-L", "Leaver", "l@l.example.com")
    assert [d["contact_id"] for d in gc.push_set(False)] == ["C-K", "C-L"]
    book = FakeBook()
    gc.push(book, ADMIN, admin=False, live=True)
    rn = _links()["C-L"]["resource_name"]
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET archived='1' WHERE contact_id='C-L'")
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["left_group"] == 1 and rn in book.people_ and not book.in_group(rn)
    assert _links()["C-L"]["in_group"] == ""
    assert not any(w[0].startswith("delete") for w in book.writes)


def test_stale_etag_waits_for_the_next_run(crm):
    contact("C-A", "Ada Lovelace", "ada@x.example.com")
    book = FakeBook([{"resourceName": "people/1", "names": [{"displayName": "Ada L"}],
                      "emailAddresses": [{"value": "ada@x.example.com"}]}])
    real = book.list

    def list_then_edit(**kw):   # the user edits the contact between our read and our write
        def go():
            r = real(**kw).execute()
            book._bump(book.people_["people/1"])
            return r
        return _Call(go)
    book.list = list_then_edit
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["stale"] == 1 and out["counts"]["updated"] == 0
    assert book.people_["people/1"]["names"] == [{"displayName": "Ada L"}] and "C-A" not in _links()
    book.list = real
    assert gc.push(book, ADMIN, admin=False, live=True)["counts"]["updated"] == 1
    assert book.people_["people/1"]["names"][0]["familyName"] == "Lovelace"


def test_restore_puts_the_original_back(crm, monkeypatch):
    contact("C-R", "Noor Raman", "noor@acme.example.com", other="p.raman@acme.example.org", title="Head of CSR", org="Acme",
            blurb="Leads Acme's education giving.")
    book = FakeBook([rich_person()])
    orig = copy.deepcopy(book.people_["people/rich"])
    gc._set_state(ADMIN, live="1")
    gc.push(book, ADMIN, admin=True, live=True)
    gc.push(book, ADMIN, admin=True, live=True)   # nothing new: no second backup
    book.people_["people/rich"]["emailAddresses"].append({"value": "priya.new@gmail.example.com"})   # added on the phone later
    book.people_["people/rich"]["biographies"][0]["value"] += "\nkids: 2"
    out = gc.restore(book, ADMIN, "C-R", admin=True)
    assert out["restored"] == 1 and out["left_group"] == 1 and not gc.is_live(ADMIN)
    now = book.people_["people/rich"]
    strip = lambda xs: [{k: v for k, v in x.items() if k != "metadata"} for x in xs or []]
    for f in ("names", "nicknames", "phoneNumbers", "organizations", "urls", "clientData", "addresses", "birthdays", "photos"):
        assert strip(now.get(f)) == strip(orig.get(f)), f
    assert strip(now["emailAddresses"]) == strip(orig["emailAddresses"]) + [{"value": "priya.new@gmail.example.com"}]
    assert now["biographies"][0]["value"] == "met at the Bangalore dinner\nkids: 2"
    assert not book.in_group("people/rich") and _links() == {}


def test_budget_defers_and_429_stops_the_user(crm, monkeypatch):
    for i in range(5):
        contact(f"C-{i}", f"Person {i}", f"p{i}@x.com")
    monkeypatch.setattr(gc, "BATCH", 2)
    budget = {"left": 3}
    book = FakeBook()
    out = gc.push(book, ADMIN, admin=False, live=True, budget=budget)
    assert out["counts"]["created"] == 3 and out["counts"]["deferred"] == 2 and budget["left"] == 0
    assert gc.push(book, ADMIN, admin=False, live=True)["counts"]["created"] == 2
    assert len(book.people_) == 5 and len(_links()) == 5

    contact("C-9", "Late", "late@x.example.com")
    other = FakeBook()
    other.fail_429_after = 1   # group create succeeds, the first contact write hits the quota
    out = gc.push(other, EDITOR, admin=False, live=True)
    assert out["counts"].get("throttled") == 1 and other.people_ == {}


def test_conflict_is_reported_not_duplicated(crm):
    contact("C-1", "Twin One", "shared@x.example.com")
    contact("C-2", "Twin Two", "shared@x.example.com")
    book = FakeBook([{"resourceName": "people/s", "names": [{"displayName": "Shared"}],
                      "emailAddresses": [{"value": "shared@x.example.com"}]}])
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["conflicts"] == 1 and len(book.people_) == 1


def test_outside_prod_the_client_cannot_write(crm, monkeypatch):
    monkeypatch.setenv("AVANTI_ENV", "staging")
    assert not gc._prod()
    ro = gc.ReadOnly(FakeBook([{"resourceName": "people/1", "names": [{"displayName": "A"}]}]))
    assert len(ro.people().connections().list(resourceName="people/me").execute()["connections"]) == 1
    with pytest.raises(gc.WriteRefused):
        ro.people().batchCreateContacts(body={})
    with pytest.raises(gc.WriteRefused):
        ro.contactGroups().create(body={})
    with pytest.raises(gc.WriteRefused):
        ro.contactGroups().members().modify(resourceName="x", body={})
    contact("C-A", "Ada", "ada@x.example.com")
    with pytest.raises(gc.WriteRefused):   # a live push in staging dies before touching the book
        gc.push(ro, ADMIN, admin=False, live=True)
    assert gc.push(ro, ADMIN, admin=False, live=False)["counts"]["create"] == 1   # a dry run is fine
    monkeypatch.setenv("AVANTI_ENV", "production")
    assert not gc._prod()   # PYTEST_CURRENT_TEST: tests are never prod either


def test_live_switch_is_admin_only_and_needs_a_dry_run(crm):
    with pytest.raises(PermissionError):
        gc.setContactsSyncLive(EDITOR, EDITOR, True)
    with pytest.raises(ValueError, match="no dry run"):
        gc.setContactsSyncLive(ADMIN, EDITOR, True)
    contact("C-A", "Ada", "ada@x.example.com")
    gc.push(FakeBook(), EDITOR, admin=False, live=False)
    assert gc.setContactsSyncLive(ADMIN, EDITOR, True)["live"] and gc.is_live(EDITOR)
    rows = {r["owner"]: r for r in gc.contactsSyncStatus(ADMIN)["rows"]}
    assert rows[EDITOR]["live"] == "1" and "push_report" not in rows[EDITOR]   # admins see counts, not samples
    assert gc.contactsPushReport(EDITOR)["reports"][0]["report"]["counts"]["create"] == 1
    assert gc.contactsPushReport(ADMIN)["reports"] == []   # someone else's report is never served


def test_pull_reopens_edited_links(crm):
    """A linked contact edited on the phone is re-checked next push; one deleted there is unlinked."""
    contact("C-A", "Ada Lovelace", "ada@x.example.com")
    book = FakeBook()
    gc.push(book, ADMIN, admin=False, live=True)
    rn = _links()["C-A"]["resource_name"]
    book.people_[rn]["names"] = [{"displayName": "Ada (typo)"}]
    with webdb._conn() as c:
        gc._ensure()
        c.execute("UPDATE google_sync_state SET sync_token='t' WHERE owner=?", (ADMIN,))

    class Changes(FakeBook):
        def list(self, **kw):
            return _Call(lambda: {"connections": [book.people_[rn]], "nextSyncToken": "t2"})

        def contactGroups(self):
            return book.contactGroups()
    gc.pull(Changes(), ADMIN)
    assert _links()["C-A"]["pushed_hash"] == ""
    gc.push(book, ADMIN, admin=False, live=True)
    assert book.people_[rn]["names"][0]["familyName"] == "Lovelace"   # the LinkedIn name is the rule


def test_one_429_backs_off_and_carries_on(crm):
    contact("C-A", "Ada", "ada@x.example.com")
    book = FakeBook()
    real, hit = book.batchCreateContacts, []

    def flaky(body):   # the same request object is executed again after the backoff
        def go():
            if not hit:
                hit.append(1)
                raise HttpErr(429, "RESOURCE_EXHAUSTED")
            return real(body).execute()
        return _Call(go)
    book.batchCreateContacts = flaky
    assert gc.push(book, ADMIN, admin=False, live=True)["counts"]["created"] == 1 and hit


def test_hourly_sync_pulls_then_dry_runs_by_default(crm, monkeypatch):
    contact("C-A", "Ada", "ada@x.example.com")
    book = FakeBook([{"resourceName": "people/1", "names": [{"displayName": "Ada"}],
                      "emailAddresses": [{"value": "ada@x.example.com"}]}])

    class Pullable(FakeBook):   # the pull's list asks for a sync token; the push's does not
        def list(self, **kw):
            return _Call(lambda: {"connections": copy.deepcopy(list(book.people_.values())), "nextSyncToken": "t"})
    pb = Pullable()
    pb.people_, pb.groups, pb.writes = book.people_, book.groups, book.writes
    monkeypatch.setattr(gc, "tokens", lambda: [("/tmp/token_owner.json", "owner")])
    monkeypatch.setattr(gc, "_owner_for", lambda slug: ADMIN)
    monkeypatch.setattr(gc, "_people", lambda path: pb)
    assert gc.sync_all() == 0
    assert book.writes == []   # not live: nothing written
    st = gc._state(ADMIN)
    assert st["push_mode"] == "dry-run" and json.loads(st["push_counts"])["link"] == 1
    # The next hourly run within a day leaves the dry run alone (it re-read the whole book to
    # change nothing); a day later it refreshes.
    real_plan, planned = gc.plan, []
    monkeypatch.setattr(gc, "plan", lambda *a, **k: planned.append(1) or real_plan(*a, **k))
    assert gc.sync_all() == 0 and planned == []
    gc._set_state(ADMIN, last_push_at="2020-01-01 00:00")
    assert gc.sync_all() == 0 and planned == [1]


def test_names_keep_honorifics_and_orgs_keep_their_extras(crm):
    contact("C-H", "Noor Sample", "ps@x.example.com", title="CFO", org="Acme")
    book = FakeBook([{"resourceName": "people/h", "emailAddresses": [{"value": "ps@x.example.com"}],
                      "names": [{"displayName": "Dr. Noor M Sample", "honorificPrefix": "Dr.", "givenName": "Noor",
                                 "middleName": "M", "familyName": "Sample"}],
                      "organizations": [{"name": "Old Ltd", "title": "VP"},
                                        {"name": "Acme", "title": "CFO", "department": "Finance"}]}])
    gc.push(book, ADMIN, admin=False, live=True)
    p = book.people_["people/h"]
    assert p["names"] == [{"honorificPrefix": "Dr.", "givenName": "Noor", "familyName": "Sample"}]
    assert {"value": "Dr. Noor M Sample"} in p["nicknames"]
    assert p["organizations"] == [{"name": "Acme", "title": "CFO", "department": "Finance", "current": True},
                                  {"name": "Old Ltd", "title": "VP", "current": False}]
    n = len(book.writes)
    gc._set_state(ADMIN, live="")
    with webdb._conn() as c:   # re-check everything: "Dr." alone is not a different name
        c.execute("UPDATE google_contact_links SET pushed_hash=''")
    gc.push(book, ADMIN, admin=False, live=True)
    assert len(book.writes) == n


def test_a_refused_item_is_not_linked_and_the_rest_go_through(crm):
    contact("C-A", "Ada Lovelace", "ada@x.example.com")
    contact("C-B", "Bob Smith", "bob@y.example.com")
    contact("C-C", "Cy Young", "cy@z.example.com")
    book = FakeBook([{"resourceName": "people/1", "names": [{"displayName": "Ada L"}],
                      "emailAddresses": [{"value": "ada@x.example.com"}]}])
    real_u, real_c = book.batchUpdateContacts, book.batchCreateContacts

    def upd(body):   # Google rejects the one item inside an otherwise fine request
        return _Call(lambda: {"updateResult": {rn: {"status": {"code": 3, "message": "invalid name"}}
                                               for rn in body["contacts"]}})

    def create(body):
        def go():
            r = real_c(body).execute()
            r["createdPeople"][0] = {"status": {"code": 3, "message": "bad email"}}
            return r
        return _Call(go)
    book.batchUpdateContacts, book.batchCreateContacts = upd, create
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["failed"] == 2 and out["counts"]["created"] == 1 and out["counts"]["updated"] == 0
    assert set(_links()) == {"C-C"}   # neither refused contact is marked as pushed
    st = gc._state(ADMIN)
    assert st["status"] == "error" and "2 contact(s) refused" in st["error"]
    book.batchUpdateContacts, book.batchCreateContacts = real_u, real_c
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["updated"] == 1 and set(_links()) == {"C-A", "C-B", "C-C"}


def test_a_lesser_crm_name_never_replaces_a_fuller_book_name(crm):
    # Nov 2026: the push turned "Asha Example" into "Asha" and "Meera Sample" into "Meerasample".
    contact("C-1", "Asha", "ae@x.example.com")
    contact("C-2", "Meerasample", "meerasample@x.example.com")
    contact("C-3", "joe@x.example.com", "joe@x.example.com")
    contact("C-4", "Omar Test", "jf@x.example.com")
    contact("C-5", "Ada Lovelace", "ada@x.example.com")
    book = FakeBook([
        {"resourceName": "people/1", "names": [{"displayName": "Asha Example", "givenName": "Asha",
                                                "familyName": "Example"}], "emailAddresses": [{"value": "ae@x.example.com"}]},
        {"resourceName": "people/2", "names": [{"displayName": "Meera Sample", "givenName": "Meera",
                                                "familyName": "Sample"}], "emailAddresses": [{"value": "meerasample@x.example.com"}]},
        {"resourceName": "people/3", "names": [{"displayName": "Joe Bloggs"}], "emailAddresses": [{"value": "joe@x.example.com"}]},
        {"resourceName": "people/4", "names": [{"displayName": "Omar Roque Test", "givenName": "Omar",
                                                "middleName": "Roque", "familyName": "Test"}],
         "emailAddresses": [{"value": "jf@x.example.com"}]},
        {"resourceName": "people/5", "names": [{"displayName": "Ada L"}], "emailAddresses": [{"value": "ada@x.example.com"}]}])
    gc.push(book, ADMIN, admin=False, live=True)
    names = {rn: gc._display(p) for rn, p in book.people_.items()}
    assert names["people/1"] == "Asha Example"
    assert names["people/2"] == "Meera Sample"
    assert names["people/3"] == "Joe Bloggs"
    assert names["people/4"] == "Omar Roque Test"
    assert names["people/5"] == "Ada Lovelace"          # a fuller CRM name is still written
    assert not book.people_["people/1"].get("nicknames")   # nothing moved aside, nothing lost
    assert all(any(x.get("key") == gc.CRM_KEY for x in p.get("clientData") or [])
               for p in book.people_.values())          # all still linked


def test_less_name_rule():
    assert gc._less_name("Asha", "Asha Example")
    assert gc._less_name("Meerasample", "Meera Sample")
    assert gc._less_name("a@b.example.com", "Ann Bee")
    assert gc._less_name("Omar Test", "Omar Roque Test")
    assert not gc._less_name("Noor Sample", "Noor M Sample")   # an initial is not a word
    assert not gc._less_name("Ada Lovelace", "Ada L")
    assert not gc._less_name("Tara Tandon", "Tara Tondon")
    assert not gc._less_name("Meera Sample", "")
    assert not gc._less_name("Meera Sample", "meera@x.example.com")


def test_goes_by_becomes_the_first_nickname(crm):
    contact("C-S", "Kiran Example", "ke@x.example.com")
    contact("C-N", "Yamini Rao", "nr@x.example.com")
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET goes_by='Kiru' WHERE contact_id='C-S'")
        c.execute("UPDATE contacts SET goes_by='Yamini' WHERE contact_id='C-N'")
    book = FakeBook([{"resourceName": "people/s", "names": [{"displayName": "Kiran Example"}],
                      "nicknames": [{"value": "KE"}], "emailAddresses": [{"value": "ke@x.example.com"}]}])
    gc.push(book, ADMIN, admin=False, live=True)
    linked = book.people_["people/s"]
    assert [n["value"] for n in linked["nicknames"]] == ["Kiru", "KE"]   # added first, nothing removed
    created = next(p for rn, p in book.people_.items() if rn != "people/s")
    assert [n["value"] for n in created["nicknames"]] == ["Yamini"]
    n = len(book.writes)
    with webdb._conn() as c:   # re-check everything: a nickname already there is not written again
        c.execute("UPDATE google_contact_links SET pushed_hash=''")
    gc.push(book, ADMIN, admin=False, live=True)
    assert len(book.writes) == n


def test_a_refused_update_batch_halves_until_it_fits(crm):
    """22-23 Nov 2026: 198 organisation updates went out as one batch, were refused (429) every
    hour, and nothing was written. A refused batch now halves and carries on."""
    people = []
    for i in range(12):
        contact(f"C-{i}", f"Person {i}", f"p{i}@x.com", org="NewCo")
        people.append({"resourceName": f"people/{i}", "names": [{"displayName": f"Person {i}"}],
                       "emailAddresses": [{"value": f"p{i}@x.com"}],
                       "organizations": [{"name": "OldCo"}]})
    book = FakeBook(people)
    real, sizes = book.batchUpdateContacts, []

    def quota(body):   # refuses any batch over 3 contacts, like a per-contact write quota
        n = len(body["contacts"])
        sizes.append(n)
        if n > 3:
            return _Call(lambda: (_ for _ in ()).throw(HttpErr(429, "RESOURCE_EXHAUSTED")))
        return real(body)
    book.batchUpdateContacts = quota
    gc.push(book, ADMIN, admin=False, live=True)          # first run links + joins the group
    for i in range(12):
        webdb.update_fields("contacts", "contact_id", f"C-{i}", {"organisation": "NewerCo"})
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["updated"] == 12 and not out["counts"].get("throttled")
    assert sizes[-6:] == [12, 6, 3, 3, 3, 3], "12 refused, 6 refused, then 3 at a time"
    assert out["counts"]["backed_up"] == 12, "each contact backed up once, not once per retry"


def test_a_throttled_run_that_writes_nothing_fails_the_sync(crm, monkeypatch):
    contact("C-A", "Ada", "ada@x.example.com")
    book = FakeBook()
    book.fail_429_after = 0
    book.groups = {GROUP_RN: "Avanti CRM"}
    gc._set_state(ADMIN, live="1", group_resource=GROUP_RN)
    monkeypatch.setattr(gc, "tokens", lambda: [("/tmp/token_owner.json", "owner")])
    monkeypatch.setattr(gc, "_owner_for", lambda slug: ADMIN)
    monkeypatch.setattr(gc, "_people", lambda path: book)
    monkeypatch.setattr(gc, "pull", lambda svc, owner: {})
    assert gc.sync_all() == 1
    assert "throttled" in (gc._state(ADMIN).get("error") or "")


# ---- a merge folds a dup into a keeper that is already linked in this book ----
# contact_merge drops the dup's link and queues its Google person; the next live push deletes
# that card only if the push created it, and only takes a user-made card out of the group.

def _merge_pair(book):
    contact("C-K", "Ravi Test", "ruta@x.example.com")
    contact("C-D", "Ravi S", "ruta.s@y.example.com")
    gc.push(book, ADMIN, admin=False, live=True)
    return _links()["C-K"]["resource_name"], _links()["C-D"]["resource_name"]


def _queue():
    with webdb._conn() as c:
        return [dict(r) for r in c.execute("SELECT * FROM google_contact_deletes")]


def test_a_merged_dups_crm_created_card_is_deleted_on_the_next_push(crm):
    book = FakeBook()
    keep_rn, dup_rn = _merge_pair(book)
    assert {"key": gc.CREATED_KEY, "value": "1"} in book.people_[dup_rn]["clientData"]
    webdb.merge_contact("C-D", "C-K", "u")
    assert set(_links()) == {"C-K"} and len(_queue()) == 1
    dry = gc.push(book, ADMIN, admin=False, live=False)   # a dry run reports it and deletes nothing
    assert dry["counts"]["delete_merged"] == 1 and dup_rn in book.people_ and len(_queue()) == 1
    assert dry["report"]["merged_deletes"][0]["contact_id"] == "C-D"
    book.allow_delete = True
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["deleted"] == 1 and dup_rn not in book.people_ and keep_rn in book.people_
    assert ("batchDelete", [dup_rn]) in book.writes and _queue() == []
    with webdb._conn() as c:   # backed up before the delete
        assert c.execute("SELECT contact_id FROM google_contact_backup WHERE resource_name=?",
                         (dup_rn,)).fetchone()[0] == "C-D"
    n = len(book.writes)
    assert gc.push(book, ADMIN, admin=False, live=True)["counts"]["deleted"] == 0 and len(book.writes) == n


def test_a_merged_dups_own_card_is_kept_and_only_leaves_the_group(crm):
    contact("C-K", "Ravi Test", "ruta@x.example.com")
    contact("C-D", "Ravi S", "ruta.s@y.example.com")
    book = FakeBook([{"resourceName": "people/mine", "names": [{"displayName": "Ravi (school)"}],
                      "emailAddresses": [{"value": "ruta.s@y.example.com"}]}])   # the user's own card: linked, not created
    gc.push(book, ADMIN, admin=False, live=True)
    assert _links()["C-D"]["resource_name"] == "people/mine" and book.in_group("people/mine")
    webdb.merge_contact("C-D", "C-K", "u")
    out = gc.push(book, ADMIN, admin=False, live=True)   # allow_delete stays False: a delete would raise
    assert "people/mine" in book.people_ and not book.in_group("people/mine")
    assert out["counts"]["deleted"] == 0 and out["counts"]["left_group"] == 1
    assert set(_links()) == {"C-K"} and _queue() == []


def test_a_merged_dups_link_passes_to_an_unlinked_keeper(crm):
    contact("C-D", "Ravi S", "ruta.s@y.example.com")
    book = FakeBook()
    gc.push(book, ADMIN, admin=False, live=True)
    dup_rn = _links()["C-D"]["resource_name"]
    contact("C-K", "Ravi Test", "ruta@x.example.com")   # created after the push: no link in this book
    with webdb._conn() as c:   # stop the keeper being pushed before the merge
        c.execute("UPDATE contacts SET archived='1' WHERE contact_id='C-K'")
    webdb.merge_contact("C-D", "C-K", "u")
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET archived='' WHERE contact_id='C-K'")
    assert _links()["C-K"]["resource_name"] == dup_rn and _links()["C-K"]["pushed_hash"] == "" and _queue() == []
    out = gc.push(book, ADMIN, admin=False, live=True)
    assert out["counts"]["deleted"] == 0 and out["counts"]["created"] == 0 and dup_rn in book.people_
    assert {"key": gc.CRM_KEY, "value": "C-K"} in book.people_[dup_rn]["clientData"]
