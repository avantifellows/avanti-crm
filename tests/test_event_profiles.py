"""event_profiles: an event's printable guest book, built from the contacts' stored profiles."""
import event_profiles as ep
import server
import webdb

from tests.conftest import USER  # noqa: E402


def _guest(cid, name, status, **cols):
    r = server.saveRecord(USER, {"table": "Contacts", "values": {"full_name": name}})
    with webdb._conn() as c:
        c.execute("UPDATE contacts SET contact_id=? WHERE contact_id=?", (cid, r["id"]))
        for k, v in cols.items():
            c.execute(f"UPDATE contacts SET {k}=? WHERE contact_id=?", (v, cid))
        c.execute("INSERT INTO event_attendance (event_id, contact_id, status) VALUES ('EV-T', ?, ?)", (cid, status))


def _event():
    with webdb._conn() as c:
        c.execute("INSERT INTO events (event_id, name, location, year) VALUES ('EV-T', 'Test evening', 'New York', '2026')")


def test_book_lists_confirmed_guests_and_flags_gaps(crm_full):
    _event()
    _guest("C-G1", "Asha Guest", "rsvped", profile_summary="Teaches maths.", talking_point="Ask about her school.",
           education="Indian Institute of Technology, Bombay (BTech, 2010)", linkedin="https://linkedin.com/in/asha")
    _guest("C-G2", "Bina Blank", "attended")
    _guest("C-G3", "Ravi Declined", "declined", profile_summary="Not coming.")
    book = ep.guests(USER, "EV-T")
    names = [c["name"] for c in book["donors"] + book["prospects"]]
    assert sorted(names) == ["Asha Guest", "Bina Blank"]          # declined guests are left out
    assert [c["name"] for c in book["thin"]] == ["Bina Blank"]
    asha = next(c for c in book["prospects"] if c["name"] == "Asha Guest")
    assert asha["college"] == "IIT Bombay"
    page = ep.render(book)
    assert "Test evening" in page and "Ask about her school." in page and "Nothing on file" in page


def test_college_chip():
    assert ep._college_chip("NIT Silchar; Rutgers") == "NIT Silchar"
    assert ep._college_chip("IIT Bombay (Dual degree)") == "IIT Bombay"
    assert ep._college_chip("Yale (BA)") == ""


def test_route_is_editors_only(crm_full, monkeypatch):
    from fastapi.testclient import TestClient
    _event()
    monkeypatch.setattr(server, "_user", lambda req: "")
    assert TestClient(server.app).get("/event-profiles/EV-T").status_code == 403
    monkeypatch.setattr(server, "_user", lambda req: USER)
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    r = TestClient(server.app).get("/event-profiles/EV-T")
    assert r.status_code == 200 and "Download" not in r.text and "Save as PDF" in r.text


def test_guest_profiles_cover_every_status_and_name_the_owner(crm_full):
    _event()
    with webdb._conn() as c:
        c.execute("INSERT INTO team (team_id, name) VALUES ('TM-T1', 'Asha Owner')")
    _guest("C-G1", "Asha Guest", "rsvped", profile_summary="Teaches maths.", owner="TM-T1")
    _guest("C-G3", "Ravi Declined", "declined", talking_point="Ask about the move.")
    x = ep.getEventGuestProfiles(USER, "EV-T")
    assert set(x) == {"C-G1", "C-G3"}                        # declined guests too: it is the whole list
    assert x["C-G1"]["summary"] == "Teaches maths." and x["C-G3"]["talk"] == "Ask about the move."
    assert x["C-G1"]["owner"] == "Asha Owner"           # the team member's name, not the id
    assert "Owner</span>Asha Owner" in ep.render(ep.guests(USER, "EV-T"))


def test_collaborators_leave_prospects_and_alum_partner_show(crm_full):
    _event()
    _guest("C-G1", "Noor Example", "attended", collaborator="1")
    _guest("C-G2", "Meera Sample", "rsvped", avanti_alum="1", partner="Rohan Example")
    book = ep.guests(USER, "EV-T")
    assert [c["name"] for c in book["collaborators"]] == ["Noor Example"]
    assert [c["name"] for c in book["prospects"]] == ["Meera Sample"]
    page = ep.render(book)
    assert "Collaborators" in page and "Avanti alum" in page and "Partner</span>Rohan Example" in page
    x = ep.getEventGuestProfiles(USER, "EV-T")
    assert x["C-G1"]["collaborator"] and not x["C-G1"]["alum"]
    assert x["C-G2"]["alum"] and x["C-G2"]["partner"] == "Rohan Example"


def test_print_flows_cards_in_columns_not_grid_rows():
    """A grid row cannot split across pages, so each row of two cards began a new page."""
    assert ".grid{display:block;columns:2" in ep._CSS
