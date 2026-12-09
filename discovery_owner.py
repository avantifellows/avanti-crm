"""Who should triage a contact that email discovery found.

promoteDiscoveries turns a new sender at an unknown organisation into a "Tag contact"
task, and somebody has to own it. Three sources, in order:

1. The discovery's own suggested_owner: the FR POC of an account with the same domain.
2. The teammate whose mailbox holds the most mail with that address. They wrote to the
   person or were written to, so they know who it is.
3. FALLBACK_OWNER, only when there is no clue at all.

webdata.detect_unmatched_emails uses the same mailbox clue for its "which donor is
this?" questions. Until 2 Nov 2026 neither used the mailbox and both fell back to
one fixed teammate, so discoveries went to one person (2,034 open tasks when he left).

Whether there is a task at all is decided here too (`resolve_account`, `needs_task`). On
10 Nov 2026 the 2,068 open "Tag contact" tasks were closed by hand: 70% were people at
organisations nobody wanted as an account, and replaying all of them showed that linking
by domain (`link_orphan_contacts.find_account`) or by colleague majority settles 346 of the
350 that ended up linked, with no wrong link. A task is now created only when one of us
wrote to the person, and never for a university, a government address or a mailbox.
"""
import os
import re
from collections import Counter

import bank_counterparties
import link_orphan_contacts
from email_common import EMAIL_RE, FREE_MAIL_DOMAINS, non_person_email
from link_profiles import AVANTI_DOMAINS, GENERIC_DOMAINS

# A named teammate (initials below) triages discoveries nobody has a clue about (a different
# teammate's role until 1 Nov 2026).
FALLBACK_OWNER = "MD"
_PRIMARY_DOMAIN = os.environ.get("AVANTI_ALLOWED_DOMAIN", "avantifellows.org").lower()


def mailbox_slug(email: str) -> str:
    """emails.viewing_user / token_<slug>.json key for an address. The primary domain
    keeps the bare local part ("asha"); other domains are namespaced
    ("asha_avantifellowsusa") so a shared local part cannot collide."""
    local, _, dom = (email or "").lower().partition("@")
    slug = local.replace(".", "_")
    if dom and dom != _PRIMARY_DOMAIN:
        slug += "_" + dom.split(".")[0]
    return slug


def mailbox_map(team_rows) -> dict:
    """Mailbox slug -> initials for every address (primary + other_emails) of every
    active member, so mail can be attributed to whoever's inbox it is in."""
    out = {}
    for m in team_rows:
        ini = (m.get("initials") or "").strip()
        if not ini or (m.get("active") is not None and str(m.get("active")) != "1"):
            continue
        for raw in (m.get("email", ""), m.get("other_emails", "")):
            for em in re.split(r"[,\s]+", str(raw or "")):
                if em.strip():
                    out[mailbox_slug(em.strip())] = ini
    return out


def mailbox_clues(addresses, emails, slugmap) -> dict:
    """address -> initials of the member whose mailbox exchanged the most mail with it.

    `emails` are rows of the emails table; `slugmap` is mailbox_map(team rows). Shared
    mailboxes (ceos@, info@) map to nobody and are ignored.
    """
    want = {a.strip().lower() for a in addresses if a}
    counts: dict = {}
    for m in emails:
        ini = slugmap.get(str(m.get("viewing_user") or "").strip().lower())
        if not ini:
            continue
        seen = {a.lower() for f in ("sender", "to_recipients", "cc_recipients")
                for a in EMAIL_RE.findall(str(m.get(f) or ""))}
        for a in seen & want:
            counts.setdefault(a, Counter())[ini] += 1
    return {a: c.most_common(1)[0][0] for a, c in counts.items()}


def owner_for(discovery: dict, email: str, clues: dict) -> str:
    """The handle (initials) to own this discovery's task."""
    return ((discovery.get("suggested_owner") or "").strip()
            or clues.get(email, "")
            or FALLBACK_OWNER)


def _domain(email: str) -> str:
    return (email or "").strip().lower().rpartition("@")[2]


def _archived(row) -> bool:
    return str(row.get("archived") or "").strip() == "1"   # TEXT flag: only "1" is true


def is_institution(email: str) -> bool:
    """A university or government address (.edu, .ac.*, .gov*, .nic.in, .mil). Plenty of
    our mail is with them and none of it was ever made an account from a task."""
    labels = _domain(email).split(".")
    if len(labels) < 2:
        return False
    inner = labels[1:-1]
    return (labels[-1] in {"edu", "gov", "mil"}
            or any(lbl in {"edu", "gov", "mil", "ac"} for lbl in inner)
            or _domain(email).endswith(".nic.in"))


def resolve_account(email: str, accounts, contacts) -> tuple[str, str]:
    """(account_name, reason) for a new contact, or ("", reason) when nothing is certain.

    1. `link_orphan_contacts.find_account` with exactly one candidate: the account's saved
       domain, or a domain stem that names one account (acmetrust.org -> Acme Trust). It
       already refuses our banks' domains.
    2. Colleague majority: the other live contacts at this domain that are linked all point
       at one account, AND they are at least half of those contacts. Any-one-colleague was
       tried in the replay and spread single mislinks (9 auditors at a firm onto its foundation).
    Our own domains, free mail and archived accounts never link.
    """
    dom = _domain(email)
    if not dom or dom in AVANTI_DOMAINS:
        return "", "own_domain"
    if dom in GENERIC_DOMAINS or dom in FREE_MAIL_DOMAINS:
        return "", "free_mail"
    live = [a for a in accounts if not _archived(a) and (a.get("account_name") or "").strip()]
    cands, why = link_orphan_contacts.find_account(email, live)
    if len(cands) == 1:
        return cands[0]["account_name"], why
    if bank_counterparties.on_our_bank_domain(email):
        return "", "our_bank_domain"
    me = email.strip().lower()
    peers = [c for c in contacts if not _archived(c)
             and _domain(c.get("primary_email") or "") == dom
             and (c.get("primary_email") or "").strip().lower() != me]
    linked = [(c.get("account") or "").strip() for c in peers if (c.get("account") or "").strip()]
    names = {a["account_name"] for a in live}
    if len(set(linked)) == 1 and 2 * len(linked) >= len(peers) and linked[0] in names:
        return linked[0], "colleagues"
    return "", why if cands else "no_match"


def addressed_by_us(emails) -> set:
    """Every address in To/Cc of a message one of us sent: someone we wrote to, the same
    two-way signal person_gate uses (`we_wrote`). Only as deep as the emails table."""
    out = set()
    for m in emails:
        sender = EMAIL_RE.findall(str(m.get("sender") or "").lower())
        sent = m.get("is_sent")              # bool from parquet, 0/1 from sqlite, NaN if absent
        ours = sent in (1, True, "1", "true", "True") or (
            bool(sender) and _domain(sender[0]) in AVANTI_DOMAINS)
        if not ours:
            continue
        for f in ("to_recipients", "cc_recipients"):
            out.update(a.lower() for a in EMAIL_RE.findall(str(m.get(f) or "")))
    return out


def needs_task(email: str, addressed: set) -> bool:
    """A 'Tag contact' task only for someone one of us wrote to — never for an institution,
    a mailbox, free mail or our own domain. Everyone else is still created as an unlinked
    contact, findable, just not put in anyone's task list."""
    e = (email or "").strip().lower()
    dom = _domain(e)
    if not dom or dom in AVANTI_DOMAINS or dom in GENERIC_DOMAINS or dom in FREE_MAIL_DOMAINS:
        return False
    if is_institution(e) or non_person_email(e):
        return False
    return e in addressed
