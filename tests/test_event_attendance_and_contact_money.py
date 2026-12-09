"""The event page's guest-status menu, and contacts no longer wearing their employer's money.

- setEventAttendance (event_attendance_rpc.py) is the only app write path into event_attendance.
- A person at a company (Example, a Foundation in the fixture) must not show the company's
  committed/received amounts, its grants, or a donor stage on their own contact row/page.
  A person whose account IS an Individual one keeps their money.
"""
import pytest

import event_attendance_rpc as ea

from tests.conftest import USER  # noqa: E402


def _status(webdb, eid, cid):
    with webdb._conn() as c:
        return [r[0] for r in c.execute(
            "SELECT status FROM event_attendance WHERE event_id=? AND contact_id=?", (eid, cid))]


@pytest.fixture
def event(crm_full):
    import webdb
    webdb.insert("events", {"event_id": "EV-T", "name": "Test Evening", "location": "NY", "year": "2026",
                            "entity": "AF USA", "created_by": "test", "created_at": webdb.now_iso()})
    return webdb


def test_set_update_and_remove_a_guest(event):
    webdb = event
    r = ea.setEventAttendance(USER, "EV-T", "C-1", "rsvped")
    assert r["status"] == "rsvped" and r["name"] == "Leela Nair"
    assert _status(webdb, "EV-T", "C-1") == ["rsvped"]
    ea.setEventAttendance(USER, "EV-T", "C-1", "attended")
    assert _status(webdb, "EV-T", "C-1") == ["attended"]
    ea.setEventAttendance(USER, "EV-T", "C-1", "")
    assert _status(webdb, "EV-T", "C-1") == []
    log = [r for r in webdb.rows("changelog") if r.get("table_name") == "event_attendance"]
    assert [(r["old"], r["new"]) for r in log] == [("", "rsvped"), ("rsvped", "attended"), ("attended", "")]


def test_duplicate_rows_collapse_to_one(event):
    webdb = event
    with webdb._conn() as c:
        for st in ("invited", "attended"):
            c.execute("INSERT INTO event_attendance (event_id, contact_id, status, name) VALUES ('EV-T','C-1',?,'x')", (st,))
    ea.setEventAttendance(USER, "EV-T", "C-1", "rsvped")
    assert _status(webdb, "EV-T", "C-1") == ["rsvped"]


@pytest.mark.parametrize("eid,cid,st", [("EV-T", "C-1", "maybe"), ("EV-NONE", "C-1", "rsvped"),
                                        ("EV-T", "C-NONE", "rsvped")])
def test_rejects_bad_input(event, eid, cid, st):
    with pytest.raises(ValueError):
        ea.setEventAttendance(USER, eid, cid, st)


def test_set_attendance_is_editor_only():
    import server
    assert "setEventAttendance" in server.RPC
    assert "setEventAttendance" not in server._READ_OK


def test_employee_does_not_carry_company_money(crm_full):
    import server
    row = next(r for r in server.listContacts(USER) if r["id"] == "C-1")
    assert row["committed_usd"] == 0 and row["received_usd"] == 0 and row["total_giving_usd"] == 0
    assert server.getContactDonations(USER, "C-1")["grants"] == []
    assert server.getContactFull(USER, "C-1").get("account_derived_stage", "") == ""


def test_individual_donor_keeps_their_money(crm_full):
    import server
    import webdb
    now = webdb.now_iso()
    webdb.insert("contacts", {"contact_id": "C-2", "account": "Neha Example", "full_name": "Neha Example",
                              "primary_email": "v@xcom.test", "created_by": "test", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-2", "account": "Neha Example", "grant_name": "Gift",
                            "status": "Approved", "fy26_amount": "5000", "currency": "USD",
                            "entity": "AF USA", "fr_poc": "AS", "created_by": "test", "created_at": now})
    row = next(r for r in server.listContacts(USER) if r["id"] == "C-2")
    assert row["committed_usd"] > 0
    assert [g["grant_id"] for g in server.getContactDonations(USER, "C-2")["grants"]] == ["GR-2"]
