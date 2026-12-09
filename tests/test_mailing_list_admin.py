"""createMailingList: a CRM-only list that the Mailchimp sync never pushes."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
import datastore  # noqa: E402
import mailing_list_admin  # noqa: E402

U = "asha@example.org"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    monkeypatch.setattr(server, "_snapshot_mailing", lambda: None)
    monkeypatch.setattr(server, "_is_editor", lambda u: u == U)
    webdb.ensure_schema()
    webdb.insert("contacts", {"contact_id": "C-1", "full_name": "Ana", "primary_email": "a@x.example.com",
                              "created_by": "t", "created_at": webdb.now_iso()})
    return p


def test_create_and_fill(db):
    r = server.RPC["createMailingList"](U, "  Diwali 2026   Messaged ")
    assert r == {"ok": True, "list_name": "Diwali 2026 Messaged"}
    row = webdb.one("mailing_lists", "list_name", "Diwali 2026 Messaged")
    assert row["membership_kind"] == "crm" and row["family"] == "Outreach" and not row["mc_tag"]
    server.setContactList(U, "C-1", "Diwali 2026 Messaged", True)
    assert server.getContactLists(U, "C-1")["member"] == ["Diwali 2026 Messaged"]


def test_duplicate_and_blank_refused(db):
    mailing_list_admin.createMailingList(U, "Diwali 2026 Messaged")
    with pytest.raises(ValueError):
        mailing_list_admin.createMailingList(U, "diwali 2026 messaged")
    with pytest.raises(ValueError):
        mailing_list_admin.createMailingList(U, "   ")


def test_editor_only(db):
    with pytest.raises(PermissionError):
        mailing_list_admin.createMailingList("someone@else.example.org", "X")


def test_never_pushed_to_mailchimp(db, monkeypatch):
    import mailchimp_api
    mailing_list_admin.createMailingList(U, "Diwali 2026 Messaged")
    server.setContactList(U, "C-1", "Diwali 2026 Messaged", True)
    existing = {"a@x.example.com": {"status": "subscribed", "tags": set()}}
    out = mailchimp_api._sync_list_tags(existing, dry_run=True, key="k")
    assert out["tag_adds"] == 0
