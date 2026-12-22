"""Re-open the people the contact gate wrongly turned away — by hand, from a reviewed list.

Until Oct 2026 the person gate (person_gate.py) judged a donor writing 1:1 to our staff from a
personal Gmail as "not work", told the LLM nothing about two-way contact, and cached the
verdict for good. 369 people were rejected that way; not one personal mailbox had ever been
kept. A donor (a call with the CEO, bank details from a staff member, a Zelle gift to AF USA) is
the case that surfaced it.

The gate is fixed going forward. For the backlog, a person decides — not a rule: a dry run
over the 2026-10-09 backlog showed that "we wrote to them on a work-sounding thread" lets in
~30 payroll, legal and insurance vendors and ~11 students alongside ~56 donors. So:

  rescreenRejectedContacts(user)                         → the review list: every rejected
      person one of our staff wrote to, with a sample subject (nothing written);
  rescreenRejectedContacts(user, emails=[...], apply=True) → creates exactly those, through
      saveRecord, linked by email domain as every found contact is (email_match); records the verdict
      so the nightly gate keeps them.

Evidence is rebuilt from the pulled email with the same collect_candidates the nightly run
uses, over all of it rather than 90 days. Upsert-only: an existing contact is skipped. Admin
only.
"""
from __future__ import annotations

import re

import email_match
import webdb


def rescreenRejectedContacts(user, emails=None, apply=False):
    import pandas as pd

    import link_profiles
    import person_gate
    import server
    if not server._is_admin(user):
        raise PermissionError("Only an admin can re-screen rejected contacts")

    rejected = {e for e, v in person_gate.cached_verdicts(webdb).items() if person_gate._reopenable(v)}
    have = set()
    for c in server._rows("contacts"):
        for em in [c.get("primary_email", "")] + re.split(r"[,;\s]+", str(c.get("other_emails") or "")):
            if (em or "").strip():
                have.add(em.strip().lower())
    mail = pd.DataFrame(server._rows("emails"))
    cands = link_profiles.collect_candidates(mail, have, since_days=3650) if not mail.empty else {}

    generic = link_profiles.GENERIC_DOMAINS
    dom2acct = {}
    for a in server._rows("accounts"):
        d = (a.get("domain") or "").lower().strip()
        if d and d not in generic and not str(a.get("archived") or "").strip():
            dom2acct.setdefault(d, a)

    # The review list: rejected people we wrote to, minus what the free rule still rejects
    # outright (a role mailbox, a blast, a receipt).
    review = {}
    for em in sorted(rejected - have):
        c = cands.get(em)
        if c and c.get("we_wrote") and person_gate.rule_verdict(
                em, int(c.get("participants") or 0), c.get("text") or "", True)[0] is not False:
            review[em] = c

    chosen = {e.strip().lower() for e in (emails or []) if (e or "").strip()}
    unknown = sorted(chosen - set(review))
    created = []
    if apply:
        if not chosen:
            raise ValueError("apply needs the reviewed `emails` list — nothing is created wholesale")
        placer = email_match.Placer(server._rows("accounts"), server._rows("contacts"), server._rows("emails"))
        for em in sorted(chosen & set(review)):
            c = review[em]
            person_gate.remember(webdb, em, True, "manual: reviewed in the Oct 2026 rescreen", "rescreen")
            values = {"full_name": c.get("full_name") or em, "primary_email": em,
                      "notes": f"Added by the contact-gate rescreen ({webdb.now_iso()[:10]}): the gate had "
                               f"rejected this person as not work. First seen {c.get('first_seen_ts', '')[:10]}."}
            acct = dom2acct.get(c.get("domain") or "")
            at = placer.place(em, acct)
            values["account"] = at["account"]
            cid = server.saveRecord(user, {"table": "Contacts", "values": values})["id"]
            if at["institution"]:
                placer.link(user, cid, em, acct)
            created.append(em)
    return {"apply": bool(apply), "rejected_people": len(rejected), "already_contacts": len(rejected & have),
            "review": len(review), "created": len(created), "not_in_review": unknown,
            "rows": [f"{em} · {c.get('full_name') or ''} · {c.get('text', '')[:80]}"
                     + (f" → {dom2acct[c['domain']]['account_name']}" if c.get("domain") in dom2acct else "")
                     for em, c in review.items()]}
