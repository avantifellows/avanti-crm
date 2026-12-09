"""Who a donor thank-you is addressed to: the name to greet them by, and the partner to copy.

The rules for any thank-you or acknowledgement, set while thanking AF USA donors for
Diwali 2026 (the connector carries the full set as get_guide("thank_yous")):

  - Greet by `contacts.goes_by` when it is set ("Sam" for Samantha), else the first name.
  - When the donor has a partner in the CRM (`contacts.partner_id`), thank both. On email the
    partner goes in cc.

The CRM sends one kind of thank-you itself, the AF USA receipt / acknowledgement email
(server.sendReceipt), and it uses both helpers here. The greeting applies only when the
email's addressee IS the contact — an organisation, a family fund or a joint account keeps
its full name, since "Dear Example" or "Dear Ramesh" (to a joint account) would be wrong.
"""
from __future__ import annotations

import webdb
from receipt_recipient import contact_email


def is_the_contact(addressee: str, contact: dict | None) -> bool:
    """Is the name being addressed the contact's own name (same words, any order)?
    False for a joint record ("Asha Example & Ravi Test"), which stays as written."""
    full = ((contact or {}).get("full_name") or "").strip()
    words = (addressee or "").split()
    if not full or not words or "&" in words or "and" in [w.lower() for w in words]:
        return False
    return sorted(w.lower() for w in words) == sorted(w.lower() for w in full.split())


def greeting_name(addressee: str, contact: dict | None) -> str:
    """The name after "Dear": goes_by, else the first name — when the addressee is that
    contact. Anyone else (an organisation, a fund, a joint account) keeps the name as given."""
    if not is_the_contact(addressee, contact):
        return (addressee or "").strip()
    goes_by = (contact.get("goes_by") or "").strip()
    return goes_by or contact["full_name"].strip().split()[0]


def partner_of(contact: dict | None) -> dict | None:
    """The contact's partner record (contacts.partner_id), if live. The free-text `partner`
    column is a name only; it is not a confirmed person, so it is never used to address anyone."""
    pid = ((contact or {}).get("partner_id") or "").strip()
    if not pid or pid == (contact or {}).get("contact_id"):
        return None
    p = webdb.one("contacts", "contact_id", pid)
    if not p or (p.get("archived") or "") == "1":
        return None
    return p


def partner_cc(contact: dict | None, to: str = "") -> str:
    """The partner's email to copy on a thank-you, or "" (no partner, no email, or it is the
    address already in To)."""
    e = contact_email(partner_of(contact))
    if not e or e.lower() in {a.strip().lower() for a in (to or "").split(",")}:
        return ""
    return e


def donor_cc(addressee: str, contact: dict | None, to: str = "") -> str:
    """The cc a thank-you to `addressee` adds by default: the contact's partner, only when the
    addressee IS that contact (an organisation or a joint record copies no one)."""
    return partner_cc(contact, to) if is_the_contact(addressee, contact) else ""


def addressing(addressee: str, contact: dict | None, to: str, base_cc: str = "",
               partner: bool = True) -> dict:
    """{greeting, cc} for a thank-you email: the name after "Dear", and base_cc plus the partner
    (partner=False when someone has chosen the copies themselves: receipt_recipient.chosen)."""
    return {"greeting": greeting_name(addressee, contact),
            "cc": join_cc(base_cc, donor_cc(addressee, contact, to) if partner else "")}


def join_cc(*parts: str) -> str:
    """Comma-join cc lists, dropping blanks and repeats (case-insensitive), order kept."""
    out, seen = [], set()
    for part in parts:
        for a in (part or "").split(","):
            a = a.strip()
            if a and a.lower() not in seen:
                seen.add(a.lower())
                out.append(a)
    return ", ".join(out)
