"""Contact segments (contact_segments.py): the six-way split on the Contacts list.

Fake data only (public repo)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
from tests.conftest import USER  # noqa: E402
import contact_segments as cs  # noqa: E402

IN, US = cs.INDIA, cs.USA


def seg(**kw):
    base = dict(staff=False, gifts=[], lists=[], collaborator=False, funnel_sides=[], side="")
    base.update(kw)
    return cs.segment_for(**base)


# --- the rule, one fact at a time ---------------------------------------------------------
def test_untagged_by_default():
    assert seg()["segment"] == cs.UNTAGGED


def test_staff_beats_everything():
    r = seg(staff=True, gifts=[("2026-01-01", US)], lists=["Donors USA"], collaborator=True)
    assert r["segment"] == cs.STAFF


def test_donor_entity_is_the_latest_gift_and_both_are_exposed():
    r = seg(gifts=[("2025-05-01", IN), ("2026-02-01", US), ("2024-01-01", IN)])
    assert r["segment"] == "Existing US Donors"
    assert r["entities"] == [IN, US]
    r = seg(gifts=[("2026-06-01", IN), ("2026-02-01", US)])
    assert r["segment"] == "Existing India Donors"


def test_blank_or_unknown_entity_never_breaks_the_list():
    assert seg(gifts=[("2026-01-01", "")])["segment"] == "Existing India Donors"
    assert seg(gifts=[("2026-05-01", "Elsewhere"), ("2026-01-01", US)])["segment"] == "Existing US Donors"


def test_gift_beats_lists_and_collaborator():
    r = seg(gifts=[("2026-01-01", IN)], lists=["Prospects USA", "Collaborators"], collaborator=True)
    assert r["segment"] == "Existing India Donors"


def test_donor_lists():
    assert seg(lists=["Donors USA"])["segment"] == "Existing US Donors"
    assert seg(lists=["Donors India"])["segment"] == "Existing India Donors"
    assert seg(lists=["Donors Europe"])["segment"] == "Existing India Donors"
    assert seg(lists=["Donors Global"], side=US)["segment"] == "Existing US Donors"


def test_donor_list_beats_collaborator():
    assert seg(lists=["Donors India"], collaborator=True)["segment"] == "Existing India Donors"


def test_collaborator_flag_or_list_beats_prospect():
    assert seg(collaborator=True, lists=["Prospects USA"])["segment"] == cs.COLLABORATORS
    assert seg(lists=["Collaborators", "Prospects India"])["segment"] == cs.COLLABORATORS
    assert seg(collaborator=True, funnel_sides=[US])["segment"] == cs.COLLABORATORS


def test_prospect_lists():
    assert seg(lists=["Prospects USA"])["segment"] == "Existing US Prospects"
    assert seg(lists=["Prospects India"])["segment"] == "Existing India Prospects"
    assert seg(lists=["Prospects Global"])["segment"] == "Existing India Prospects"
    assert seg(lists=["Prospects Europe"], side=US)["segment"] == "Existing US Prospects"
    # both regions: the contact's side decides, else India
    assert seg(lists=["Prospects USA", "Prospects India"], side=US)["segment"] == "Existing US Prospects"
    assert seg(lists=["Prospects USA", "Prospects India"])["segment"] == "Existing India Prospects"


def test_funnel_account_makes_a_prospect():
    assert seg(funnel_sides=[US])["segment"] == "Existing US Prospects"
    assert seg(funnel_sides=[""])["segment"] == "Existing India Prospects"


def test_unrelated_lists_do_not_segment():
    assert seg(lists=["All Contacts", "Peers USA"])["segment"] == cs.UNTAGGED


def test_six_segments():
    assert len(cs.SEGMENTS) == 6 and cs.STAFF not in cs.SEGMENTS


# --- compute(): the joins ----------------------------------------------------------------
def _acct(aid, name, typ="Individual", **kw):
    return dict({"account_id": aid, "account_name": name, "type": typ}, **kw)


def _ct(cid, email, account="", **kw):
    return dict({"contact_id": cid, "full_name": cid, "primary_email": email, "account": account}, **kw)


def _don(aid, entity, date, cid="", tag=""):
    return {"account_id": aid, "entity": entity, "date": date, "amount": "100",
            "currency": "USD", "tag_type": tag, "contact_id": cid, "source": "manual"}


def _compute(**kw):
    base = dict(contacts=[], accounts=[], donations=[], contact_lists=[], account_people=[],
                team=[], grants=[], target_gifts=[], giving_maps={})
    base.update(kw)
    return cs.compute(**base)


def test_compute_joins_names_people_and_own_gifts():
    accts = [_acct("ACC-EXAMPLE", "Example Foundation", "Foundation"),
             _acct("ACC-ACME", "Acme Trust", "Foundation"),
             _acct("ACC-SOLO", "Ravi Test")]
    out = _compute(
        accounts=accts,
        contacts=[_ct("C-A", "asha@example.org", "Example Foundation, Nowhere Co"),
                  _ct("C-B", "ravi@example.org"),          # tagged on Acme via account_people
                  _ct("C-C", "test.donor@example.com"),    # gave in own name via a platform
                  _ct("C-D", "nobody@example.com")],
        account_people=[{"account_id": "ACC-ACME", "contact_id": "C-B", "role": "champion"}],
        donations=[_don("ACC-EXAMPLE", IN, "2026-04-02"), _don("ACC-ACME", US, "2026-01-05"),
                   _don("ACC-GIVEFREELY", US, "2026-03-01", cid="C-C")])
    assert out["C-A"]["segment"] == "Existing India Donors"
    assert out["C-B"]["segment"] == "Existing US Donors"
    assert out["C-C"]["segment"] == "Existing US Donors"
    assert out["C-D"]["segment"] == cs.UNTAGGED


def test_compute_ignores_non_giving_pending_and_excluded_accounts():
    accts = [_acct("ACC-GIVEFREELY", "Give Freely", "Platform"),
             _acct("ACC-AFUSA", "AF USA", "Foundation"),
             _acct("ACC-ANON-US", "Anonymous (AF USA)"),
             _acct("ACC-EXAMPLE", "Example Foundation", "Foundation")]
    pending = dict(_don("ACC-EXAMPLE", US, "2026-01-01"), source="vo-pending")
    out = _compute(
        accounts=accts,
        contacts=[_ct("C-P", "p@example.com", "Give Freely"), _ct("C-U", "u@example.com", "AF USA"),
                  _ct("C-N", "n@example.com", "Anonymous (AF USA)"), _ct("C-E", "e@example.com", "Example Foundation")],
        donations=[_don("ACC-GIVEFREELY", US, "2026-01-01"), _don("ACC-AFUSA", US, "2026-01-01"),
                   _don("ACC-ANON-US", US, "2026-01-01"), pending,
                   _don("ACC-EXAMPLE", US, "2026-01-01", tag="Reimbursement")])
    assert {k: v["segment"] for k, v in out.items()} == dict.fromkeys(["C-P", "C-U", "C-N", "C-E"], cs.UNTAGGED)


def test_compute_reads_lists_live_and_skips_tombstones():
    out = _compute(
        contacts=[_ct("C-1", "a@example.com"), _ct("C-2", "b@example.com")],
        contact_lists=[{"contact_id": "C-1", "list_name": "Prospects USA", "source": "mailchimp"},
                       {"contact_id": "C-2", "list_name": "Donors India", "source": "removed"}])
    assert out["C-1"]["segment"] == "Existing US Prospects"
    assert out["C-2"]["segment"] == cs.UNTAGGED


def test_compute_staff_and_role_mailboxes():
    out = _compute(
        contacts=[_ct("C-S", "someone@avantifellows.org"), _ct("C-T", "ravi.personal@example.com"),
                  _ct("C-R", "info@example.org"), _ct("C-X", "asha@example.org")],
        team=[{"email": "x@example.net", "other_emails": "ravi.personal@example.com"}])
    assert out["C-S"]["segment"] == cs.STAFF
    assert out["C-T"]["segment"] == cs.STAFF
    assert out["C-R"]["segment"] == cs.STAFF
    assert out["C-X"]["segment"] == cs.UNTAGGED


def test_compute_funnel_stage_makes_prospect_with_grant_side():
    accts = [_acct("ACC-EXF", "Example Foundation", "Foundation"), _acct("ACC-SC", "Sample Corp", "Corporate")]
    out = _compute(
        accounts=accts,
        contacts=[_ct("C-1", "a@example.com", "Example Foundation"), _ct("C-2", "b@example.com", "Sample Corp")],
        grants=[{"grant_id": "G1", "account": "Example Foundation", "status": "Sent", "entity": US},
                {"grant_id": "G2", "account": "Sample Corp", "status": "Rejected", "entity": IN}])
    assert out["C-1"]["segment"] == "Existing US Prospects"
    assert out["C-2"]["segment"] == cs.UNTAGGED


def test_compute_collaborator_flag_is_text_one_only():
    out = _compute(contacts=[_ct("C-1", "a@example.com", collaborator="1"),
                             _ct("C-2", "b@example.com", collaborator="0")])
    assert out["C-1"]["segment"] == cs.COLLABORATORS
    assert out["C-2"]["segment"] == cs.UNTAGGED


# --- through the RPC ---------------------------------------------------------------------
@pytest.fixture
def db(tmp_path, monkeypatch):
    import datastore
    import webdb
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation",
                              "type": "Foundation", "created_by": "t", "created_at": now})
    for cid, em, acc in [("C-TEST01", "asha@example.org", "Example Foundation"),
                         ("C-TEST02", "ravi@example.com", "")]:
        webdb.insert("contacts", {"contact_id": cid, "full_name": cid, "primary_email": em,
                                  "account": acc, "created_by": "t", "created_at": now})
    webdb.insert("donations", {"donation_id": "D-1", "account_id": "ACC-EXAMPLE", "entity": US,
                               "date": "2026-05-01", "amount": 50, "currency": "USD"})
    webdb.insert("contact_lists", {"contact_id": "C-TEST02", "list_name": "Prospects India",
                                   "source": "manual", "added_by": "t", "added_at": now})
    return p


def test_list_contacts_carries_segment(db):
    import server
    rows = {r["id"]: r for r in server.listContacts(USER)}
    assert rows["C-TEST01"]["segment"] == "Existing US Donors"
    assert rows["C-TEST01"]["segment_entities"] == [US]
    assert rows["C-TEST02"]["segment"] == "Existing India Prospects"
    assert rows["C-TEST02"]["segment_why"] == "list: Prospects India"
