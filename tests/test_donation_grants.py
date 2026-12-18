"""A gift paid against a grant (donation_grants.py): the link, its checks, and Giving leaving it
out of the account's own giving."""
import pytest

import donation_grants
import giving_history

from tests.conftest import USER  # noqa: E402


def _seed(webdb):
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-SIS", "account_name": "Sample Sister Org", "type": "Foundation",
                              "created_by": "t", "created_at": now})
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation",
                              "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-FLEX", "grant_code": "EXF-FLEX", "account": "Sample Sister Org",
                            "grant_name": "Flexible", "status": "Approved", "entity": "AF India", "currency": "INR",
                            "fy27_amount": "5000", "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-US", "grant_code": "EXF-US", "account": "Sample Sister Org",
                            "grant_name": "US side", "status": "Approved", "entity": "AF USA", "currency": "USD",
                            "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-ACME", "grant_code": "EXF-ACME", "account": "Acme Trust",
                            "grant_name": "Labs", "status": "Signed", "entity": "AF India", "currency": "INR",
                            "created_by": "t", "created_at": now})
    for did, amt in (("DON-T1", "40"), ("DON-T2", "10")):    # two USD transfers to AF India
        webdb.insert("donations", {"donation_id": did, "account_id": "ACC-SIS", "entity": "AF India",
                                   "currency": "USD", "amount": amt, "date": "2026-05-01", "tag_type": "Institution",
                                   "source": "afusa_india_transfer"})


def test_link_checks_entity_and_account_and_is_logged(crm_full):
    import webdb
    _seed(webdb)
    donation_grants.setDonationGrant(USER, "DON-T1", "GR-FLEX")
    assert webdb.one("donations", "donation_id", "DON-T1")["grant_id"] == "GR-FLEX"
    log = webdb.rows("changelog", "row_id=? AND field=?", ("DON-T1", "grant_id"))
    assert log and log[-1]["new"] == "GR-FLEX"
    with pytest.raises(ValueError, match="AF USA"):
        donation_grants.setDonationGrant(USER, "DON-T1", "GR-US")         # the other entity's grant
    with pytest.raises(ValueError, match="account"):
        donation_grants.setDonationGrant(USER, "DON-T1", "GR-ACME")       # another funder's grant
    donation_grants.setDonationGrant(USER, "DON-T1", "")
    assert webdb.one("donations", "donation_id", "DON-T1")["grant_id"] == ""


def test_a_tranche_is_not_the_accounts_own_giving(crm_full):
    import webdb
    _seed(webdb)
    rows = webdb.rows("donations")
    both = giving_history.past_giving(rows, {"ACC-SIS"})["ACC-SIS"]["AF India"]
    assert both["n"] == 2
    donation_grants.setDonationGrant(USER, "DON-T1", "GR-FLEX")
    one = giving_history.past_giving(webdb.rows("donations"), {"ACC-SIS"})["ACC-SIS"]["AF India"]
    assert one["n"] == 1 and one["total"] == pytest.approx(both["total"] / 5), "only the unlinked $10 is left"
    donation_grants.setDonationGrant(USER, "DON-T2", "GR-FLEX")
    assert "ACC-SIS" not in giving_history.past_giving(webdb.rows("donations"), {"ACC-SIS"}), \
        "every gift a tranche: no giving of its own, so the sheet falls back to the account's grants"


def test_transfer_grant_reads_the_code_from_org_config(crm_full):
    import org_config
    import webdb
    _seed(webdb)
    assert donation_grants.transfer_grant() == ""                       # no AFU-ORG here
    with org_config.override(afusa_transfer_grant_code="EXF-FLEX"):
        assert donation_grants.transfer_grant() == "GR-FLEX"
