"""Load an event attendee CSV → the Avanti Annual Event 2026 + its invite list,
backfill missing emails (contact DB, then the CEOs' Gmail by name), add the
external (outside the avantifellows.org domain) attendees as contacts, and write the CSV back
out with the Email column filled.

  python event_attendees.py <csv_in> [<csv_out>] [--dry-run]
Run on the VM (contact DB + Gmail tokens via GCS). Staff = @avantifellows.org.
"""
from __future__ import annotations

import csv
import os
import re
import sys

import gcs_sync
import gmail_pull
import webdb

EVENT_ID = "EV-AVANTIANNUAL-2026"
EVENT = {"event_id": EVENT_ID, "name": "Avanti Annual Event 2026", "location": "Mumbai (IFBE)",
         "year": "2026", "entity": "AF India", "raw": "Annual Event 26 May 2026",
         "created_by": "event-import", "created_at": ""}
def _sweep_mailboxes() -> list:
    """Whose Gmail tokens this reads (token slugs). They name staff, so the list is private org
    config (`sweep_mailboxes`, org_config.py); empty → nothing is read."""
    import org_config
    return list(org_config.get("sweep_mailboxes", []) or [])

MAILBOXES = _sweep_mailboxes()
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
# generic event-logistics / RSVP / thank-you next-steps to ignore (no real followup)
BOILERPLATE = {
    "", "logged regret - re-engage for future", "post-event: thank-you + next conversation",
    "confirm attendance & share event logistics", "follow up to firm up rsvp",
    "awaiting rsvp - send nudge", "send nudge",
}


def _owner_map() -> dict:
    """name (and first name) → the OWNERSHIP TOKEN to stamp on a task.

    Yields team_id, not initials: `tasks.assignee` carries a stable id since Aug 2026, so a
    row stamped with initials would match nobody. Initials are also mapped, so free text
    naming someone by their handle still resolves."""
    out = {}
    for t in webdb.rows("team"):
        ini, nm = _s(t.get("initials")), _s(t.get("name"))
        tok = _s(t.get("team_id")) or ini
        if not tok:
            continue
        if nm:
            out[nm.lower()] = tok
            out[nm.split()[0].lower()] = tok
        if ini:
            out[ini.lower()] = tok
    return out


def _owner_for(owner_col: str, text: str, omap: dict) -> str:
    o = omap.get(_s(owner_col).lower())
    if o:
        return o
    t = text.lower()
    for nm, ini in omap.items():
        if nm in t:
            return ini
    # Initials scanned out of free text, resolved through omap to a stable token — the
    # column stores team_id, so returning a bare handle here would stamp a dead value.
    for ini in ("VG", "AS", "SP", "SA", "RK", "PC", "DS"):
        if re.search(r"\b" + ini + r"\b", text):
            return omap.get(ini.lower(), ini)          # → token, never a bare handle
    return omap.get("as", "AS")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", s)[:18].upper()


def _gmail_services():
    out = []
    for slug in MAILBOXES:
        p = f"tokens/token_{slug}.json"
        try:
            gcs_sync.pull_file(p)
            if os.path.exists(p):
                out.append(gmail_pull.service_from_user_token(p))
        except Exception as e:  # noqa: BLE001
            print(f"[gmail] {slug}: {e}")
    return out


def _gmail_email_for(name: str, last: str, svcs) -> str:
    """Conservative: find an email in messages matching the name whose display
    name or local-part contains the last name."""
    last = last.lower()
    for svc in svcs:
        try:
            r = svc.users().messages().list(userId="me", q=f'"{name}"', maxResults=4).execute()
            for stub in r.get("messages", []):
                m = svc.users().messages().get(userId="me", id=stub["id"], format="metadata",
                                               metadataHeaders=["From", "To", "Cc"]).execute()
                hdrs = " ".join(h["value"] for h in m.get("payload", {}).get("headers", []))
                for em in EMAIL_RE.findall(hdrs):
                    el = em.lower()
                    if el.endswith("@avantifellows.org"):
                        continue
                    if last and (last in el or last in hdrs.lower().split(em.lower())[0][-40:]):
                        return em
        except Exception as e:  # noqa: BLE001
            print(f"[gmail] search {name}: {e}")
    return ""


def run(csv_in: str, csv_out: str, dry_run: bool = False, no_gmail: bool = False) -> dict:
    webdb.ensure_schema()
    omap = _owner_map()
    EVENT["created_at"] = webdb.now_iso()
    with open(csv_in, encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    # normalise BOM-prefixed header keys
    rows = [{re.sub(r"^﻿+", "", k).strip(): v for k, v in r.items()} for r in rows]
    fieldnames = [re.sub(r"^﻿+", "", k).strip() for k in csv.DictReader(open(csv_in, encoding="utf-8-sig")).fieldnames]

    db_contacts = webdb.rows("contacts")
    by_name = {_s(c.get("full_name")).lower(): c for c in db_contacts if _s(c.get("full_name"))}
    by_email = {_s(c.get("primary_email")).lower(): c for c in db_contacts if _s(c.get("primary_email"))}
    have_cid = {_s(c.get("contact_id")) for c in db_contacts}
    svcs = [] if (dry_run or no_gmail) else _gmail_services()

    stats = {"rows": len(rows), "email_csv": 0, "email_db": 0, "email_gmail": 0, "still_missing": 0,
             "contacts_new": 0, "contacts_updated": 0, "staff_skipped": 0, "attendance": 0, "tasks": 0}
    attendance = []
    for r in rows:
        name = _s(r.get("Name")) or (_s(r.get("First name")) + " " + _s(r.get("Last name"))).strip()
        if not name:
            continue
        last = _s(r.get("Last name"))
        email = _s(r.get("Email"))
        if email:
            stats["email_csv"] += 1
        else:
            hit = by_name.get(name.lower())
            if hit and _s(hit.get("primary_email")):
                email = _s(hit["primary_email"]); stats["email_db"] += 1
            elif svcs:
                email = _gmail_email_for(name, last, svcs)
                if email:
                    stats["email_gmail"] += 1
            if email:
                r["Email"] = email
            else:
                stats["still_missing"] += 1

    is_staff = lambda e: e.lower().endswith("@avantifellows.org")
    # second pass: contacts + attendance (emails now resolved on rows)
    for r in rows:
        name = _s(r.get("Name")) or (_s(r.get("First name")) + " " + _s(r.get("Last name"))).strip()
        if not name:
            continue
        email = _s(r.get("Email"))
        cid = ""
        existing = by_email.get(email.lower()) if email else by_name.get(name.lower())
        if existing:
            cid = existing["contact_id"]
        if email and is_staff(email):
            stats["staff_skipped"] += 1
        else:
            cfields = {"full_name": name, "primary_email": email,
                       "organisation": _s(r.get("Org / Individual")), "job_title": _s(r.get("Designation")),
                       "location": _s(r.get("Location")), "linkedin": _s(r.get("LinkedIn")),
                       "partner": _s(r.get("Partner")), "notes": "Avanti Annual Event 2026 attendee"}
            if existing:
                if not dry_run:
                    webdb.update_fields("contacts", "contact_id", cid, cfields)
                stats["contacts_updated"] += 1
            else:
                cid = (f"C-EVT-{_slug(email)}" if email else f"C-EVT-{_slug(name)}")
                if cid in have_cid:
                    cid = f"C-EVT-{_slug(name)}-{_slug(email)[:6]}"
                if not dry_run:
                    webdb.insert("contacts", {"contact_id": cid, "account": "", **cfields,
                                              "created_by": "event-import", "created_at": webdb.now_iso()})
                have_cid.add(cid)
                if email:
                    by_email[email.lower()] = {"contact_id": cid}
                stats["contacts_new"] += 1
        es = _s(r.get("Event status")).lower()
        status = "attended" if (es == "attended" or _s(r.get("Attended")).lower() == "yes") else "invited"
        attendance.append((cid, status, name))

        # real (non-boilerplate) next step → a task, assigned to the owner
        ns = _s(r.get("Next step"))
        if ns and ns.lower() not in BOILERPLATE:
            tid = "TASK-EVT-" + _slug(name)
            assignee = _owner_for(r.get("Owner"), ns + " " + _s(r.get("Response / context")), omap)
            tf = {"title": ns, "account": name, "grant": "", "contact": name, "assignee": assignee,
                  "deadline": "", "status": "Open", "notes": _s(r.get("Response / context"))}
            if not dry_run:
                if webdb.one("tasks", "task_id", tid):
                    webdb.update_fields("tasks", "task_id", tid, tf)
                else:
                    webdb.insert("tasks", {"task_id": tid, **tf, "created_by": "event-import",
                                           "created_at": webdb.now_iso()})
            stats["tasks"] += 1

    if not dry_run:
        with webdb._conn() as c:
            c.execute("DELETE FROM event_attendance WHERE event_id=?", (EVENT_ID,))
            c.execute("DELETE FROM events WHERE event_id=?", (EVENT_ID,))
            c.execute("INSERT INTO events (event_id,name,location,year,entity,raw,created_by,created_at) VALUES (?,?,?,?,?,?,?,?)",
                      (EVENT["event_id"], EVENT["name"], EVENT["location"], EVENT["year"], EVENT["entity"],
                       EVENT["raw"], EVENT["created_by"], EVENT["created_at"]))
            for cid, status, nm in attendance:
                c.execute("INSERT INTO event_attendance (event_id,contact_id,status,name) VALUES (?,?,?,?)",
                          (EVENT_ID, cid, status, nm))
    stats["attendance"] = len(attendance)

    with open(csv_out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    return stats


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = args[1] if len(args) > 1 else args[0].rsplit(".", 1)[0] + " - emails populated.csv"
    print("result:", run(args[0], out, dry_run="--dry-run" in sys.argv, no_gmail="--no-gmail" in sys.argv))
    print("output:", out)
