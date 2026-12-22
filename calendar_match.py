"""Match a Google Calendar event to a CRM grant — pure transform, no network/DB.

A meeting maps to a grant when its invitees include BOTH:
  - a **funder-domain** attendee (an email whose domain belongs to a donor account), and
  - a **team PoC** attendee (the grant's ops_poc / fr_poc, by email → initials).
Both signals are required so internal-only or unrelated meetings don't match. Among a
funder account's live grants, prefer the one whose PoC is actually on the invite.

Avanti's own domains never count as a funder domain. `ACC-AFUSA` (Avanti Fellows USA) is a donor
account with `domain = avantifellowsusa.org`, so every AF USA staff address passed the funder
test and the PoC test at once: every internal AF USA meeting (Town Hall, Scholarship Connect, HR
connect, a holiday) matched an AF USA grant and became a task. The account's domain stays — it
links contacts to the account — so the exclusion lives here, not in the data.
"""
from __future__ import annotations

OWN_DOMAINS = {"avantifellows.org", "avantifellowsusa.org", "avanti.in"}


def domain_of(email: str) -> str:
    email = (email or "").lower().strip()
    return email.split("@", 1)[1] if "@" in email else ""


def attendee_emails(event: dict) -> list:
    ems = [(a.get("email") or "").lower().strip() for a in (event.get("attendees") or [])]
    org = (event.get("organizer") or "").lower().strip()
    if org:
        ems.append(org)
    return [e for e in ems if e]


def match_event(event: dict, domain_to_account: dict,
                live_grants_by_account: dict, poc_emails: dict, people: dict | None = None) -> dict | None:
    """→ {account_id, grant_id} or None.
    domain_to_account: {domain → account_id}; live_grants_by_account: {account_id →
    [live grant dicts]}; poc_emails: {team email → initials}; people: {address → account_id}, for
    accounts whose domain is left out because it says too little (email_match.employers)."""
    ems = attendee_emails(event)
    funder_accts = []
    for e in ems:
        d = domain_of(e)
        aid = ((people or {}).get(e) or domain_to_account.get(d)) if d not in OWN_DOMAINS else None
        if aid and aid not in funder_accts:
            funder_accts.append(aid)
    if not funder_accts:
        return None
    team = {poc_emails[e] for e in ems if e in poc_emails}
    if not team:
        return None
    # prefer the live grant whose PoC is on the invite
    for aid in funder_accts:
        for g in live_grants_by_account.get(aid, []):
            if (g.get("ops_poc") in team) or (g.get("fr_poc") in team):
                return {"account_id": aid, "grant_id": g.get("grant_id")}
    # fallback: any live grant for a funder account on the invite
    for aid in funder_accts:
        gs = live_grants_by_account.get(aid, [])
        if gs:
            return {"account_id": aid, "grant_id": gs[0].get("grant_id")}
    return None
