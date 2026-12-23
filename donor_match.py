"""Is this gift really from the donor its NAME points to? A person confirms when the emails differ.

A gift arrives with a name and usually an email. The importers look for the donor by email, then by
name (an alias, a contact, an account). Two people can share a name: in Dec 2026 a new donor's first
gift was credited to someone with the same name who last gave in 2012, because the name matched and
nobody looked at the email. So:

  * the gift's email is on a contact → that person, whatever the name says;
  * the name matches someone whose email we do not hold → that person, as before;
  * the name matches someone whose email we hold, and it is a DIFFERENT one → nobody is credited.
    The gift stays untagged with the match kept as a suggestion in `donations.tag_hint` (the column
    donor_hints.py fills for bank credits). Bank Recon shows "Same person? <name>", and someone tags
    it (mapDonation), to that donor or to another.

Emails "we hold" for a donor: every address on the contacts of their account, plus the address of any
gift a person has tagged to them by hand. The second is how a yes is remembered: a donor confirmed
once is not asked about again when they next give from that address.

Only a person's own name is checked this way. A gift naming a company is not held: many people at one
company write from many addresses.

Used by donations_ingest.match_donation (every file and API import that matches by name),
webdb.ensure_individual_accounts (Stripe, Razorpay and the giving pages) and mapDonation's
"tag the other gifts with this name" step.
"""
from __future__ import annotations

import json

import webdb

SOURCE = "email_differs"        # tag_hint.source of a gift held here
_HUMAN = ("manual", "tag_ui")   # donations.tag_source of a tag a person made
_GMAIL = ("gmail.com", "googlemail.com")


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def norm_email(v) -> str:
    """One spelling per mailbox: lower case, and for Gmail without dots or a +tag. "" if not an email.
    Razorpay sends a placeholder at its own domain when the payer gave no address."""
    local, at, domain = _s(v).lower().partition("@")
    if not (local and at and "." in domain) or " " in local + domain or domain == "razorpay.com":
        return ""
    if domain in _GMAIL:
        local, domain = local.split("+")[0].replace(".", ""), _GMAIL[0]
    return f"{local}@{domain}"


def _emails(contact: dict) -> list[str]:
    raw = [contact.get("primary_email"), *_s(contact.get("other_emails")).replace(";", ",").split(",")]
    return [e for e in map(norm_email, raw) if e]


class People:
    """Who each email belongs to, and which emails each donor uses. Make one per import run."""

    def __init__(self, accounts=None, contacts=None, gifts=None):
        accounts = webdb.rows("accounts") if accounts is None else accounts
        contacts = webdb.rows("contacts") if contacts is None else contacts
        gifts = webdb.rows("donations", "IFNULL(account_id,'')<>'' AND IFNULL(donor_email,'')<>''"
                           ) if gifts is None else gifts
        self.accounts = {a["account_id"]: a for a in accounts}
        self.contacts = {c["contact_id"]: c for c in contacts}
        self._by_name = {}
        for a in accounts:
            self._by_name.setdefault(_s(a.get("account_name")).lower(), a["account_id"])
        self._known: dict[str, set] = {}          # Individual account_id → its emails
        self._confirmed: dict[str, set] = {}      # email → accounts a person tagged it to
        self._by_email: dict[str, tuple] = {}     # email → (rank, contact_id)
        for c in contacts:
            own = self.own_account(c)
            # One person can have two contacts with one address, one of them on their employer's
            # account. The one with an account of their own is the donor.
            live = not _s(c.get("archived"))
            for i, e in enumerate(_emails(c)):
                rank = (live, bool(own), i == 0)
                if rank > self._by_email.get(e, ((),))[0]:
                    self._by_email[e] = (rank, c["contact_id"])
                for aid in self._own_accounts(c):
                    self._known.setdefault(aid, set()).add(e)
        for d in gifts:
            e = norm_email(d["donor_email"])
            if e and _s(d.get("tag_source")).startswith(_HUMAN) and self.is_person(d["account_id"]):
                self._known.setdefault(d["account_id"], set()).add(e)
                self._confirmed.setdefault(e, set()).add(d["account_id"])

    def add(self, account_id: str, name: str, email: str) -> None:
        """An Individual account made during this run, so a second gift under its name is checked too."""
        self.accounts[account_id] = {"account_id": account_id, "account_name": name, "type": "Individual"}
        self._by_name.setdefault(name.lower(), account_id)
        if norm_email(email):
            self._known.setdefault(account_id, set()).add(norm_email(email))

    def is_person(self, account_id) -> bool:
        return _s((self.accounts.get(account_id) or {}).get("type")).lower() == "individual"

    def _own_accounts(self, contact: dict) -> list[str]:
        ids = [self._by_name.get(n.strip().lower()) for n in _s(contact.get("account")).split(",") if n.strip()]
        return [i for i in ids if i and self.is_person(i)]

    def own_account(self, contact) -> str:
        """The contact's own Individual account, wherever it comes in their list of accounts, or ""."""
        return next(iter(self._own_accounts(contact or {})), "")

    def contact_for(self, email) -> str:
        """The contact_id that holds this email (primary or other), or ""."""
        return self._by_email.get(norm_email(email), ("", ""))[1]

    def account_for(self, email) -> str:
        """The person's account this email belongs to: their contact's, else the one account a person
        has tagged a gift from this address to. "" if there is none."""
        own = self.own_account(self.contacts.get(self.contact_for(email)))
        confirmed = self._confirmed.get(norm_email(email), ())
        return own or (next(iter(confirmed)) if len(confirmed) == 1 else "")

    def differs(self, email, account_id="", contact_id="") -> bool:
        """True when a name led to this donor, we hold an email for them, and it is not this one."""
        e = norm_email(email)
        if not e:
            return False
        known = set(self._known.get(account_id, ())) if account_id else set()
        if contact_id and not (account_id and not self.is_person(account_id)):
            c = self.contacts.get(contact_id) or {}
            known.update(_emails(c))
            known.update(self._known.get(self.own_account(c), ()))
        return bool(known) and e not in known

    def suggestion(self, email, account_id="", contact_id="") -> str:
        """The tag_hint for a gift held on this match: who it may be, and why it was not credited."""
        c = self.contacts.get(contact_id) or {}
        account_id = account_id or self.own_account(c)
        a = self.accounts.get(account_id) or {}
        name = _s(a.get("account_name")) or _s(c.get("full_name"))
        held = _s(c.get("primary_email")) or next(
            (_s(x.get("primary_email")) for x in self.contacts.values()
             if account_id and account_id in self._own_accounts(x) and _s(x.get("primary_email"))), "")
        return json.dumps({
            "account_id": account_id, "account_name": _s(a.get("account_name")),
            "account_type": _s(a.get("type")), "name": name, "source": SOURCE, "how": "name only",
            "label": "Same name, different email", "link": "", "others": [],
            "gift_email": _s(email), "known_email": held})


def held(d: dict) -> bool:
    """Is this gift waiting for a person to say whether it is the donor its name points to?"""
    if _s(d.get("account_id")) or not _s(d.get("tag_hint")):
        return False
    return json.loads(d["tag_hint"]).get("source") == SOURCE


def hold(c, donation_ids, suggestion: str) -> list[str]:
    """Leave these gifts untagged with the suggestion, on the caller's connection. A tag a person made
    is never touched. Returns the ids that changed (a gift already held the same way does not)."""
    out = []
    for did in donation_ids:
        d = c.execute("SELECT account_id, contact_id, tag_source, tag_hint FROM donations "
                      "WHERE donation_id=?", (did,)).fetchone()
        if _s(d["account_id"]) and _s(d["tag_source"]).startswith(_HUMAN):
            continue
        if not _s(d["account_id"]) and not _s(d["contact_id"]) and _s(d["tag_hint"]) == suggestion:
            continue
        c.execute("UPDATE donations SET account_id='', contact_id='', tag_hint=? WHERE donation_id=?",
                  (suggestion, did))
        out.append(did)
    return out
