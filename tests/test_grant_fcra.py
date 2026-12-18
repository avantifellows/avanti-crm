"""FC / NFC is a grant fact (grant_fcra.py, Dec 2026).

Pinned here: the read rule (own value, else the account's), the account roll-up, the one-time
backfill (blanks only, never re-fills a value cleared on purpose), inheritance on create, the
inline edit from the grant page with enum validation, and the Giving row reading the grant.
"""
import pytest

import grant_fcra

USER = "owner@example.org"


# ---------------------------------------------------------------- the pure rules

def test_a_grant_reads_its_own_value_first():
    assert grant_fcra.for_grant({"fc_nfc": "FC"}, {"fc_nfc": "NFC"}) == "FC"


def test_an_unclassified_grant_falls_back_to_its_account():
    assert grant_fcra.for_grant({"fc_nfc": ""}, {"fc_nfc": "NFC"}) == "NFC"
    assert grant_fcra.for_grant({}, None) == ""


def test_the_account_rolls_up_its_live_grants():
    grants = [{"fc_nfc": "FC"}, {"fc_nfc": "FC"}, {"fc_nfc": ""}]
    assert grant_fcra.for_account(grants, "NFC") == "FC"
    assert grant_fcra.for_account(grants + [{"fc_nfc": "NFC"}], "") == grant_fcra.MIXED


def test_an_archived_grant_does_not_count_in_the_roll_up():
    assert grant_fcra.for_account([{"fc_nfc": "FC"}, {"fc_nfc": "NFC", "archived": "1"}], "") == "FC"


def test_no_classified_grant_shows_the_accounts_own_field():
    assert grant_fcra.for_account([{"fc_nfc": ""}], "NFC") == "NFC"


def test_a_new_grant_takes_the_pick_else_the_account():
    accts = [{"account_name": "Example Foundation", "fc_nfc": "FC"}]
    assert grant_fcra.on_create({"account": "Example Foundation"}, accts) == "FC"
    assert grant_fcra.on_create({"account": "Example Foundation", "fc_nfc": "NFC"}, accts) == "NFC"
    assert grant_fcra.on_create({"account": "Acme Trust"}, accts) == ""


# ---------------------------------------------------------------- against a database

@pytest.fixture
def crm(tmp_path, monkeypatch):
    import datastore
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    for aid, name, fc in (("ACC-EXF", "Example Foundation", "FC"),
                          ("ACC-ACME", "Acme Trust", "NFC"),
                          ("ACC-SMP", "Sample Corp", "")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": "Foundation",
                                  "fc_nfc": fc, "archived": ""})
    for gid, acct, fc in (("G-EXF", "Example Foundation", ""),     # blank → FC
                          ("G-ACME", "Acme Trust", ""),            # blank → NFC
                          ("G-SET", "Acme Trust", "FC"),           # someone's pick, kept
                          ("G-SMP", "Sample Corp", "")):           # account has none → blank
        webdb.insert("grants", {"grant_id": gid, "grant_code": gid, "account": acct,
                                "grant_name": gid, "status": "Signed", "entity": "AF India",
                                "currency": "INR", "fc_nfc": fc, "archived": ""})
    return webdb


def _rerun(webdb):
    """ensure_schema() already ran the once-only backfill on an empty table; re-arm it."""
    with webdb._conn() as c:
        c.execute("DELETE FROM app_config WHERE key='migration_done:grant_fc_nfc_from_account'")
    webdb.ensure_schema(force=True)


def _fc(webdb, gid):
    return webdb.one("grants", "grant_id", gid)["fc_nfc"]


def test_the_backfill_copies_the_account_onto_blank_grants(crm):
    _rerun(crm)
    assert (_fc(crm, "G-EXF"), _fc(crm, "G-ACME"), _fc(crm, "G-SMP")) == ("FC", "NFC", "")


def test_the_backfill_never_overwrites_a_grant_already_set(crm):
    _rerun(crm)
    assert _fc(crm, "G-SET") == "FC"


def test_a_value_cleared_on_purpose_stays_cleared(crm):
    _rerun(crm)
    crm.update_fields("grants", "grant_id", "G-EXF", {"fc_nfc": ""})
    crm.ensure_schema(force=True)   # every cron job re-runs the migrations; this one must not
    assert _fc(crm, "G-EXF") == ""


def test_a_new_grant_inherits_its_accounts_value(crm):
    import server
    res = server.saveRecord(USER, {"table": "Grants", "values": {
        "account": "Example Foundation", "grant_name": "New ask", "grant_code": "EXF-NEW",
        "status": "Sent", "entity": "AF India", "currency": "INR"}})
    assert _fc(crm, res["id"]) == "FC"


def test_the_grant_page_edits_it_inline_and_refuses_a_bad_value(crm):
    import server
    server.setInlineField(USER, "grant", "G-ACME", "fc_nfc", "FC")
    assert _fc(crm, "G-ACME") == "FC"
    with pytest.raises(ValueError):
        server.setInlineField(USER, "grant", "G-ACME", "fc_nfc", "Maybe")


def test_likelihood_is_editable_inline_too(crm):
    import server
    server.setInlineField(USER, "grant", "G-ACME", "likelihood", "High")
    assert crm.one("grants", "grant_id", "G-ACME")["likelihood"] == "High"
    with pytest.raises(ValueError):
        server.setInlineField(USER, "grant", "G-ACME", "likelihood", "Certain")
