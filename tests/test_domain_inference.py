"""A contact domain decides an email's account only when the domain's owner is clear.

`link_profiles.run_process_emails` files a message under an account by, among other passes,
the domain of a counterparty's address. Besides the typed `accounts.domain`, it INFERRED a
domain from the addresses of each account's contacts — first come, first served. Two staff
of Acmeconsult (a CSR consultancy that works for several funders) are contacts on ACC-SAMPLECO, so
every acmeconsult.co.in thread, whichever funder it was about, landed on Sampleco: in Nov 2026,
444 of Sampleco's 561 email events in 90 days. The same rule gave all of a large employer's
mail to whichever employee-donor was read first. `build_domain_map` now leaves such a
domain to the exact-address pass.
"""
import json
import os

import pandas as pd

import account_domains
import datastore
import link_profiles as lp


def _accounts(*rows, type_col="account_type"):
    return pd.DataFrame([{"account_id": a, "account_name": n, "domain": d, type_col: t}
                         for a, n, d, t in rows])


def test_a_consultants_domain_goes_to_none_of_its_clients():
    """Sampleco is read first and holds two Acmeconsult people — it used to win the whole domain."""
    acc = _accounts(("ACC-SAMPLECO", "Sampleco", "", "Corporate"),
                    ("ACC-EXCAP", "Example Capital", "", "Corporate"))
    e2a = {"a@acmeconsult.co.in": "ACC-SAMPLECO", "b@acmeconsult.co.in": "ACC-SAMPLECO",
           "c@acmeconsult.co.in": "ACC-EXCAP", "d@acmeconsult.co.in": "ACC-EXCAP",
           "syed@sampleco-info.test": "ACC-SAMPLECO"}
    dmap, shared = lp.build_domain_map(acc, e2a)
    assert "acmeconsult.co.in" not in dmap
    assert shared["acmeconsult.co.in"] == {"ACC-SAMPLECO", "ACC-EXCAP"}
    assert dmap["sampleco-info.test"] == "ACC-SAMPLECO"        # a domain only Sampleco's people use


def test_an_employer_of_several_individual_donors_is_not_one_of_them():
    acc = _accounts(("ACC-IND-A", "A", "", "Individual"), ("ACC-IND-B", "B", "", "Individual"))
    dmap, shared = lp.build_domain_map(acc, {"a@employer.com": "ACC-IND-A", "b@employer.com": "ACC-IND-B"})
    assert "employer.com" not in dmap and "employer.com" in shared


def test_an_organisation_holding_most_of_a_domains_people_keeps_it():
    """Zenco's own contacts outweigh one alumnus who is a contact on another account."""
    acc = _accounts(("ACC-MCK", "Zenco", "", "Corporate"), ("ACC-CONV", "Sample Fund", "", "Foundation"))
    e2a = {f"p{i}@zenco.com": "ACC-MCK" for i in range(3)} | {"x@zenco.com": "ACC-CONV"}
    dmap, shared = lp.build_domain_map(acc, e2a)
    assert dmap["zenco.com"] == "ACC-MCK" and not shared


def test_a_majority_needs_two_people_and_more_than_half():
    acc = _accounts(("ACC-A", "A", "", "Corporate"), ("ACC-B", "B", "", "Corporate"))
    one_each = {"a@x.org": "ACC-A", "b@x.org": "ACC-B"}
    two_two = {"a@x.org": "ACC-A", "b@x.org": "ACC-A", "c@x.org": "ACC-B", "d@x.org": "ACC-B"}
    assert "x.org" not in lp.build_domain_map(acc, one_each)[0]
    assert "x.org" not in lp.build_domain_map(acc, two_two)[0]


def test_an_individual_never_takes_a_shared_domain_by_majority():
    """Two family members at one employer don't make the employer's mail theirs."""
    acc = _accounts(("ACC-IND-A", "A", "", "Individual"), ("ACC-CO", "Co", "", "Corporate"))
    e2a = {"a@co.com": "ACC-IND-A", "a2@co.com": "ACC-IND-A", "z@co.com": "ACC-CO"}
    assert "co.com" not in lp.build_domain_map(acc, e2a)[0]


def test_a_typed_domain_and_an_alias_still_win():
    acc = _accounts(("ACC-SAMPLECO", "Sampleco", "", "Corporate"),
                    ("ACC-ACMECONSULT", "Acmeconsult", "acmeconsult.co.in", "Corporate"),
                    type_col="type")                                   # live-table column name
    e2a = {"a@acmeconsult.co.in": "ACC-SAMPLECO", "b@acmeconsult.co.in": "ACC-SAMPLECO",
           "c@bank.example": "ACC-SAMPLECO"}
    import org_config
    with org_config.override(domain_aliases={"bank.example": "ACC-ACMECONSULT"}):
        dmap, shared = lp.build_domain_map(acc, e2a)
    assert dmap["acmeconsult.co.in"] == "ACC-ACMECONSULT"
    assert dmap["bank.example"] == "ACC-ACMECONSULT"
    assert not shared


def test_a_consultant_thread_about_another_funder_no_longer_lands_on_the_first_reader(tmp_path, monkeypatch):
    """End to end through run_process_emails: the Acmeconsult person on the thread is Example Capital's
    contact, so the message is Example Capital's — and not Sampleco's by way of the domain."""
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    monkeypatch.chdir(tmp_path)
    _accounts(("ACC-SAMPLECO", "Sampleco", "", "Corporate"),
              ("ACC-EXCAP", "Example Capital", "", "Corporate")).to_parquet(tmp_path / "accounts.parquet")
    pd.DataFrame([{"contact_id": f"C{i}", "account": acct, "primary_email": em, "other_emails": None}
                  for i, (acct, em) in enumerate([("Sampleco", "a@acmeconsult.co.in"), ("Sampleco", "b@acmeconsult.co.in"),
                                                  ("Example Capital", "c@acmeconsult.co.in"),
                                                  ("Example Capital", "d@acmeconsult.co.in")])]
                 ).to_parquet(tmp_path / "contacts.parquet")
    os.makedirs("data")
    msg = {"id": "m1", "sender": "owner@avantifellows.org", "toRecipients": ["c@acmeconsult.co.in"],
           "ccRecipients": ["new.person@acmeconsult.co.in"], "subject": "Agreement draft",
           "snippet": "", "date": "2026-11-01T10:00:00+00:00", "labelIds": ["SENT"]}
    (tmp_path / "data" / "gmail_test.json").write_text(json.dumps({"threads": [{"id": "t1", "messages": [msg]}]}))
    monkeypatch.setattr(lp, "_donor_link_for", lambda e: None)
    lp.run_process_emails()
    row = pd.read_parquet(tmp_path / "emails.parquet").iloc[0]
    assert row["matched_account_ids"] == "ACC-EXCAP"
    assert "domain:" not in row["match_reasons"]


def test_learnt_domains_skip_a_domain_whose_people_sit_on_other_accounts():
    """account_domains.persist writes the LIVE record: Sampleco's two Acmeconsult people must not
    make acmeconsult.co.in Sampleco's typed domain while Acmeconsult's other people sit on other funders."""
    accts = [{"account_id": "D", "account_name": "Sampleco", "domain": ""},
             {"account_id": "N", "account_name": "Sample Bank", "domain": ""}]
    contacts = [{"account": "Sampleco", "primary_email": "a@acmeconsult.co.in"},
                {"account": "Sampleco", "primary_email": "b@acmeconsult.co.in"},
                {"account": "Sample Bank", "primary_email": "c@acmeconsult.co.in"},
                {"account": "Sample Bank", "primary_email": "d@acmeconsult.co.in"},
                {"account": "Sample Bank", "primary_email": "e@acmeconsult.co.in"}]
    got = account_domains.inferred(accts, contacts, lp.GENERIC_DOMAINS)
    assert "D" not in got
    assert got == {"N": "acmeconsult.co.in"}       # three of five: the clear holder
