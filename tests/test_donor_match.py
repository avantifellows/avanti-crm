"""A gift whose name fits a donor but whose email is another one waits for a person (donor_match.py).

Covers both places a gift gets its donor: donations_ingest.match_donation (file and API imports) and
webdb.ensure_individual_accounts (Stripe, Razorpay, the giving pages). All people are made up."""
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import donations_ingest as di  # noqa: E402
import donor_match  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    acct("ACC-OLD", "Test Donor")
    contact("C-OLD", "Test Donor", "Test Donor", "old@example.com")
    return p


def acct(aid, name, typ="Individual"):
    webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": typ})


def contact(cid, name, account, email="", other="", **kw):
    webdb.insert("contacts", {"contact_id": cid, "full_name": name, "account": account,
                              "primary_email": email, "other_emails": other, **kw})


def gift(did="G1", name="Test Donor", email="new@example.org", **kw):
    webdb.insert("donations", {"donation_id": did, "platform": "Razorpay", "entity": "AF India",
                               "source": "razorpay_api", "date": "2026-11-28", "amount": 2500.0, "currency": "INR",
                               "donor_name": name, "account_name": name, "donor_email": email,
                               "tag_type": "Individual", "account_id": "", **kw})
    return did


def row(did="G1"):
    return webdb.one("donations", "donation_id", did)


def match(name="Test Donor", email="new@example.org", **kw):
    return di.match_donation({"donor_name": name, "account_name": name, "donor_email": email,
                              "tag_type": "Individual", **kw}, di.build_match_indexes())


# --- the giving pages, Stripe and Razorpay ----------------------------------------------------

def test_same_name_other_email_is_held_with_a_suggestion(db):
    gift()
    out = webdb.ensure_individual_accounts()
    g = row()
    assert not g["account_id"] and not g["contact_id"] and donor_match.held(g)
    h = json.loads(g["tag_hint"])
    assert (h["account_id"], h["gift_email"], h["known_email"]) == ("ACC-OLD", "new@example.org", "old@example.com")
    assert out["held_to_confirm"] == 1 and out["accounts_created"] == 0
    assert webdb.ensure_individual_accounts()["held_to_confirm"] == 0      # held once, not logged each run


@pytest.mark.parametrize("email", ["old@example.com", " OLD@Example.com", "second@example.com", ""])
def test_a_known_email_or_none_is_credited_as_before(db, email):
    webdb.update_fields("contacts", "contact_id", "C-OLD", {"other_emails": "third@example.com; second@example.com"})
    gift(email=email)
    webdb.ensure_individual_accounts()
    assert row()["account_id"] == "ACC-OLD"


def test_a_donor_with_no_email_on_file_is_not_held(db):
    webdb.update_fields("contacts", "contact_id", "C-OLD", {"primary_email": ""})
    gift()
    webdb.ensure_individual_accounts()
    assert row()["account_id"] == "ACC-OLD"


def test_the_emails_own_contact_wins_over_the_name(db):
    acct("ACC-NEW", "Test Donor (Pune)")
    contact("C-NEW", "Test Donor", "Test Donor (Pune)", "new@example.org")
    gift()
    webdb.ensure_individual_accounts()
    assert row()["account_id"] == "ACC-NEW"


def test_confirming_once_is_remembered(db):
    gift()
    webdb.ensure_individual_accounts()
    server.mapDonation("asha@example.org", "G1", "ACC-OLD", addAlias=False)
    gift("G2")
    webdb.ensure_individual_accounts()
    assert row("G1")["account_id"] == row("G2")["account_id"] == "ACC-OLD"


def test_saying_it_is_someone_else_is_remembered(db):
    gift()
    webdb.ensure_individual_accounts()
    acct("ACC-NEW", "Test Donor (Pune)")
    server.mapDonation("asha@example.org", "G1", "ACC-NEW", addAlias=False)
    made = [c for c in webdb.rows("contacts") if c["account"] == "Test Donor (Pune)"]
    assert [c["primary_email"] for c in made] == ["new@example.org"]
    gift("G2")
    webdb.ensure_individual_accounts()
    assert row("G2")["account_id"] == "ACC-NEW"
    assert match()["account_id"] == "ACC-NEW"
    # The receipt carries the donor's own name, and goes to them and not to their namesake.
    assert server._receipt_donor_name(row("G1")) == "Test Donor"
    assert server._receipt_donor_email(dict(row("G1"), donor_email="")) == "new@example.org"
    webdb.update_fields("contacts", "contact_id", "C-OLD", {"primary_email": ""})
    old = {"account_id": "ACC-OLD", "donor_name": "Test Donor"}
    assert server._receipt_donor_email(old) == ""
    assert server._receipt_donor_email(old, webdb.rows("contacts")) == ""


def test_a_persons_own_tag_is_never_undone(db):
    acct("ACC-CO", "Acme Trust", "Corporate")
    gift(account_id="ACC-CO", tag_source="manual_ui")
    webdb.update_fields("donations", "donation_id", "G1", {"account_id": "ACC-CO"})
    webdb.ensure_individual_accounts()
    assert row()["account_id"] == "ACC-CO"


def test_two_new_people_with_one_name_in_the_same_run(db):
    gift("G1", "Asha Example", "a@example.org")
    gift("G2", "Asha Example", "b@example.org")
    webdb.ensure_individual_accounts()
    assert row("G1")["account_id"] and donor_match.held(row("G2"))
    assert len([a for a in webdb.rows("accounts") if a["account_name"] == "Asha Example"]) == 1


# --- imports that match by name ---------------------------------------------------------------

@pytest.mark.parametrize("how", ["alias", "contact", "account"])
def test_import_holds_whichever_way_the_name_matched(db, how):
    name = "Test Donor"
    if how == "alias":
        name = "T Donor"
        webdb.insert("donation_aliases", {"alias": name, "account_id": "ACC-OLD", "contact_id": "",
                                          "added_by": "t", "added_at": ""})
    if how == "account":
        webdb.update_fields("contacts", "contact_id", "C-OLD", {"full_name": "Someone Else"})
    d = match(name)
    assert d["account_id"] == d["contact_id"] == ""
    assert json.loads(d["tag_hint"])["account_id"] == "ACC-OLD"
    assert "tag_hint" not in match(name, "old@example.com")
    assert match(name, "old@example.com")["account_id"] == "ACC-OLD"
    assert match(name, "")["account_id"] == "ACC-OLD"


def test_import_reads_other_emails(db):
    webdb.update_fields("contacts", "contact_id", "C-OLD", {"other_emails": "work@example.net"})
    assert match("T. D.", "work@example.net")["account_id"] == "ACC-OLD"


def test_the_donors_own_contact_beats_a_twin_on_the_employers_account(db):
    acct("ACC-CO", "Acme Trust", "Corporate")
    contact("C-TWIN", "Test Donor", "Acme Trust", "old@example.com")
    d = match(email="old@example.com")
    assert (d["account_id"], d["contact_id"]) == ("ACC-OLD", "C-OLD")


def test_a_company_name_is_not_held(db):
    acct("ACC-CO", "Acme Trust", "Corporate")
    contact("C-CO", "Ravi Test", "Acme Trust", "ravi@example.net")
    assert match("Acme Trust", "someone@example.net")["account_id"] == "ACC-CO"


def test_reimport_keeps_the_hold_and_a_hand_tag(db):
    base = {"platform": "Bonterra", "entity": "AF USA", "date": "2026-11-28", "amount": 50.0, "source": "csv:t",
            "donor_name": "Test Donor", "account_name": "Test Donor", "donor_email": "new@example.org",
            "tag_type": "Individual"}
    def load():
        di.persist_import("csv:t", [dict(base, donation_id="G1")], skip_reconcile=True)
    webdb.insert("donations", dict(base, donation_id="G1", account_id="ACC-OLD", contact_id="C-OLD"))
    load()
    assert donor_match.held(row()) and not row()["contact_id"]      # the old automatic match is not restored
    server.mapDonation("asha@example.org", "G1", "ACC-OLD", addAlias=False)
    load()
    assert row()["account_id"] == "ACC-OLD" and row()["tag_source"] == "manual_ui"


def test_tagging_one_gift_does_not_sweep_up_a_held_one(db):
    gift("G1")
    webdb.ensure_individual_accounts()
    webdb.insert("donations", {"donation_id": "G3", "platform": "Chase", "entity": "AF USA", "amount": 10.0,
                               "date": "2026-11-01", "donor_name": "Test Donor", "account_id": ""})
    server.mapDonation("asha@example.org", "G3", "ACC-OLD", addAlias=True)
    assert donor_match.held(row("G1"))


@pytest.mark.parametrize("raw,want", [
    ("Asha.Example+give@gmail.com", "ashaexample@gmail.com"), ("ashaexample@googlemail.com", "ashaexample@gmail.com"),
    ("a.b@example.org", "a.b@example.org"), ("void@razorpay.com", ""), ("Not shared by donor", ""), (None, "")])
def test_norm_email(raw, want):
    assert donor_match.norm_email(raw) == want


# --- the chip ---------------------------------------------------------------------------------

@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_chip_asks_and_the_dialog_shows_both_emails():
    js = r"""
var window=globalThis;function esc(s){return String(s==null?'':s);}var aesc=esc;function _canEdit(){return true;}
var EL={},BOX='',PICK=[],OPEN=[];
function _openTagModal(){OPEN=[].slice.call(arguments);}function _tagSearchChanged(){}function _tagPick(a,n){PICK=[a,n];}
var document={getElementById:function(i){return EL[i]=EL[i]||{insertAdjacentHTML:function(w,h){BOX=h;}};}};
""" + (ROOT / "apps_script/modules/donor_hints.js").read_text() + r"""
var h={account_id:'ACC-OLD',account_name:'Test Donor',account_type:'Individual',name:'Test Donor',source:'email_differs',
  gift_email:'new@example.org',known_email:'old@example.com'};
var t={donation_id:'G1',donor_name:'Test Donor',amount:2500,currency:'INR',date:'2026-11-28',tag_hint:JSON.stringify(h)};
var chip=_donorHintChip(t);_tagFromHint('G1');
console.log(JSON.stringify({chip:chip,box:BOX,pick:PICK,cur:OPEN[7],reason:EL.tagReason.value,
  tagged:_donorHintChip(Object.assign({},t,{account_id:'ACC-OLD'}))}));
"""
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout
    r = json.loads(out)
    assert "Same person? Test Donor" in r["chip"] and r["tagged"] == ""
    assert "new@example.org" in r["box"] and "old@example.com" in r["box"]
    assert r["pick"] == ["ACC-OLD", "Test Donor"] and r["cur"] == "INR"
    assert "new@example.org" in r["reason"]
