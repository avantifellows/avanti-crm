"""Mailing lists: schema, catalog + membership RPCs, tombstone semantics,
bulk actions, and the parquet snapshot/seed round-trip. No network (the
Mailchimp API pull is exercised by mailchimp_api.run only, not here)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
from tests.conftest import USER  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402

U = USER


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    now = webdb.now_iso()
    for cid, nm in [("C-1", "Ana"), ("C-2", "Bo"), ("C-3", "Cy")]:
        webdb.insert("contacts", {"contact_id": cid, "full_name": nm,
                                  "primary_email": cid + "@x.example.com", "mail_status": "subscribed",
                                  "created_by": "t", "created_at": now})
    import mailchimp_api as _mc
    for nm, fam in [("Donors USA", "FR"), ("Prospects India", "FR"), ("Website Entry", "Comms")]:
        webdb.insert("mailing_lists", {"list_name": nm, "label": nm, "family": fam,
                                       "mc_audience_id": _mc.MASTER_AUDIENCE, "mc_tag": nm,
                                       "membership_kind": "tag", "active": "1", "sort_order": 0,
                                       "created_by": "t", "created_at": now})
    webdb.insert("contact_lists", {"contact_id": "C-1", "list_name": "Donors USA",
                                   "source": "mailchimp", "added_by": "t", "added_at": now})
    return p


def test_schema_has_pk(db):
    with webdb._conn() as c:
        assert c.execute("PRAGMA index_list('contact_lists')").fetchall(), "composite PK missing"


def test_catalog_counts(db):
    r = server.getMailingLists(U)
    counts = {x["list_name"]: x["count"] for x in r["lists"]}
    assert counts["Donors USA"] == 1 and counts["Prospects India"] == 0
    assert r["total_in_any_list"] == 1
    fams = {x["list_name"]: x["family"] for x in r["lists"]}
    assert fams["Website Entry"] == "Comms"


def test_members_and_contact_lists(db):
    m = server.getMailingListMembers(U, "Donors USA")
    assert [x["id"] for x in m["members"]] == ["C-1"]
    assert server.getContactLists(U, "C-1")["member"] == ["Donors USA"]


def test_add_remove_tombstone(db):
    # add C-2 (manual), then remove C-1 → tombstone, not resurrected on re-list
    server.setContactList(U, "C-2", "Prospects India", True)
    assert "Prospects India" in server.getContactLists(U, "C-2")["member"]
    server.setContactList(U, "C-1", "Donors USA", False)
    assert server.getContactLists(U, "C-1")["member"] == []
    rows = [r for r in webdb.rows("contact_lists")
            if r["contact_id"] == "C-1" and r["list_name"] == "Donors USA"]
    assert rows and rows[0]["source"] == "removed"          # tombstone kept
    assert server.getMailingLists(U)  # counts recompute; removed excluded
    assert {x["list_name"]: x["count"] for x in server.getMailingLists(U)["lists"]}["Donors USA"] == 0


def test_bulk_and_unknown_list(db):
    out = server.bulkSetContactList(U, ["C-1", "C-2", "C-3"], "Website Entry", True)
    assert out["updated"] == 3 and out["count"] == 3
    with pytest.raises(ValueError):
        server.setContactList(U, "C-1", "No Such List", True)


def test_listcontacts_exposes_lists(db):
    lists = {c["id"]: c["lists"] for c in server.listContacts(U)}
    assert lists["C-1"] == ["Donors USA"]


def test_contact_kinds(db):
    # C-1 is on Donors USA (a list) but donor-ness needs a donation; add signals
    webdb.insert("contacts", {"contact_id": "C-imp", "full_name": "Raw One",
                              "primary_email": "raw@x.example.com", "created_by": "crowdrise",
                              "created_at": webdb.now_iso()})
    webdb.insert("contacts", {"contact_id": "C-corr", "full_name": "Mailer",
                              "primary_email": "corr@x.example.com", "created_by": "system",
                              "created_at": webdb.now_iso()})
    k = webdb.contact_kinds()
    assert k["C-imp"] == "imported"          # raw import, no signal
    assert k["C-corr"] == "correspondent"    # email-derived counts as real


def test_sync_list_tags_diff(db):
    import mailchimp_api as mc
    # C-1 is in 'Donors USA' (a tag-list). MC map: C-1 exists, subscribed, no tag.
    existing = {"c-1@x.example.com": {"tags": set(), "status": "subscribed", "merge": {}}}
    # add a tombstone to exercise removal
    mc_now = webdb.now_iso()
    with webdb._conn() as c:
        c.execute("INSERT INTO contact_lists(contact_id,list_name,source,added_by,added_at) "
                  "VALUES('C-2','Website Entry','removed',?,?)", ("t", mc_now))
    existing["c-2@x.example.com"] = {"tags": {"Website Entry"}, "status": "subscribed", "merge": {}}
    out = mc._sync_list_tags(existing, dry_run=True, key="k")
    assert out["tag_adds"] == 1 and out["tag_removes"] == 1   # add Donors USA to C-1, remove Website Entry from C-2


def test_pull_statuses(db):
    import mailchimp_api as mc
    existing = {"c-1@x.example.com": {"tags": set(), "status": "unsubscribed", "merge": {}}}
    out = mc._pull_statuses(existing, dry_run=False)
    assert out["status_pulled"] == 1
    c1 = [c for c in webdb.rows("contacts") if c["contact_id"] == "C-1"][0]
    assert c1["mail_status"] == "unsubscribed"


def test_list_suggestions(db):
    now = webdb.now_iso()
    # C-2 gave to AF USA (not on Donors USA) → should be suggested
    webdb.insert("donations", {"donation_id": "D-1", "contact_id": "C-2", "entity": "AF USA",
                               "amount": 500, "tag_type": "Individual", "date": "2026-01-01"})
    # C-3 gave to AF USA too but via a junk/bounce email → filtered out
    webdb.update_fields("contacts", "contact_id", "C-3",
                        {"primary_email": "x@doclist.example.com"})
    webdb.insert("donations", {"donation_id": "D-2", "contact_id": "C-3", "entity": "AF USA",
                               "amount": 500, "tag_type": "Individual", "date": "2026-01-01"})
    # C-1 is ALREADY on Donors USA (from the fixture) → must not be suggested
    r = server.getListSuggestions(U, "Donors USA")
    ids = {s["id"] for s in r["suggestions"]}
    assert r["supported"] and "C-2" in ids           # a real US donor, suggested
    assert "C-1" not in ids                            # already a member
    assert "C-3" not in ids                            # junk/bounce email filtered
    assert server.getListSuggestions(U, "Peers India")["supported"] is False   # manual list


def test_snapshot_seed_roundtrip(db, tmp_path, monkeypatch):
    server.setContactList(U, "C-2", "Prospects India", True)
    n = webdb.export_mailing_to_parquet(push=False)
    assert n.get("contact_lists", 0) >= 1 and n.get("mailing_lists", 0) == 3
    # wipe the live tables, then seed from the snapshot
    with webdb._conn() as c:
        c.execute("DELETE FROM contact_lists")
        c.execute("DELETE FROM mailing_lists")
    webdb._seed_mailing()
    assert len(webdb.rows("mailing_lists")) == 3
    assert any(r["contact_id"] == "C-2" and r["list_name"] == "Prospects India"
               for r in webdb.rows("contact_lists"))


def test_contact_push_is_gated_off_by_default(db, monkeypatch):
    """The CRM → Mailchimp contact push must be a hard no-op unless
    AVANTI_MAILCHIMP_PUSH=1, and must not touch the network to find that out."""
    import mailchimp_api as mc
    monkeypatch.delenv(mc.PUSH_ENV, raising=False)

    def boom(*a, **kw):   # any network/creds use here is the bug
        raise AssertionError("push_all_contacts hit the API while disabled")
    monkeypatch.setattr(mc, "_load_key", boom)
    monkeypatch.setattr(mc, "_req", boom)

    assert mc.push_enabled() is False
    r = mc.push_all_contacts(dry_run=False, existing={})
    assert r["disabled"] is True
    assert r["created"] == 0 and r["tagged"] == 0 and r["enriched"] == 0

    monkeypatch.setenv(mc.PUSH_ENV, "1")
    assert mc.push_enabled() is True
    with pytest.raises(AssertionError):        # gate open → it proceeds to the API
        mc.push_all_contacts(dry_run=True, existing={})
