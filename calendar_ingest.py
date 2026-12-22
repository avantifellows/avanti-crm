"""Calendar → CRM: turn the pulled Google Calendar events into meetings and contacts.

Two passes over the same events (data/calendar_*.json, written by calendar_pull.py):

  * `ingest_events` — match each event to a live grant and upsert `grant_meetings` (moved here
    from server._ingest_events unchanged; server keeps that name as an alias).
  * `contacts_from_events` — make a CONTACT for each outside attendee of a meeting the team was
    in. Before this, a calendar invite added nobody: contacts only ever came from email, so a
    meeting set up by invite alone (a corporate funder, Oct 2026) left the account
    with no people and therefore no emails either — emails attach through linked contacts.

Attendee → account: exactly one account's name appears in the meeting title ("Acme Research &
Technologies <> Avanti"), or the attendee's email domain is an account's AND a contact already on
that account was in the meeting or on an email with them. A domain alone links them to the
institution (email_match has the rule). Unmatched corporate attendees are still added, unlinked, so
the nightly orphan linker and the domain inference in account_domains can place them. A personal (free-mail) guest is added only
when they are the meeting's ONLY outsider — that is a meeting with an individual (a donor call,
Oct 2026), whereas a personal address among a company's people is usually
someone's plus-one or a stray forward.
Every new contact goes through the person gate and is written with saveRecord, the same path
as promoteDiscoveries — never a raw insert. Upsert-only: an existing email is never touched.
"""
from __future__ import annotations

import re

import calendar_match
import email_match
import webdb

# A meeting with more people than this is a webinar, town hall or event — not a relationship.
MAX_ATTENDEES = 15
_NOT_PEOPLE = ("resource.calendar.google.com", "group.calendar.google.com", "calendar.google.com")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _title_account(title: str, names: list[str]) -> str:
    """The one account whose name appears, as whole words, in the meeting title — else ''."""
    t = " " + _norm(title) + " "
    hits = [n for n in names if len(_norm(n)) >= 5 and (" " + _norm(n) + " ") in t]
    return hits[0] if len(hits) == 1 else ""


def contacts_from_events(user, events, limit: int = 200) -> dict:
    """Create contacts for outside attendees of the team's meetings. Returns counts + examples."""
    import contact_hygiene
    import link_profiles
    import person_gate
    import server
    generic = link_profiles.GENERIC_DOMAINS
    team = set()
    for t in server._rows("team"):
        for em in [t.get("email", "")] + str(t.get("other_emails") or "").replace(",", " ").split():
            if (em or "").strip():
                team.add(em.strip().lower())
    have = set()
    for c in server._rows("contacts"):
        for em in [c.get("primary_email", "")] + re.split(r"[,;\s]+", str(c.get("other_emails") or "")):
            if (em or "").strip():
                have.add(em.strip().lower())
    # Avanti's own accounts (ACC-AFUSA) never claim an attendee, by domain or by title.
    accts = [a for a in server._rows("accounts") if not str(a.get("archived") or "").strip()
             and (a.get("domain") or "").lower().strip() not in calendar_match.OWN_DOMAINS]
    dom2acc = {}
    for a in accts:
        d = (a.get("domain") or "").lower().strip().lstrip("@")
        if d and d not in generic and d not in calendar_match.OWN_DOMAINS:
            dom2acc.setdefault(d, a)
    by_name = {a.get("account_name") or "": a for a in accts}
    names = [a.get("account_name") or "" for a in accts]

    cand: dict = {}
    for ev in events:
        if (ev.get("status") or "") == "cancelled":
            continue
        ems = calendar_match.attendee_emails(ev)
        if len(ems) > MAX_ATTENDEES or not any(e in team for e in ems):
            continue
        by_email = {(a.get("email") or "").lower().strip(): a.get("name") or ""
                    for a in (ev.get("attendees") or [])}
        title = ev.get("summary") or ""
        outsiders = [e for e in ems if e not in team
                     and calendar_match.domain_of(e) not in calendar_match.OWN_DOMAINS
                     and not any(calendar_match.domain_of(e).endswith(x) for x in _NOT_PEOPLE)]
        for em in ems:
            d = calendar_match.domain_of(em)
            if (not d or em in team or em in have or em in cand or d in calendar_match.OWN_DOMAINS
                    or (d in generic and outsiders != [em]) or any(d.endswith(x) for x in _NOT_PEOPLE)):
                continue
            told, at = by_name.get(_title_account(title, names)), dom2acc.get(d)
            named = bool(told) and at in (None, told)      # a title naming ANOTHER company says nothing about them
            cand[em] = {"name": by_email.get(em, ""), "account": told if named else at, "named": named,
                        "beside": [e for e in ems if e != em], "title": title, "date": (ev.get("start") or "")[:10], "outsiders": len(outsiders)}

    out = {"contacts_added": 0, "linked": 0, "rejected_not_person": 0, "examples": []}
    if not cand:
        return out
    keep, rejected = person_gate.screen(
        # Being in a meeting with the team is the two-way signal, as an email we sent is; the
        # outsider count is the gate's participant count, so a lone guest is judged, not
        # waved through on a title word ("Round 4 | CSR Partnerships" is a job interview).
        {em: {"name": c["name"], "participants": c["outsiders"], "text": c["title"], "we_wrote": True}
         for em, c in cand.items()},
        webdb=webdb)
    out["rejected_not_person"] = len(rejected)
    placer = email_match.Placer(accts, server._rows("contacts"))
    for em, c in cand.items():
        if em not in keep:
            continue
        name = c["name"] or contact_hygiene.name_from_email(em) or em   # never invent a name
        values = {"full_name": name, "primary_email": em,
                  "notes": f"Added from a calendar meeting: {c['title']} ({c['date']})."}
        at = placer.place(em, c["account"], beside=c["beside"], named=c["named"])
        if at["account"]:
            values["account"] = at["account"]
            out["linked"] += 1
        cid = server.saveRecord(user, {"table": "Contacts", "values": values})["id"]
        if at["institution"]:
            placer.link(user, cid, em, c["account"])
        out["contacts_added"] += 1
        if len(out["examples"]) < 12:
            out["examples"].append(f"{name} <{em}> → {at['account'] or at['institution'] or '(unlinked)'}")
        if out["contacts_added"] >= limit:
            break
    return out


def ingest_events(user, events):
    """Match a list of (simplified) calendar events to grants + upsert grant_meetings.
    Split out of ingestCalendar so it's testable without touching the data/ dir."""
    import server
    from datetime import datetime, timezone
    _rows, _DEAD_GRANT_STATUS, _grant_owner = server._rows, server._DEAD_GRANT_STATUS, server._grant_owner
    accts = _rows("accounts")
    name2id = {a.get("account_name"): a["account_id"] for a in accts}
    shared, dom2acc = email_match.employers(accts), {}
    for a in accts:
        d = (a.get("domain") or "").lower().strip()
        if d and a["account_id"] not in shared:
            dom2acc.setdefault(d, a["account_id"])
    # An account whose company also employs our individual donors: its own contacts' addresses, not the domain.
    people = {e: name2id[n] for c in _rows("contacts") if not str(c.get("archived") or "").strip()
              for n in server._acct_names(c) if name2id.get(n) in shared
              for e in re.split(r"[,;\s]+", f"{c.get('primary_email') or ''} {c.get('other_emails') or ''}".lower()) if "@" in e}
    live_by_acc = {}
    for g in _rows("grants"):
        if str(g.get("archived") or "").strip() or str(g.get("status") or "").lower() in _DEAD_GRANT_STATUS:
            continue
        aid = g.get("account_id") or name2id.get(g.get("account") or "")
        if aid:
            live_by_acc.setdefault(aid, []).append(g)
    poc_emails = {}
    for t in _rows("team"):
        ini = t.get("initials") or ""
        for em in [t.get("email", "")] + str(t.get("other_emails") or "").replace(",", " ").split():
            em = (em or "").strip().lower()
            if em and ini:
                poc_emails[em] = ini
    now = datetime.now(timezone.utc)
    matched = upserted = 0
    for ev in events:
        m = calendar_match.match_event(ev, dom2acc, live_by_acc, poc_emails, people)
        if not m:
            continue
        matched += 1
        ends = ev.get("end") or ev.get("start") or ""
        try:
            ended = datetime.fromisoformat(ends.replace("Z", "+00:00")) < now
        except (ValueError, TypeError, AttributeError) as e:
            ended = False
            print(f"[calendar] unparseable end time {ends!r}: {type(e).__name__}: {e}")
        accepted = any(a.get("responseStatus") == "accepted"
                       for a in (ev.get("attendees") or [])
                       if (a.get("email") or "").lower().strip() in people
                       or calendar_match.domain_of(a.get("email")) in dom2acc.keys() - calendar_match.OWN_DOMAINS)
        status = "held" if (ended and accepted) else "scheduled"
        mid = "gcal:" + (ev.get("id") or "")
        sched = (ev.get("start") or "")[:10]
        fields = {"status": status, "held_on": (sched if status == "held" else ""),
                  "scheduled_on": sched, "title": ev.get("summary") or "Meeting",
                  "notes": (ev.get("description") or "")[:1000]}
        if webdb.one("grant_meetings", "meeting_id", mid):
            webdb.update_fields("grant_meetings", "meeting_id", mid, fields)
        else:
            webdb.insert("grant_meetings", {
                "meeting_id": mid, "grant_id": m["grant_id"], "account_id": m["account_id"],
                "owner": _grant_owner(m["grant_id"]), "source": "gcal",
                "created_by": user, "created_at": webdb.now_iso(), **fields})
        upserted += 1
    return {"matched": matched, "upserted": upserted}
