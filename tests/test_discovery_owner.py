"""Discovery owner: the mailbox the mail is in decides, and the fallback is only for no clue.

Until Nov 2026 every discovered contact without a known-domain account went to one fixed
person (a teammate, 2,034 open "Tag contact" tasks when they left), although the email itself
said whose correspondent it was.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import discovery_owner as do

TEAM = [
    {"initials": "AS", "email": "owner@avantifellows.org",
     "other_emails": "owner@avantifellowsusa.org", "active": "1"},
    {"initials": "VG", "email": "asha@avantifellows.org", "other_emails": "", "active": "1"},
    {"initials": "PC", "email": "rohan@avantifellows.org", "other_emails": "", "active": ""},
]


def test_mailbox_slug_matches_the_token_convention():
    assert do.mailbox_slug("owner@avantifellows.org") == "owner"
    assert do.mailbox_slug("owner@avantifellowsusa.org") == "owner_avantifellowsusa"
    assert do.mailbox_slug("meera.singh@avantifellows.org") == "meera_singh"


def test_mailbox_map_covers_aliases_and_skips_leavers():
    m = do.mailbox_map(TEAM)
    assert m["owner"] == "AS" and m["owner_avantifellowsusa"] == "AS"
    assert m["asha"] == "VG"
    assert "rohan" not in m                      # inactive: never handed new work


def test_clue_is_the_mailbox_with_the_most_mail():
    emails = [
        {"viewing_user": "asha", "sender": "donor@newco.org", "to_recipients": "asha@avantifellows.org"},
        {"viewing_user": "owner", "sender": "owner@avantifellows.org",
         "to_recipients": '"A Donor" <donor@newco.org>', "cc_recipients": ""},
        {"viewing_user": "owner_avantifellowsusa", "sender": "donor@newco.org", "to_recipients": "x@y.org"},
        {"viewing_user": "rohan", "sender": "donor@newco.org"},          # leaver: ignored
        {"viewing_user": "ceos", "sender": "donor@newco.org"},            # shared box: ignored
    ]
    clues = do.mailbox_clues(["donor@newco.org", "nobody@else.org"], emails, do.mailbox_map(TEAM))
    assert clues == {"donor@newco.org": "AS"}       # 2 of the owner's mailboxes beat 1 of Asha's


def test_owner_order_domain_poc_then_mailbox_then_fallback():
    clues = {"donor@newco.org": "VG"}
    assert do.owner_for({"suggested_owner": "RK"}, "donor@newco.org", clues) == "RK"
    assert do.owner_for({"suggested_owner": ""}, "donor@newco.org", clues) == "VG"
    assert do.owner_for({}, "stranger@x.org", clues) == do.FALLBACK_OWNER == "MD"


# --- link or task? (10 Nov 2026: 2,068 Tag-contact tasks closed by hand, 70% unwanted) ---

ACCOUNTS = [
    {"account_name": "Zeta Trust", "domain": "", "legal_name": ""},
    {"account_id": "ACC-ZEN", "account_name": "Zenlant", "domain": "zenl.com"},
    {"account_name": "Demo Advisory Foundation", "domain": ""},
    {"account_name": "Old Co", "domain": "oldco.com", "archived": "1"},
    {"account_name": "Avanti Fellows USA (AF USA)", "domain": ""},
    {"account_name": "Example Bank", "domain": ""},
    {"account_name": "Acme Holdings", "domain": ""},
]


def test_links_by_saved_domain_and_by_name_stem():
    assert do.resolve_account("s@zenl.com", ACCOUNTS, []) == ("Zenlant", "domain_exact")
    assert do.resolve_account("r@zeta.org", ACCOUNTS, []) == ("Zeta Trust", "account_name_word")


def test_never_links_own_domain_free_mail_archived_or_our_bank(monkeypatch):
    import org_config
    monkeypatch.setattr(org_config, "_overrides", {"our_bank_domains": ["examplebank.example"]})
    assert do.resolve_account("x@avanti.in", ACCOUNTS, []) == ("", "own_domain")   # was → AF USA by name
    assert do.resolve_account("x@gmail.com", ACCOUNTS, [])[0] == ""
    assert do.resolve_account("x@oldco.com", ACCOUNTS, [])[0] == ""                # archived account
    peers = [{"primary_email": "rm@examplebank.example", "account": "Example Bank"}]
    assert do.resolve_account("y@examplebank.example", ACCOUNTS, peers)[0] == ""          # a banker, not the CSR arm


def test_colleagues_link_only_as_a_majority():
    one_of_many = [{"primary_email": "a@advisory-co.test", "account": "Demo Advisory Foundation"}] + [
        {"primary_email": f"p{i}@advisory-co.test", "account": ""} for i in range(5)]
    assert do.resolve_account("new@advisory-co.test", ACCOUNTS, one_of_many)[0] == ""     # one mislink must not spread
    majority = [{"primary_email": "a@acmeh.com", "account": "Acme Holdings"},
                {"primary_email": "b@acmeh.com", "account": "Acme Holdings"},
                {"primary_email": "c@acmeh.com", "account": ""},
                {"primary_email": "d@acmeh.com", "account": "Acme Holdings", "archived": "1"}]
    assert do.resolve_account("new@acmeh.com", ACCOUNTS, majority) == ("Acme Holdings", "colleagues")
    split = [{"primary_email": "a@two.org", "account": "Zenlant"},
             {"primary_email": "b@two.org", "account": "Acme Holdings"}]
    assert do.resolve_account("new@two.org", ACCOUNTS, split)[0] == ""


def test_addressed_by_us_is_to_and_cc_of_our_sent_mail():
    emails = [
        {"sender": "owner@avantifellows.org", "is_sent": True,
         "to_recipients": '"P" <p@newco.org>', "cc_recipients": "q@newco.org"},
        {"sender": "Asha <asha@avantifellows.org>", "is_sent": 0,   # scheduled send: no SENT label
         "to_recipients": "r@newco.org"},
        {"sender": "s@newco.org", "is_sent": 0, "to_recipients": "owner@avantifellows.org, t@newco.org"},
    ]
    assert do.addressed_by_us(emails) >= {"p@newco.org", "q@newco.org", "r@newco.org"}
    assert "s@newco.org" not in do.addressed_by_us(emails)
    assert "t@newco.org" not in do.addressed_by_us(emails)


def test_task_only_for_people_we_wrote_to_and_never_institutions():
    wrote = {"p@newco.org", "prof@iitb.ac.in", "x@harvard.edu", "y@meity.gov.in", "info@newco.org"}
    assert do.needs_task("p@newco.org", wrote)
    assert not do.needs_task("stranger@newco.org", wrote)       # no two-way mail
    assert not do.needs_task("prof@iitb.ac.in", wrote)
    assert not do.needs_task("x@harvard.edu", wrote)
    assert not do.needs_task("y@meity.gov.in", wrote)
    assert not do.needs_task("info@newco.org", wrote)           # a mailbox, not a person
    assert do.is_institution("a@nic.in") is False and do.is_institution("a@up.nic.in")
    assert not do.is_institution("a@academy.org")


def test_promote_discoveries_links_tasks_and_drops(monkeypatch, tmp_path):
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(tmp_path / "crm.sqlite"))
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(tmp_path / "crm.sqlite"), raising=False)
    webdb.ensure_schema()
    import person_gate
    import server

    disc = [{"kind": "contact", "status": "new", "name": n, "detail": e, "why": "x"} for n, e in [
        ("Sanjay", "sanjay@zenl.com"), ("Wrote", "w@vendorco.com"),
        ("Silent", "s@vendorco.com"), ("Prof", "prof@iitb.ac.in")]]
    tables = {"discoveries": disc, "accounts": ACCOUNTS, "contacts": [], "team": [],
              "emails": [{"sender": "owner@avantifellows.org", "is_sent": 1,
                          "to_recipients": "w@vendorco.com, prof@iitb.ac.in"}]}
    monkeypatch.setattr(server, "_rows", lambda t, *a, **k: tables.get(t, []))
    monkeypatch.setattr(person_gate, "screen", lambda pending, **k: (list(pending), []))
    saved, tasks = [], []
    def save(u, p):
        if p["table"] == "Institutions":
            made.append(p["values"]["legal_name"])
            return {"id": "INST-T"}
        saved.append(p["values"])
        webdb.insert("contacts", {"contact_id": f"C-{len(saved)}", **p["values"]})
        return {"id": f"C-{len(saved)}"}
    made = []
    monkeypatch.setattr(server, "saveRecord", save)
    monkeypatch.setattr(server, "createTask", lambda u, v: tasks.append(v))

    res = server.promoteDiscoveries("system")
    by = {v["primary_email"]: v.get("account", "") for v in saved}
    assert made == ["Zenlant"]      # its domain says where he works: the institution, not the account
    assert webdb.one("contacts", "contact_id", "C-1")["institution_id"] == "INST-T"
    assert by == {"sanjay@zenl.com": "", "w@vendorco.com": "",
                  "s@vendorco.com": "", "prof@iitb.ac.in": ""}
    assert [t["title"].split("<")[1].split(">")[0] for t in tasks] == ["w@vendorco.com"]
    assert res["tasks_created"] == 1 and res["contacts_added"] == 4
    assert res["linked_by"] == {"institution": 1}
