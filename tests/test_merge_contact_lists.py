"""Merging a contact must take its mailing-list memberships with it.

`merge_contact` moved donations, event attendance and notes, then deleted the duplicate —
but left its `contact_lists` rows pointing at a contact_id that no longer existed. 260
merges had produced 29 such orphans on prod, which is how a list's member count came to
exceed the number of contacts actually on it.
"""
import pytest

import webdb


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db)
    webdb.ensure_schema()


def _contact(cid, name, email):
    webdb.insert("contacts", {"contact_id": cid, "full_name": name, "primary_email": email})


def _listed(cid, *lists):
    for ln in lists:
        webdb.insert("contact_lists", {"contact_id": cid, "list_name": ln, "source": "mailchimp"})


def _lists_of(cid):
    return sorted(r["list_name"] for r in webdb.rows("contact_lists")
                  if r["contact_id"] == cid)


def _orphans():
    live = {c["contact_id"] for c in webdb.rows("contacts")}
    return [r for r in webdb.rows("contact_lists") if r["contact_id"] not in live]


def test_the_dups_lists_move_to_the_keeper():
    _contact("C-keep", "Asha Example", "asha@example.org")
    _contact("C-dup", "Asha Example", "a.example@gmail.example.com")
    _listed("C-keep", "All Contacts")
    _listed("C-dup", "Donors India", "Prospects India")
    webdb.merge_contact("C-dup", "C-keep")
    assert _lists_of("C-keep") == ["All Contacts", "Donors India", "Prospects India"]


def test_a_merge_leaves_no_orphan_list_rows():
    """The actual defect: rows surviving their contact."""
    _contact("C-keep", "A", "a@x.example.org")
    _contact("C-dup", "A", "a2@x.example.org")
    _listed("C-dup", "Donors USA")
    webdb.merge_contact("C-dup", "C-keep")
    assert _orphans() == []


def test_a_list_they_are_BOTH_on_does_not_double_up():
    """A blind UPDATE would give the keeper two 'All Contacts' rows and inflate the count."""
    _contact("C-keep", "A", "a@x.example.org")
    _contact("C-dup", "A", "a2@x.example.org")
    _listed("C-keep", "All Contacts", "Donors USA")
    _listed("C-dup", "All Contacts")
    webdb.merge_contact("C-dup", "C-keep")
    assert _lists_of("C-keep") == ["All Contacts", "Donors USA"]
    assert _orphans() == []


def test_the_dups_email_still_lands_in_other_emails():
    """Guard the behaviour the list fix sits next to."""
    _contact("C-keep", "Asha Example", "asha@example.org")
    _contact("C-dup", "Asha Example", "a.example@gmail.example.com")
    webdb.merge_contact("C-dup", "C-keep")
    keeper = webdb.one("contacts", "contact_id", "C-keep")
    assert "a.example@gmail.example.com" in (keeper["other_emails"] or "")


# ---- event attendance -------------------------------------------------------------------
# merge_contact moved attendance with a blind UPDATE, so a keeper and dup who were both on an
# event left the keeper on that guest list twice. It now moves only events the keeper isn't
# on, and where both were on one keeps the stronger status.

import sqlite3

import event_attendance_rpc


def _on(cid, event_id, status):
    webdb.insert("event_attendance", {"event_id": event_id, "contact_id": cid, "status": status})


def _attendance_of(cid):
    return sorted((r["event_id"], r["status"]) for r in webdb.rows("event_attendance")
                  if r["contact_id"] == cid)


def _pair():
    _contact("C-keep", "A", "a@x.example.org")
    _contact("C-dup", "A", "a2@x.example.org")


def test_an_event_only_the_dup_was_on_moves_to_the_keeper():
    _pair()
    _on("C-keep", "EV-1", "invited")
    _on("C-dup", "EV-2", "attended")
    out = webdb.merge_contact("C-dup", "C-keep")
    assert _attendance_of("C-keep") == [("EV-1", "invited"), ("EV-2", "attended")]
    assert _attendance_of("C-dup") == []
    assert out["moved"]["event_attendance"] == 1


@pytest.mark.parametrize("keeper, dup, kept", [
    ("invited", "attended", "attended"),    # the dup's stronger status wins
    ("attended", "invited", "attended"),    # never downgraded by the dup
    ("invited", "rsvped", "rsvped"),
    ("rsvped", "declined", "rsvped"),
    ("invited", "declined", "declined"),    # an answer beats a bare invite
    ("invited", "invited", "invited"),
])
def test_an_event_both_were_on_stays_one_row_at_the_stronger_status(keeper, dup, kept):
    _pair()
    _on("C-keep", "EV-1", keeper)
    _on("C-dup", "EV-1", dup)
    out = webdb.merge_contact("C-dup", "C-keep")
    assert _attendance_of("C-keep") == [("EV-1", kept)]
    assert out["moved"]["event_attendance"] == 0


def test_the_merge_also_collapses_a_repeat_the_keeper_already_had():
    _pair()
    _on("C-keep", "EV-1", "invited")
    _on("C-keep", "EV-1", "attended")
    webdb.merge_contact("C-dup", "C-keep")
    assert _attendance_of("C-keep") == [("EV-1", "attended")]


def test_the_merge_leaves_other_contacts_attendance_alone():
    _pair()
    _contact("C-other", "B", "b@x.example.org")
    _on("C-other", "EV-1", "invited")
    _on("C-other", "EV-1", "attended")
    _on("C-dup", "EV-1", "invited")
    webdb.merge_contact("C-dup", "C-keep")
    assert _attendance_of("C-other") == [("EV-1", "attended"), ("EV-1", "invited")]


# ---- phones, target gifts, aliases, Google links (contact_merge.move_rows) ----
# A merge used to carry none of these: the dup's phone row was orphaned, and its target gift
# and donation alias kept pointing at a contact that no longer existed.

import contact_phones
import google_contacts


def _phone(cid, phone):
    contact_phones.ensure_table()
    with webdb._conn() as c:
        c.execute("INSERT INTO contact_phones (contact_id, phone) VALUES (?,?)", (cid, phone))


def _phone_of(cid):
    with webdb._conn() as c:
        r = c.execute("SELECT phone FROM contact_phones WHERE contact_id=?", (cid,)).fetchone()
    return r[0] if r else None


def test_the_dups_numbers_join_the_keepers_deduped_on_the_last_ten_digits():
    _pair()
    _phone("C-keep", "+91 90000 00547")
    _phone("C-dup", "9000000547, +1 (857) 555-0117")   # first is the keeper's number again
    res = webdb.merge_contact("C-dup", "C-keep", "u")
    assert _phone_of("C-keep") == "+91 90000 00547, +1 (857) 555-0117"
    assert _phone_of("C-dup") is None
    assert res["moved"]["contact_phones"] == 1


def test_a_keeper_without_a_phone_takes_the_dups():
    _pair()
    _phone("C-dup", "+1 (857) 555-0117")
    webdb.merge_contact("C-dup", "C-keep", "u")
    assert _phone_of("C-keep") == "+1 (857) 555-0117"
    assert _phone_of("C-dup") is None


def test_the_change_log_says_the_phone_changed_but_not_the_number():
    _pair()
    _phone("C-dup", "+1 (857) 555-0117")
    webdb.merge_contact("C-dup", "C-keep", "u")
    rows = [r for r in webdb.rows("changelog") if r["row_id"] == "C-keep" and r["field"] == "phone"]
    assert [r["new"] for r in rows] == ["(merged)"]
    assert not any("225" in str(r.get("new") or "") + str(r.get("old") or "") for r in webdb.rows("changelog"))


def test_no_phone_rows_means_no_phone_change():
    _pair()
    res = webdb.merge_contact("C-dup", "C-keep", "u")
    assert res["moved"]["contact_phones"] == 0
    assert not [r for r in webdb.rows("changelog") if r["field"] == "phone"]


def test_target_gifts_and_aliases_follow_the_keeper():
    _pair()
    webdb.insert("target_gifts", {"target_id": "ACC-1:AF India", "account_id": "ACC-1", "contact_id": "C-dup"})
    webdb.insert("donation_aliases", {"alias": "a example", "account_id": "ACC-1", "contact_id": "C-dup"})
    res = webdb.merge_contact("C-dup", "C-keep", "u")
    assert webdb.one("target_gifts", "target_id", "ACC-1:AF India")["contact_id"] == "C-keep"
    assert webdb.one("donation_aliases", "alias", "a example")["contact_id"] == "C-keep"
    assert res["moved"]["target_gifts"] == 1 and res["moved"]["donation_aliases"] == 1


def _link(owner, cid, rn):
    google_contacts._ensure()
    with webdb._conn() as c:
        google_contacts._link(c, owner, cid, rn, "etag", "hash", "1", "2026-10-26 00:00")


def _links():
    with webdb._conn() as c:
        return sorted((r[0], r[1], r[2], r[3]) for r in c.execute(
            "SELECT owner, contact_id, resource_name, pushed_hash FROM google_contact_links"))


def test_a_dups_google_link_passes_to_a_keeper_with_none_in_that_book():
    """Cleared hash: the next push rewrites that person as the keeper (and its link key)."""
    _pair()
    _link("asha", "C-dup", "people/p1")
    webdb.merge_contact("C-dup", "C-keep", "u")
    assert _links() == [("asha", "C-keep", "people/p1", "")]


def _queued():
    with webdb._conn() as c:
        return sorted((r[0], r[1], r[2], r[3]) for r in c.execute(
            "SELECT owner, resource_name, contact_id, keeper_id FROM google_contact_deletes"))


def test_where_the_keeper_is_already_linked_the_dups_link_goes_and_its_person_is_queued():
    """Both linked in asha's book: the dup's row is deleted and its person queued for the next
    push (which deletes it only if the push created it). Meera's book: repointed as before."""
    _pair()
    _link("asha", "C-keep", "people/k1")
    _link("asha", "C-dup", "people/p1")
    _link("meera", "C-dup", "people/p2")
    res = webdb.merge_contact("C-dup", "C-keep", "u")
    assert _links() == [("asha", "C-keep", "people/k1", "hash"),
                        ("meera", "C-keep", "people/p2", "")]
    assert _queued() == [("asha", "people/p1", "C-dup", "C-keep")]
    assert res["moved"]["google_contact_links"] == 1 and res["moved"]["google_contact_deletes"] == 1


def test_a_dup_linked_to_the_keepers_own_person_is_dropped_not_queued():
    _pair()
    _link("asha", "C-keep", "people/k1")
    _link("asha", "C-dup", "people/k1")
    webdb.merge_contact("C-dup", "C-keep", "u")
    assert _links() == [("asha", "C-keep", "people/k1", "hash")] and _queued() == []


def test_a_merge_runs_when_the_lazy_tables_do_not_exist_yet():
    _pair()
    res = webdb.merge_contact("C-dup", "C-keep", "u")
    assert res["moved"]["contact_phones"] == 0 and res["moved"]["google_contact_links"] == 0
    assert res["moved"]["google_contact_deletes"] == 0
