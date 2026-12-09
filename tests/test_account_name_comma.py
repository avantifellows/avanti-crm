"""An account name may not contain a comma (account_names.py).

contacts.account is a comma-separated list of account NAMES, so "A, B" reads as two accounts
that don't exist and the account can never show a contact (a donor, 10 Nov 2026). People are
refused with a message; automated creators swap the comma for " · ".
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import account_names  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
from apierrors import UserError  # noqa: E402

COMMA = "Sample (Sample Foundation, SCPL)"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _create(name):
    return server.saveRecord("u", {"table": "Accounts", "values": {"account_name": name, "type": "Corporate"}})


def test_clean_and_check():
    assert account_names.clean("Shah, Ravi") == "Shah · Ravi"
    assert account_names.clean("A ,B,  C,") == "A · B · C"
    assert account_names.clean("Plain Name") == "Plain Name"
    assert account_names.check("  Plain Name ") == "Plain Name"
    with pytest.raises(UserError, match="comma"):
        account_names.check("A, B")


def test_create_with_comma_is_refused(db):
    with pytest.raises(UserError) as e:
        _create(COMMA)
    assert "·" in str(e.value) and "/" in str(e.value)   # tells the person what to use instead
    assert not webdb.rows("accounts")


def test_clean_name_creates(db):
    r = _create("Sample (Sample Foundation · SCPL)")
    assert r["ok"] and webdb.one("accounts", "account_id", r["id"])["account_name"] == "Sample (Sample Foundation · SCPL)"


def test_rename_with_comma_is_refused(db):
    aid = _create("Sample Group")["id"]
    with pytest.raises(UserError):
        server.saveRecord("u", {"table": "Accounts", "rowNum": aid,
                                "values": {"account_name": COMMA, "type": "Corporate"}})
    assert webdb.one("accounts", "account_id", aid)["account_name"] == "Sample Group"
    # a clean rename still goes through and carries the contacts along
    webdb.insert("contacts", {"contact_id": "C-1", "full_name": "Pat", "account": "Sample Group"})
    server.saveRecord("u", {"table": "Accounts", "rowNum": aid,
                            "values": {"account_name": "Sample · SCPL", "type": "Corporate"}})
    assert server._acct_names(webdb.one("contacts", "contact_id", "C-1")) == ["Sample · SCPL"]


def test_assign_contact_refuses_comma(db):
    webdb.insert("contacts", {"contact_id": "C-1", "full_name": "Pat", "account": "Acme Trust"})
    with pytest.raises(UserError):
        server.assignContact("u", "C-1", COMMA)
    assert webdb.one("contacts", "contact_id", "C-1")["account"] == "Acme Trust"
    assert server.assignContact("u", "C-1", "Sample Group")["ok"]
    assert server._acct_names(webdb.one("contacts", "contact_id", "C-1")) == ["Acme Trust", "Sample Group"]


def test_webdb_backstops(db):
    with pytest.raises(UserError):
        webdb.insert("accounts", {"account_id": "ACC-X", "account_name": "A, B"})
    webdb.insert("accounts", {"account_id": "ACC-X", "account_name": "A"})
    with pytest.raises(UserError):
        webdb.update_fields("accounts", "account_id", "ACC-X", {"account_name": "A, B"})
    with pytest.raises(UserError):
        webdb.rename_account("A", "A, B")
    assert webdb.one("accounts", "account_id", "ACC-X")["account_name"] == "A"


def test_gift_donor_with_comma_gets_a_linkable_account(db):
    """ensure_individual_accounts names the account from the gift; "Shah, Ravi" becomes
    "Shah · Ravi" so the contact it makes actually shows on the account."""
    webdb.insert("donations", {"donation_id": "D-1", "donor_name": "Shah, Ravi",
                               "donor_email": "ravi@example.com", "amount": 100000,
                               "currency": "INR", "tag_type": "Individual", "account_id": ""})
    webdb.ensure_individual_accounts()
    acc = [a for a in webdb.rows("accounts") if a.get("type") == "Individual"]
    assert [a["account_name"] for a in acc] == ["Shah · Ravi"]
    ct = [c for c in webdb.rows("contacts") if c.get("primary_email") == "ravi@example.com"][0]
    assert ct["full_name"] == "Shah, Ravi"                      # the person's own spelling kept
    assert server._acct_names(ct) == ["Shah · Ravi"]            # and it links to the account
    assert webdb.one("donations", "donation_id", "D-1")["account_id"] == acc[0]["account_id"]


def test_create_with_a_name_in_use_is_refused(db):
    _create("Asha Rao")
    with pytest.raises(UserError, match="already called"):
        _create("asha rao")          # case does not make it a different account


def test_rename_onto_a_name_in_use_is_refused(db):
    _create("Asha Rao")
    other = _create("Asharao")["id"]
    with pytest.raises(UserError, match="already called"):
        server.saveRecord("u", {"table": "Accounts", "rowNum": other,
                                "values": {"account_name": "Asha Rao", "type": "Corporate"}})


def test_resaving_an_account_under_its_own_name_is_fine(db):
    aid = _create("Ravi Test")["id"]
    server.saveRecord("u", {"table": "Accounts", "rowNum": aid,
                            "values": {"account_name": "Ravi Test", "type": "Individual"}})
    assert webdb.one("accounts", "account_id", aid)["type"] == "Individual"


def test_an_archived_account_still_holds_its_name(db):
    aid = _create("Old Trust")["id"]
    webdb.update_fields("accounts", "account_id", aid, {"archived": "1"})
    with pytest.raises(UserError, match="already called"):
        _create("Old Trust")
