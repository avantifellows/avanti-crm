"""Who a receipt goes to and is copied to (receipt_recipient.py): set once per account in the
Recipients popup, stored on the contacts (receipt_role) and the account (receipt_cc), and what
sendReceipt actually uses. Until a role is set, the automatic rule and #655's partner copy hold."""
import asyncio
import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import receipt_queue  # noqa: E402
import receipt_recipient as rr  # noqa: E402
import receipts  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402
from apierrors import UserError  # noqa: E402

STD = receipts.CC_EMAIL


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    monkeypatch.setattr(server, "_is_editor", lambda u: u == "ed@x")
    monkeypatch.setattr(server, "_file_receipt_pdf", lambda *a, **k: "https://drive.google.com/file/d/FAKE/view")
    # A couple on one account, linked as partners: both contacts have an email.
    webdb.insert("accounts", {"account_id": "ACC-C", "account_name": "Rao Family", "type": "Individual"})
    webdb.insert("contacts", {"contact_id": "C-1", "full_name": "Asha Rao", "account": "Rao Family",
                              "primary_email": "asha@example.com", "partner_id": "C-2"})
    webdb.insert("contacts", {"contact_id": "C-2", "full_name": "Ravi Rao", "account": "Rao Family",
                              "primary_email": "ravi@example.com", "partner_id": "C-1"})
    for did in ("G-1", "G-2"):
        webdb.insert("donations", {"donation_id": did, "platform": "Stripe", "entity": "AF USA",
                                   "date": "2026-10-01", "amount": 500.0, "tag_type": "Individual",
                                   "account_id": "ACC-C", "account_name": "Rao Family",
                                   "donor_name": "Asha Rao", "source": "stripe_api", "donor_email": "",
                                   "receipt_link": "https://drive.google.com/file/d/FAKEFAKEFAKEFAKEFAKE1/view"})
    return p


def _item(did="G-1"):
    q = receipt_queue.listReceiptQueue("ed@x", since="2026-01-01")
    return next(i for i in q["items"]["ready"] if i["donation_id"] == did)


def _addrs(s):
    return [a.strip() for a in s.split(",") if a.strip()]


def test_before_anyone_chooses_the_page_shows_what_send_will_do(db):
    it = _item()
    assert it["to"] == "asha@example.com" and it["to_name"] == "Asha Rao" and it["to_source"] == "contact"
    assert not it["chosen"]
    assert _addrs(it["cc"]) == _addrs(STD) + ["ravi@example.com"]        # #655's partner copy
    assert {o["email"]: o["shown"] for o in it["options"]} == {"asha@example.com": "to", "ravi@example.com": "cc"}
    sent = server.sendReceipt("ed@x", "G-1")
    assert sent["to"] == it["to"] and _addrs(sent["cc"]) == _addrs(it["cc"])


def test_roles_are_stored_on_the_contacts_and_apply_to_every_receipt(db):
    out = rr.setReceiptRecipients("ed@x", "ACC-C", {"C-1": "cc", "C-2": "to"}, STD, ["G-1", "G-2"])
    assert webdb.one("contacts", "contact_id", "C-2")["receipt_role"] == "to"
    assert webdb.one("contacts", "contact_id", "C-1")["receipt_role"] == "cc"
    for did in ("G-1", "G-2"):
        assert out[did]["to"] == "ravi@example.com" and out[did]["to_source"] == "contacts"
        assert _addrs(out[did]["cc"]) == ["asha@example.com"] + _addrs(STD)
    sent = server.sendReceipt("ed@x", "G-2")
    assert sent["to"] == "ravi@example.com" and _addrs(sent["cc"])[0] == "asha@example.com"
    log = webdb.rows("changelog", "row_id = 'C-2' AND action = 'receipt-role'")
    assert log and log[-1]["new"] == "to"


def test_once_chosen_the_partner_is_not_added_back(db):
    rr.setReceiptRecipients("ed@x", "ACC-C", {"C-1": "to", "C-2": ""}, STD)
    sent = server.sendReceipt("ed@x", "G-1")
    assert sent["to"] == "asha@example.com" and "ravi@example.com" not in sent["cc"]


def test_both_on_to(db):
    rr.setReceiptRecipients("ed@x", "ACC-C", {"C-1": "to", "C-2": "to"}, STD)
    it = _item()
    assert _addrs(it["to"]) == ["asha@example.com", "ravi@example.com"]
    assert it["to_name"] == "Asha Rao, Ravi Rao"


def test_the_avanti_copies_are_editable_per_account(db):
    rr.setReceiptRecipients("ed@x", "ACC-C", {}, "grants@avantifellowsusa.org\nboard@example.org")
    assert webdb.one("accounts", "account_id", "ACC-C")["receipt_cc"] == "grants@avantifellowsusa.org, board@example.org"
    it = _item()
    assert it["cc_custom"] == "1" and "staff@usa.example.org" not in it["cc"]
    assert "board@example.org" in server.sendReceipt("ed@x", "G-1")["cc"]


def test_saving_the_standard_list_stores_blank_and_an_empty_box_stores_none(db):
    rr.setReceiptRecipients("ed@x", "ACC-C", {}, STD.replace(", ", "\n"))
    assert not webdb.one("accounts", "account_id", "ACC-C")["receipt_cc"]
    rr.setReceiptRecipients("ed@x", "ACC-C", {"C-1": "to", "C-2": ""}, "")
    assert webdb.one("accounts", "account_id", "ACC-C")["receipt_cc"] == "none"
    assert server.sendReceipt("ed@x", "G-1")["cc"] == ""


def test_a_role_beats_the_payment_platforms_address(db):
    webdb.update_fields("donations", "donation_id", "G-1", {"donor_email": "stripe@example.com"})
    assert _item()["to_source"] == "gift"
    rr.setReceiptRecipients("ed@x", "ACC-C", {"C-2": "to"}, STD)
    assert server._receipt_donor_email(webdb.one("donations", "donation_id", "G-1")) == "ravi@example.com"


@pytest.mark.parametrize("roles,cc", [({"C-1": "boss"}, ""), ({"C-9": "to"}, ""), ({}, "not-an-email")])
def test_bad_input_is_refused_and_nothing_changes(db, roles, cc):
    with pytest.raises(ValueError):
        rr.setReceiptRecipients("ed@x", "ACC-C", roles, cc)
    assert not (webdb.one("accounts", "account_id", "ACC-C").get("receipt_cc") or "")
    assert not (webdb.one("contacts", "contact_id", "C-1").get("receipt_role") or "")


def test_only_an_editor_can_change_it(db):
    with pytest.raises(PermissionError):
        rr.setReceiptRecipients("viewer@x", "ACC-C", {"C-1": "to"}, STD)


def test_a_contact_off_the_account_is_a_user_error_with_its_message(db):
    # 10 Nov 2026: a contact not tagged to the account came back as a 500 "Something went
    # wrong (ref b9b2c4b2)" because the refusal was a plain ValueError.
    with pytest.raises(UserError, match="Not a contact on this account: C-9"):
        rr.setReceiptRecipients("ed@x", "ACC-C", {"C-1": "to", "C-9": "cc"}, STD)


@pytest.mark.parametrize("who,roles,cc,status,msg", [
    ("ed@x", {"C-9": "to"}, STD, 400, "Not a contact on this account: C-9"),
    ("ed@x", {"C-1": "boss"}, STD, 400, "A role is to, cc or blank, not boss"),
    ("ed@x", {}, "not-an-email", 400, "Not an email address: not-an-email"),
    ("viewer@x", {"C-1": "to"}, STD, 403, "Only an editor can change who receipts go to"),
])
def test_the_popup_gets_the_refusal_not_a_500(db, monkeypatch, who, roles, cc, status, msg):
    monkeypatch.setattr(server, "_rpc_allowed", lambda m, u: True)
    r = asyncio.run(server.run_rpc("setReceiptRecipients", ["ACC-C", roles, cc], who))
    assert r.status_code == status
    assert json.loads(r.body)["error"] == msg


def test_an_archived_contact_is_not_offered(db):
    webdb.update_fields("contacts", "contact_id", "C-2", {"archived": "1"})
    assert [o["email"] for o in _item()["options"]] == ["asha@example.com"]


def _node(expr):
    import json, pathlib, shutil, subprocess
    if not shutil.which("node"):
        pytest.skip("node not installed")
    src = (pathlib.Path(__file__).parent.parent / "apps_script" / "modules" / "bank_recon.js").read_text()
    a = src.index("var _RQ_TO_SRC=")
    b = src.index("function _rqRecipients(")
    js = ("function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/\"/g,'&quot;');}"
          "function _canEdit(){return true;} var CUR_RQ_TAB='ready';\n" + src[a:b]
          + f"\nprocess.stdout.write(JSON.stringify({expr}));")
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def test_goes_to_names_the_person_and_who_is_copied():
    import json
    it = {"donation_id": "G-1", "to": "ravi@example.com", "to_name": "Ravi Rao", "to_source": "contacts",
          "cc": "asha@example.com, grants@x.example.org", "cc_contacts": ["Asha Rao"], "cc_custom": "", "chosen": "1",
          "options": [{"name": "Asha Rao"}, {"name": "Ravi Rao"}]}
    html = _node(f"_rqToCell({json.dumps(it)})")
    assert "Ravi Rao" in html and "cc Asha Rao, Avanti team" in html and "Recipients…" in html
    assert "contacts on this account" not in html          # chosen already: no nudge
    it.update(chosen="", cc_contacts=[])
    assert "2 contacts on this account" in _node(f"_rqToCell({json.dumps(it)})")


def test_goes_to_says_when_there_is_no_email():
    html = _node("_rqToCell({donation_id:'G-2',to:'',options:[],cc_custom:''})")
    assert "no email on file" in html
