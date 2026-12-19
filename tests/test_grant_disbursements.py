"""A grant's disbursement schedule (grant_disbursements.py): the rows, their status against the
gifts linked to the grant, the changelog, and the money confirmation through the connector."""
import pytest

import grant_disbursements as gd

from tests.conftest import USER  # noqa: E402


def _seed(webdb):
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation",
                              "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-EXF", "grant_code": "EXF-ORG", "account": "Acme Trust",
                            "grant_name": "Example Labs", "status": "Signed", "entity": "AF India",
                            "currency": "INR", "fy27_amount": "1000000", "created_by": "t", "created_at": now})


def _gift(webdb, did, amount, date, currency="INR"):
    webdb.insert("donations", {"donation_id": did, "account_id": "ACC-ACME", "entity": "AF India",
                               "currency": currency, "amount": amount, "date": date,
                               "tag_type": "Institution", "grant_id": "GR-EXF"})


def test_add_edit_remove_and_log(crm_full):
    import webdb
    _seed(webdb)
    r = gd.addGrantDisbursement(USER, "GR-EXF", "2026-05-01", "₹5,00,000", "on signing", source="MoU cl. 4.1")
    did = r["disb_id"]
    row = webdb.one("grant_disbursements", "disb_id", did)
    assert row["amount"] == "500000" and row["currency"] == "INR" and row["archived"] == ""
    assert webdb.rows("changelog", "row_id=? AND action='create'", (did,))
    gd.editGrantDisbursement(USER, did, {"due_date": "2026-06-01"})
    row = webdb.one("grant_disbursements", "disb_id", did)
    assert row["due_date"] == "2026-06-01" and row["note"] == "on signing", "only the field sent changes"
    log = webdb.rows("changelog", "row_id=? AND field='due_date'", (did,))
    assert log[-1]["old"] == "2026-05-01" and log[-1]["new"] == "2026-06-01"
    gd.removeGrantDisbursement(USER, did)
    assert webdb.one("grant_disbursements", "disb_id", did)["archived"] == "1"
    assert gd.getGrantDisbursements(USER, "GR-EXF")["rows"] == []


def test_bad_input_is_refused(crm_full):
    import webdb
    _seed(webdb)
    with pytest.raises(ValueError, match="number"):
        gd.addGrantDisbursement(USER, "GR-EXF", "2026-05-01", "half")
    with pytest.raises(ValueError, match="more than 0"):
        gd.addGrantDisbursement(USER, "GR-EXF", "2026-05-01", "0")
    with pytest.raises(ValueError, match="date"):
        gd.addGrantDisbursement(USER, "GR-EXF", "01/05/2026", "100")
    with pytest.raises(ValueError, match="not found"):
        gd.addGrantDisbursement(USER, "GR-NOPE", "2026-05-01", "100")
    with pytest.raises(ValueError, match="unknown field"):
        did = gd.addGrantDisbursement(USER, "GR-EXF", "", "100")["disb_id"]
        gd.editGrantDisbursement(USER, did, {"grant_id": "GR-OTHER"})


def test_viewer_cannot_write(crm_full, monkeypatch):
    import server
    import webdb
    _seed(webdb)
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(PermissionError):
        gd.addGrantDisbursement("viewer@example.org", "GR-EXF", "2026-05-01", "100")


def test_status_from_linked_gifts_in_date_order(crm_full):
    import webdb
    _seed(webdb)
    for d, a in (("2026-04-15", "400000"), ("2026-10-15", "400000"), ("2027-04-15", "200000")):
        gd.addGrantDisbursement(USER, "GR-EXF", d, a)
    s = gd.schedule("GR-EXF", today="2026-12-18")
    assert [r["status"] for r in s["rows"]] == ["due", "due", "upcoming"]
    assert s["scheduled_total"] == 1000000
    _gift(webdb, "DON-EXF-1", 400000, "2026-04-20")
    _gift(webdb, "DON-EXF-2", 100000, "2026-11-01")
    s = gd.schedule("GR-EXF", today="2026-12-18")
    assert [r["status"] for r in s["rows"]] == ["received", "part", "upcoming"]
    assert s["received_linked"] == 500000 and s["linked_gifts"] == 2


def test_a_gift_pays_the_payout_of_its_own_amount(crm_full):
    """An undated "on signing" payout sorts last; its gift must not be laid against the dated
    tranche before it. And of two equal tranches, the gift pays the one due nearest its date."""
    import webdb
    _seed(webdb)
    gd.addGrantDisbursement(USER, "GR-EXF", "", "800000", "80% on signing")
    gd.addGrantDisbursement(USER, "GR-EXF", "2026-12-15", "200000", "20%")
    _gift(webdb, "DON-EXF-80", 800000, "2026-08-21")
    s = gd.schedule("GR-EXF", today="2026-12-18")
    by_note = {r["note"]: r["status"] for r in s["rows"]}
    assert by_note == {"20%": "due", "80% on signing": "received"}

    webdb.insert("grants", {"grant_id": "GR-EXF2", "grant_code": "EXF-TWO", "account": "Acme Trust",
                            "grant_name": "Example Two", "status": "Signed", "entity": "AF India",
                            "currency": "INR", "created_by": "t", "created_at": webdb.now_iso()})
    for d in ("2025-10-01", "2026-04-01", "2026-07-01"):
        gd.addGrantDisbursement(USER, "GR-EXF2", d, "500000")
    webdb.insert("donations", {"donation_id": "DON-EXF-JUN", "account_id": "ACC-ACME", "entity": "AF India",
                               "currency": "INR", "amount": 500000, "date": "2026-06-15",
                               "tag_type": "Institution", "grant_id": "GR-EXF2"})
    s = gd.schedule("GR-EXF2", today="2026-12-18")
    assert [r["status"] for r in s["rows"]] == ["", "due", "received"], "2025 is before tracking"


def test_payouts_before_fy27_carry_no_flag_and_take_no_gift(crm_full):
    """Akshay, 19 Dec 2026: no backwards reconciliation. A payout due before FY27 has no status
    and no linked gift is laid on it; one marked received by hand still reads received."""
    import webdb
    _seed(webdb)
    old = gd.addGrantDisbursement(USER, "GR-EXF", "2025-07-01", "300000", "FY26")["disb_id"]
    gd.addGrantDisbursement(USER, "GR-EXF", "2026-06-01", "300000", "FY27")
    _gift(webdb, "DON-EXF-P", 200000, "2026-06-10")
    rows = {r["note"]: r for r in gd.schedule("GR-EXF", today="2026-12-19")["rows"]}
    assert rows["FY26"]["status"] == "" and rows["FY26"]["covered"] == 0
    assert rows["FY27"]["status"] == "part" and rows["FY27"]["covered"] == 200000
    gd.editGrantDisbursement(USER, old, {"received_on": "2025-07-10"})
    rows = {r["note"]: r for r in gd.schedule("GR-EXF", today="2026-12-19")["rows"]}
    assert rows["FY26"]["status"] == "received" and rows["FY27"]["covered"] == 200000


def test_received_on_marks_a_row_by_hand(crm_full):
    import webdb
    _seed(webdb)
    did = gd.addGrantDisbursement(USER, "GR-EXF", "2026-04-15", "400000")["disb_id"]
    gd.editGrantDisbursement(USER, did, {"received_on": "2026-04-30"})
    assert gd.schedule("GR-EXF", today="2026-12-18")["rows"][0]["status"] == "received"


def test_gift_in_another_currency_is_converted(crm_full):
    import webdb
    _seed(webdb)
    gd.addGrantDisbursement(USER, "GR-EXF", "2026-04-15", "83000")
    _gift(webdb, "DON-EXF-USD", 1000, "2026-04-20", currency="USD")
    s = gd.schedule("GR-EXF", today="2026-12-18")
    assert s["rows"][0]["status"] == "received" and s["approx"] is True


def test_connector_write_needs_the_money_phrase(crm_full):
    import webdb
    _seed(webdb)
    tok = webdb.CHANGE_SOURCE.set("agent")
    try:
        p = gd.addGrantDisbursement(USER, "GR-EXF", "2026-05-01", "500000", "on signing")
        assert p["preview"] and p["money"] and "500000 INR" in p["money_confirmation"]
        assert not gd.getGrantDisbursements(USER, "GR-EXF")["rows"], "a preview writes nothing"
        did = gd.addGrantDisbursement(USER, "GR-EXF", "2026-05-01", "500000", "on signing",
                                      money_confirmation=p["money_confirmation"])["disb_id"]
        e = gd.editGrantDisbursement(USER, did, {"amount": "600000"})
        assert e["preview"] and "amount 500000 -> 600000" in e["money_confirmation"]
        gd.editGrantDisbursement(USER, did, {"amount": "600000"}, money_confirmation=e["money_confirmation"])
        assert webdb.one("grant_disbursements", "disb_id", did)["amount"] == "600000"
        assert webdb.rows("changelog", "row_id=? AND source='agent'", (did,))
        rm = gd.removeGrantDisbursement(USER, did)
        assert rm["preview"]
        gd.removeGrantDisbursement(USER, did, money_confirmation=rm["money_confirmation"])
        assert webdb.one("grant_disbursements", "disb_id", did)["archived"] == "1"
    finally:
        webdb.CHANGE_SOURCE.reset(tok)


def test_bulk_fill_one_phrase_and_never_twice(crm_full):
    import webdb
    _seed(webdb)
    rows = [{"due_date": "2026-04-15", "amount": "500000", "note": "on signing", "source": "MoU cl. 5"},
            {"due_date": "", "amount": "500000", "note": "after the half-yearly report", "source": "MoU cl. 5"}]
    tok = webdb.CHANGE_SOURCE.set("agent")
    try:
        p = gd.addGrantDisbursements(USER, "GR-EXF", rows)
        assert p["preview"] and "2026-04-15 500000 INR; no date 500000 INR" in p["money_confirmation"]
        out = gd.addGrantDisbursements(USER, "GR-EXF", rows, money_confirmation=p["money_confirmation"])
        assert len(out["disb_ids"]) == 2
    finally:
        webdb.CHANGE_SOURCE.reset(tok)
    s = gd.schedule("GR-EXF", today="2026-12-18")
    assert [r["due_date"] for r in s["rows"]] == ["2026-04-15", ""], "undated rows sort last"
    assert s["rows"][1]["status"] == "upcoming"
    with pytest.raises(ValueError, match="already has"):
        gd.addGrantDisbursements(USER, "GR-EXF", rows)


def test_rpcs_are_registered_and_gated():
    import agent_permissions
    import server
    for m in ("getGrantDisbursements", "addGrantDisbursement", "addGrantDisbursements",
              "editGrantDisbursement", "removeGrantDisbursement"):
        assert m in server.RPC
    assert "getGrantDisbursements" in server._READ_OK
    assert "addGrantDisbursement" not in server._READ_OK
    assert agent_permissions.GROUP_OF["addGrantDisbursements"] == "grant_money"
