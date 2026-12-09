"""Giving vehicles (giving_vehicle.py): the person behind a family foundation / DAF is an
individual donor for comms, while the vehicle stays a Foundation for money and its staff
contacts stay non-donors.

The crm_full fixture's Example Foundation (type Foundation) gave $50k (DON-1) and
has C-1, a person who works there, linked as a contact.
"""
import pytest

import giving_vehicle as gv

from tests.conftest import USER  # noqa: E402


def _contact(webdb, cid, name, account=""):
    webdb.insert("contacts", {"contact_id": cid, "account": account, "full_name": name,
                              "primary_email": f"{cid.lower()}@x.com", "created_by": "test",
                              "created_at": webdb.now_iso()})


def _row(server, cid):
    return next(r for r in server.listContacts(USER) if r["id"] == cid)


def test_person_behind_a_vehicle_is_a_donor_and_staff_are_not(crm_full):
    import server
    import webdb
    _contact(webdb, "C-9", "Asha Founder")               # not linked to the account by name
    assert _row(server, "C-9")["donor"] is False
    gv.setGivingVehicle(USER, "ACC-EXAMPLE", "Family foundation")
    gv.setVehiclePerson(USER, "ACC-EXAMPLE", "C-9", True)
    founder, staff = _row(server, "C-9"), _row(server, "C-1")
    assert founder["donor"] is True and founder["total_giving_usd"] > 0
    assert staff["donor"] is False and staff["total_giving_usd"] == 0
    # money is untouched: still the Foundation's, still one gift
    acct = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    assert acct["type"] == "Foundation"
    assert len(server.getDonations(USER, "ACC-EXAMPLE")["rows"]) == 1


def test_clearing_the_vehicle_drops_the_person(crm_full):
    import server
    import webdb
    _contact(webdb, "C-9", "Asha Founder")
    gv.setGivingVehicle(USER, "ACC-EXAMPLE", "DAF")
    gv.setVehiclePerson(USER, "ACC-EXAMPLE", "C-9", True)
    gv.setGivingVehicle(USER, "ACC-EXAMPLE", "")
    assert _row(server, "C-9")["donor"] is False
    gv.setGivingVehicle(USER, "ACC-EXAMPLE", "DAF")          # people are kept, so it comes back
    assert _row(server, "C-9")["donor"] is True
    gv.setVehiclePerson(USER, "ACC-EXAMPLE", "C-9", False)
    assert _row(server, "C-9")["donor"] is False


@pytest.mark.parametrize("acct,val", [("ACC-EXAMPLE", "Trust"), ("ACC-IND-VIVEK", "DAF")])
def test_rejects_bad_vehicle(crm_full, acct, val):
    with pytest.raises(ValueError):
        gv.setGivingVehicle(USER, acct, val)


def test_vehicle_rpcs_are_editor_only():
    import server
    for m in ("setGivingVehicle", "setVehiclePerson"):
        assert m in server.RPC and m not in server._READ_OK
    with pytest.raises(PermissionError):
        gv.setGivingVehicle("stranger@example.com", "ACC-EXAMPLE", "DAF")


def test_backfill_runs_once_and_only_fills_blanks(crm_full, monkeypatch):
    import webdb
    _contact(webdb, "C-9", "Asha Founder", account="Some Other Org")
    import org_config
    monkeypatch.setattr(org_config, "_overrides", {"giving_vehicle_backfill": {
        "ACC-EXAMPLE": ["Family foundation", ["C-9", "C-MISSING"]], "ACC-IND-VIVEK": ["DAF", []]}})
    webdb.update_fields("accounts", "account_id", "ACC-IND-VIVEK", {"giving_vehicle": "kept"})
    out = gv.migrate()
    assert out == {"vehicles": 1, "people": 1, "links": 1}
    a = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    assert (a["giving_vehicle"], a["vehicle_people"]) == ("Family foundation", "C-9")   # missing id dropped
    assert webdb.one("accounts", "account_id", "ACC-IND-VIVEK")["giving_vehicle"] == "kept"
    assert webdb.one("contacts", "contact_id", "C-9")["account"] == "Some Other Org, Example Foundation"
    # an edit made after the backfill survives the next (hourly) re-run
    gv.setGivingVehicle(USER, "ACC-EXAMPLE", "")
    assert gv.migrate() == {"skipped": True}
    assert webdb.one("accounts", "account_id", "ACC-EXAMPLE")["giving_vehicle"] == ""


def test_donor_whose_gift_carries_an_old_account_name(crm_full):
    """Benevity / Fidelity rows keep the donor name they arrived with; after the account is
    renamed or merged, donations.account_name no longer matches it. The donor flag matches on
    account_id, so the person still shows as a donor (25 live contacts had dropped out)."""
    import server
    import webdb
    _contact(webdb, "C-7", "Neha Example", account="Neha Example")
    webdb.insert("donations", {"donation_id": "DON-7", "platform": "Benevity-USA", "date": "2026-05-01",
                               "year": "2026", "currency": "USD", "amount": 100.0, "amount_usd": 100.0,
                               "donor_name": "N Example", "account_name": "N Example", "account_id": "ACC-IND-VIVEK",
                               "tag_type": "Individual", "entity": "AF USA", "ingested_at": webdb.now_iso()})
    assert _row(server, "C-7")["donor"] is True
