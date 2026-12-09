"""us_trip_events: the loader that creates the Oct-2026 trip events + invite lists.

Covers the three things that would be expensive to get wrong against prod: the
loader matches people on either email column, it upserts rather than duplicating
when it is run twice, and an email nobody in the CRM owns is reported instead of
quietly creating a contact.
"""
from __future__ import annotations

import csv
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

CONTACTS = [
    ("C-001", "Wasim Example", "wasim.example@example.com", ""),
    ("C-002", "Zoya Bose", "zoya_b@example.net", ""),
    ("C-003", "Usha Sample", "usha.sample@example.org", "partner2@example.com"),
    ("C-004", "Wasim Bose", "host.example@example.net", "host@example.org"),
]
ROWS = [
    {"event_key": "nyc", "name": "Wasim Example", "email": "wasim.example@example.com", "status": "rsvped"},
    {"event_key": "nyc", "name": "Usha Sample", "email": "PARTNER2@example.com", "status": "invited"},
    {"event_key": "bay_general", "name": "Zoya Bose", "email": "zoya_b@example.net", "status": "rsvped"},
    {"event_key": "bay_stem", "name": "Wasim Bose", "email": "host@example.org", "status": "invited"},
    {"event_key": "nyc", "name": "Nobody Here", "email": "nobody@example.com", "status": "invited"},
]


@pytest.fixture()
def loader(tmp_path, monkeypatch):
    db = tmp_path / "crm.sqlite"
    monkeypatch.setenv("AVANTI_SQLITE_PATH", str(db))
    import webdb
    monkeypatch.setattr(webdb, "DB_PATH", str(db), raising=False)
    webdb.ensure_schema()
    with sqlite3.connect(db) as c:
        for cid, name, primary, other in CONTACTS:
            c.execute("INSERT INTO contacts (contact_id, full_name, primary_email, other_emails) "
                      "VALUES (?,?,?,?)", (cid, name, primary, other))
    csv_path = tmp_path / "invitees.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["event_key", "name", "email", "status"])
        w.writeheader()
        w.writerows(ROWS)
    import us_trip_events
    return us_trip_events, str(csv_path), db


def test_every_event_key_is_wired(loader):
    """The CSV's event_key vocabulary and the EVENTS table must not drift apart."""
    mod, _, _ = loader
    assert set(mod.EVENTS) == {"nyc", "bay_stem", "bay_general", "bangalore"}
    assert len({e["event_id"] for e in mod.EVENTS.values()}) == len(mod.EVENTS)


def test_creates_events_and_attendance(loader):
    mod, csv_path, db = loader
    stats = mod.run(csv_path)
    assert stats["events"] == 3
    assert stats["attendance_new"] == 4
    with sqlite3.connect(db) as c:
        events = {r[0] for r in c.execute("SELECT event_id FROM events")}
        assert events == {"EV-NYCRECEPTION-2026", "EV-BAYAREASTEM-2026", "EV-BAYAREAGENERAL-2026"}
        rows = dict(c.execute("SELECT contact_id, status FROM event_attendance").fetchall())
    assert rows["C-001"] == "rsvped"
    assert rows["C-003"] == "invited"          # matched on other_emails, case-insensitively
    assert rows["C-004"] == "invited"          # ditto


def test_rerun_upserts_and_never_duplicates(loader):
    mod, csv_path, db = loader
    mod.run(csv_path)
    rows = list(csv.DictReader(open(csv_path)))
    for r in rows:
        if r["email"] == "wasim.example@example.com":
            r["status"] = "attended"
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["event_key", "name", "email", "status"])
        w.writeheader()
        w.writerows(rows)

    stats = mod.run(csv_path)
    assert stats["attendance_new"] == 0
    assert stats["attendance_updated"] == 4
    with sqlite3.connect(db) as c:
        n, = c.execute("SELECT COUNT(*) FROM event_attendance").fetchone()
        st, = c.execute("SELECT status FROM event_attendance WHERE contact_id='C-001'").fetchone()
        ev, = c.execute("SELECT COUNT(*) FROM events").fetchone()
    assert n == 4 and ev == 3
    assert st == "attended"


def test_unmatched_email_is_reported_not_invented(loader):
    mod, csv_path, db = loader
    stats = mod.run(csv_path)
    assert stats["unmatched"] == ["Nobody Here <nobody@example.com>"]
    with sqlite3.connect(db) as c:
        n, = c.execute("SELECT COUNT(*) FROM contacts").fetchone()
    assert n == len(CONTACTS)


def test_explicit_contact_id_wins_over_a_blank_email(loader, tmp_path):
    """Three NY invitees are in the CRM with no email at all; the CSV pins them by id."""
    mod, _, db = loader
    pinned = tmp_path / "pinned.csv"
    with open(pinned, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["event_key", "name", "email", "status", "contact_id"])
        w.writeheader()
        w.writerow({"event_key": "nyc", "name": "Dev Sample", "email": "",
                    "status": "invited", "contact_id": "C-002"})
    stats = mod.run(str(pinned))
    assert stats["attendance_new"] == 1 and stats["unmatched"] == []
    with sqlite3.connect(db) as c:
        cid, = c.execute("SELECT contact_id FROM event_attendance "
                         "WHERE event_id='EV-NYCRECEPTION-2026'").fetchone()
    assert cid == "C-002"


def test_unknown_contact_id_is_refused(loader, tmp_path):
    mod, _, _ = loader
    bad = tmp_path / "bad.csv"
    with open(bad, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["event_key", "name", "email", "status", "contact_id"])
        w.writeheader()
        w.writerow({"event_key": "nyc", "name": "Ghost", "email": "",
                    "status": "invited", "contact_id": "C-nope"})
    with pytest.raises(SystemExit):
        mod.run(str(bad))


def test_hosts_come_from_org_config_and_a_missing_one_is_not_blanked(loader):
    import org_config
    mod, csv_path, db = loader
    with org_config.override(us_trip_2026_event_hosts={"nyc": "Asha Example / Ravi Test"}):
        mod.run(csv_path)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE events SET host='Jane Doe' WHERE event_id='EV-BAYAREASTEM-2026'")
    with org_config.override(us_trip_2026_event_hosts={}):
        mod.run(csv_path)                       # nothing configured: stored hosts survive
    with sqlite3.connect(db) as c:
        hosts = dict(c.execute("SELECT event_id, IFNULL(host,'') FROM events").fetchall())
    assert hosts["EV-NYCRECEPTION-2026"] == "Asha Example / Ravi Test"
    assert hosts["EV-BAYAREASTEM-2026"] == "Jane Doe"


def test_dry_run_writes_nothing(loader):
    mod, csv_path, db = loader
    stats = mod.run(csv_path, dry_run=True)
    assert stats["attendance_new"] == 4
    with sqlite3.connect(db) as c:
        assert c.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert c.execute("SELECT COUNT(*) FROM event_attendance").fetchone()[0] == 0
