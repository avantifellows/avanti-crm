"""Load the autumn 2026 donor events + their invite lists into the CRM.

Four events - the Bangalore evening on 25 Sep, the NYC reception on 15 Oct and the
two Bay Area dinners on 26/27 Oct - and one attendance row per invitee, matched to
existing contacts by email. Invitee data comes from a CSV passed on the command
line so that no names or addresses land in git.

    python us_trip_events.py invitees.csv [--dry-run]

CSV columns: event_key, name, email, status, [contact_id]
  event_key  : nyc | bay_stem | bay_general | bangalore
  status     : invited | rsvped | declined | attended
  contact_id : optional. Pins the person when the CRM holds no email for them -
               three of the NY invitees have a name and a blank email column.

Upsert-only: an event or attendance row that already exists is updated in place,
never deleted, so a re-run after the RSVPs move is safe. Contacts are matched on
primary_email and other_emails; an unmatched email is reported, not invented -
adding a person is a `saveRecord` job through the app, not this loader's.
"""
from __future__ import annotations

import csv
import sys

import org_config
import webdb

EVENTS = {
    "nyc": {
        "event_id": "EV-NYCRECEPTION-2026",
        "name": "NYC Cocktail Reception",
        "location": "New York (Raines Law Room at The William)",
        "month": "Oct", "year": "2026", "entity": "AF USA",
        "raw": "An Evening with Avanti Fellows, 15 Oct 2026, 5.30-7.30pm ET",
    },
    "bay_stem": {
        "event_id": "EV-BAYAREASTEM-2026",
        "name": "Bay Area Dinner - Opening Doors for Girls in STEM",
        "location": "Los Altos, CA (Aurum)",
        "month": "Oct", "year": "2026", "entity": "AF USA",
        "raw": "An Evening with Avanti Fellows - Girls in STEM, 26 Oct 2026, 6-9pm PT",
    },
    "bay_general": {
        "event_id": "EV-BAYAREAGENERAL-2026",
        "name": "Bay Area Dinner - Class of 2026",
        "location": "Palo Alto, CA (iTalico)",
        "month": "Oct", "year": "2026", "entity": "AF USA",
        "raw": "An Evening with Avanti Fellows, 27 Oct 2026, 6-9.30pm PT",
    },
    "bangalore": {
        "event_id": "EV-BANGALORE-2026",
        "name": "Bangalore Event",
        "location": "Bengaluru",
        "month": "Sep", "year": "2026", "entity": "AF India",
        "raw": "Bangalore event, 25 Sep 2026",
    },
}
# Who hosted each evening names real staff, so it is Avanti's private config (org_config.py,
# key `us_trip_2026_event_hosts`, {event_key: "Host One / Host Two"}). A key with no host
# configured leaves the event's stored host untouched rather than blanking it.
HOSTS_KEY = "us_trip_2026_event_hosts"
STATUSES = {"invited", "rsvped", "declined", "attended"}
CREATED_BY = "us-trip-2026"


def _s(v) -> str:
    return (v or "").strip()


def _email_index() -> dict:
    """email (lowercased) -> contact_id, from both email columns (contacts gotcha 4)."""
    idx = {}
    for c in webdb.rows("contacts"):
        cid = c.get("contact_id")
        if not cid:
            continue
        for em in [c.get("primary_email", "")] + _s(c.get("other_emails")).replace(";", ",").split(","):
            em = _s(em).lower()
            if em and em not in idx:
                idx[em] = cid
    return idx


def run(csv_path: str, dry_run: bool = False) -> dict:
    by_email = _email_index()
    stats = {"events": 0, "attendance_new": 0, "attendance_updated": 0, "unmatched": []}

    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))

    wanted = sorted({_s(r.get("event_key")) for r in rows})
    for key in wanted:
        if key not in EVENTS:
            raise SystemExit(f"unknown event_key {key!r}; expected one of {sorted(EVENTS)}")

    # 1. the events themselves
    hosts = org_config.get(HOSTS_KEY, {}) or {}
    for key in wanted:
        ev = dict(EVENTS[key])
        if _s(hosts.get(key)):
            ev["host"] = _s(hosts.get(key))
        eid = ev["event_id"]
        if not dry_run:
            if webdb.one("events", "event_id", eid):
                webdb.update_fields("events", "event_id", eid,
                                    {k: v for k, v in ev.items() if k != "event_id"})
            else:
                webdb.insert("events", {**ev, "created_by": CREATED_BY,
                                        "created_at": webdb.now_iso()})
        stats["events"] += 1

    # 2. attendance, one row per person per event
    existing = {(a.get("event_id"), a.get("contact_id")) for a in webdb.rows("event_attendance")}
    for r in rows:
        key, name = _s(r.get("event_key")), _s(r.get("name"))
        email = _s(r.get("email")).lower()
        status = _s(r.get("status")).lower() or "invited"
        if status not in STATUSES:
            raise SystemExit(f"bad status {status!r} for {name!r}")
        cid = _s(r.get("contact_id")) or by_email.get(email)
        if cid and not webdb.one("contacts", "contact_id", cid):
            raise SystemExit(f"contact_id {cid!r} for {name!r} is not in the CRM")
        if not cid:
            stats["unmatched"].append(f"{name} <{email}>")
            continue
        eid = EVENTS[key]["event_id"]
        if (eid, cid) in existing:
            if not dry_run:
                with webdb._conn() as c:
                    c.execute("UPDATE event_attendance SET status=?, name=? "
                              "WHERE event_id=? AND contact_id=?", (status, name, eid, cid))
            stats["attendance_updated"] += 1
        else:
            if not dry_run:
                webdb.insert("event_attendance",
                             {"event_id": eid, "contact_id": cid, "status": status, "name": name})
            existing.add((eid, cid))
            stats["attendance_new"] += 1
    return stats


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        raise SystemExit(__doc__)
    out = run(args[0], dry_run="--dry-run" in sys.argv)
    print("events:", out["events"],
          "| attendance new:", out["attendance_new"],
          "updated:", out["attendance_updated"],
          "| unmatched:", len(out["unmatched"]))
    for u in out["unmatched"]:
        print("  unmatched:", u)
