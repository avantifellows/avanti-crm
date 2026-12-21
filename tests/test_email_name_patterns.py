"""The subject-line name pass must not turn bookkeeping buckets into donors.

`link_profiles.run_process_emails` matches a message to an account when the account's
name phrase appears in the subject. The catch-all account for unrestricted gifts reduced
to the one word "Unrestricted", so a prize mailing about "unrestricted prize funding"
was filed on it, and the account's AI summary then told the team to chase the prize
there. The anonymous-gift buckets reduce the same way. Both words are on
`NAME_BLOCKLIST`; real donor names still match.
"""
import pandas as pd

import link_profiles as lp


def _accounts(*rows):
    return pd.DataFrame([{"account_id": aid, "account_name": name, "legal_name": ""}
                         for aid, name in rows])


def _matches(subject, patterns):
    return {aid for pat, aid, _ in patterns if pat.search(subject)}


def test_bucket_accounts_get_no_name_pattern():
    accts = _accounts(("ACC-UNRES", "Unrestricted (Example Pool)"),
                      ("ACC-ANON", "Anonymous (Test Bucket)"),
                      ("ACC-ANON2", "Anonymous (Sample)"))
    pats = lp.build_name_patterns(accts, lp.NAME_BLOCKLIST)
    assert pats == []
    assert _matches("Ravi, apply for $1M+ in unrestricted prize funding", pats) == set()
    assert _matches("An anonymous gift arrived", pats) == set()


def test_a_real_donor_name_still_matches_the_subject():
    accts = _accounts(("ACC-EXAMPLE", "Example Foundation (India)"),
                      ("ACC-UNRES", "Unrestricted (Example Pool)"))
    pats = lp.build_name_patterns(accts, lp.NAME_BLOCKLIST)
    assert [(aid, phrase) for _, aid, phrase in pats] == [("ACC-EXAMPLE", "Example")]
    assert _matches("Example: unrestricted grant renewal", pats) == {"ACC-EXAMPLE"}


def test_org_config_blocklist_is_honoured():
    accts = _accounts(("ACC-SAMPLE", "Sample Corp"))
    assert len(lp.build_name_patterns(accts, lp.NAME_BLOCKLIST)) == 1
    assert lp.build_name_patterns(accts, lp.NAME_BLOCKLIST | {"sample corp"}) == []


def test_run_process_emails_uses_the_shared_builder():
    import inspect
    assert "build_name_patterns(accounts, blocked)" in inspect.getsource(lp.run_process_emails)
