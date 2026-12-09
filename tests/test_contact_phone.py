"""Contact phone numbers are admin-only: they live in contact_phones, never on the contact row."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import contact_phones
import server
import webdb

EDITOR = "ravi@avantifellows.org"   # seeded by crm_full as an active editor, not an admin


def test_admin_sets_and_reads_a_phone(crm_full):
    r = contact_phones.setContactPhone(crm_full.user, "C-1", " +91 90000 00080 ,, +1 415 555 0100 ")
    assert r["phone"] == "+91 90000 00080, +1 415 555 0100"
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == "+91 90000 00080, +1 415 555 0100"
    contact_phones.setContactPhone(crm_full.user, "C-1", "")
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == ""


def test_non_admin_is_refused_both_ways(crm_full):
    contact_phones.setContactPhone(crm_full.user, "C-1", "+91 90000 00080")
    with pytest.raises(PermissionError):
        contact_phones.getContactPhone(EDITOR, "C-1")
    with pytest.raises(PermissionError):
        contact_phones.setContactPhone(EDITOR, "C-1", "123")
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == "+91 90000 00080"


def test_phone_never_reaches_the_shared_read_paths(crm_full):
    contact_phones.setContactPhone(crm_full.user, "C-1", "+91 90000 00080")
    form = server.getFormConfig(crm_full.user, "Contacts", "C-1")
    assert "phone" not in {f["name"] for f in form["fields"]}
    row = next(c for c in webdb.rows("contacts") if c["contact_id"] == "C-1")
    assert "97400" not in " ".join(str(v) for v in row.values())
    full = server.getContactFull(crm_full.user, "C-1")
    assert "97400" not in repr(full)
    # the change log says a phone changed, never what it is
    log = [r for r in webdb.rows("changelog") if r.get("row_id") == "C-1" and r.get("field") == "phone"]
    assert log and all("97400" not in (r.get("new", "") + r.get("old", "")) for r in log)


def test_unknown_contact_is_an_error(crm_full):
    with pytest.raises(ValueError):
        contact_phones.setContactPhone(crm_full.user, "C-NOPE", "123")


def test_backfill_from_own_address_book(crm_full):
    import private_contacts
    webdb.insert("contacts", {"contact_id": "C-2", "full_name": "Asha Rao", "primary_email": "",
                              "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("contacts", {"contact_id": "C-3", "full_name": "Has Phone", "primary_email": "hp@x.test",
                              "created_by": "test", "created_at": webdb.now_iso()})
    contact_phones.setContactPhone(crm_full.user, "C-3", "+1 212 555 0199")
    row = lambda n, e, p: {"first_name": "", "last_name": "", "full_name": n, "org": "", "title": "",
                           "emails": e, "phones": p, "city": "", "region": "", "country": "",
                           "notes": "", "labels": ""}
    private_contacts.replace_for_owner(crm_full.user, [
        row("Steve M", "other@x.test · S@Example.org", "+1 212 555 0100 · +1 917 555 0101"),
        row("Asha Rao", "", "+91 90000 00000"),
        row("Has Phone", "hp@x.test", "+1 917 555 0999"),
    ])
    private_contacts.replace_for_owner(EDITOR, [row("Asha Rao", "", "+91 11111 11111")])

    dry = contact_phones.backfillPhonesFromMyContacts(crm_full.user)
    assert [h["contact_id"] for h in dry["by_email"]] == ["C-1"]          # email match, case-insensitive
    assert dry["by_email"][0]["phone"] == "+1 212 555 0100, +1 917 555 0101"
    assert [h["contact_id"] for h in dry["by_name_unapplied"]] == ["C-2"]  # name-only: reported
    assert dry["by_name_unapplied"][0]["phone"] == "+91 90000 00000"       # own book, not the editor's
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == ""   # dry run wrote nothing

    contact_phones.backfillPhonesFromMyContacts(crm_full.user, apply=True)
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"].startswith("+1 212")
    assert contact_phones.getContactPhone(crm_full.user, "C-2")["phone"] == ""   # name tier not applied
    assert contact_phones.getContactPhone(crm_full.user, "C-3")["phone"] == "+1 212 555 0199"  # never overwritten
    with pytest.raises(PermissionError):
        contact_phones.backfillPhonesFromMyContacts(EDITOR)


def test_normalize_splits_every_separator_and_drops_repeats():
    n = contact_phones.normalize
    assert n("+919000000547 ::: 9000000547") == "+919000000547"
    assert n("+91 222 555 7987 ::: +91 22-25550000, +91 90000-00040") == \
        "+91 222 555 7987, +91 22-25550000, +91 90000-00040"
    assert n("(415) 555-0186, +14155550186") == "(415) 555-0186"
    assert n("+1 212 555 0100 · +1 917 555 0101") == "+1 212 555 0100, +1 917 555 0101"
    assert n(" , ::: ") == ""


def test_normalize_all_cleans_stored_rows(crm_full):
    contact_phones.ensure_table()
    with webdb._conn() as c:
        c.execute("INSERT INTO contact_phones VALUES ('C-1', '+919000000547 ::: 9000000547', 'x', '')")
    assert contact_phones.normalize_all() == 1
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == "+919000000547"
    assert contact_phones.normalize_all() == 0


def test_normalize_strips_invisible_marks_and_non_numbers():
    # what an iPhone card pastes: bidi marks, non-breaking spaces and a non-breaking hyphen
    assert contact_phones.normalize("‪+1\xa0(857)\xa0555‑0117‬") == "+1 (857) 555-0117"
    # a float-mangled spreadsheet value (20 digits) and an extension stub are not phones
    assert contact_phones.normalize("18022120017733800000, 1234, +91 90000 00869") == "+91 90000 00869"


def test_a_typed_non_number_is_refused_not_silently_cleared(crm_full):
    contact_phones.setContactPhone(crm_full.user, "C-1", "+91 90000 00080")
    with pytest.raises(ValueError, match="not a phone number"):
        contact_phones.setContactPhone(crm_full.user, "C-1", "1234")
    assert contact_phones.getContactPhone(crm_full.user, "C-1")["phone"] == "+91 90000 00080"
