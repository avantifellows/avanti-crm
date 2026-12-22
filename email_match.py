"""What an email address says about a person: where they work, not which account they belong on.

Someone writing from a company's domain works there. Whether they matter to that company's ACCOUNT
is another question: a company we raise from can also employ dozens of our individual donors. Until
Dec 2026 a matching domain put the person on the company's account, and with them their mail and the
tasks raised from it, so one donor's next step showed on their employer's page.

So a domain now links a contact to the INSTITUTION (place, then link). The account is added only when
something clearer than the domain ties the person to it:

  * they are on an email, or in a meeting, with a contact who is already on that account;
  * the meeting's title names the account (calendar_ingest passes `named`);

and never by the first of those at an `employers` account, one whose institution also has people
with their own Individual account: there, colleagues write to each other about their own giving, and
a person decides. Nor is anyone put back on an account they were taken off
(company_people.taken_off).

Used by every job that links a contact it found: link_orphan_contacts (nightly), promoteDiscoveries
(new senders), calendar_ingest (meeting guests) and contact_rescreen. The jobs that file MAIL and
MEETINGS by domain (link_profiles, apply_contact_links, calendar_ingest.ingest_events) still do so
for an ordinary funder, and skip an employers() account: there only its own contacts' addresses
file to it.
"""
from __future__ import annotations

import bank_counterparties
import company_people
import webdb
from email_common import EMAIL_RE, FREE_MAIL_DOMAINS


def _s(v) -> str:
    return "" if v is None or v != v else str(v).strip()   # v != v: a blank read from parquet is NaN


def domain_of(email) -> str:
    return _s(email).lower().rpartition("@")[2]


def employers(accts: list) -> set:
    """The account_ids of companies whose institution also has a live Individual account. Takes rows from
    the database or from the pipeline's parquet (which calls `type` account_type)."""
    live = [a for a in accts if _s(a.get("institution_id")) and _s(a.get("archived")) != "1"]

    def person(a):
        return (_s(a.get("type")) or _s(a.get("account_type"))) == "Individual"
    has_people = {_s(a["institution_id"]) for a in live if person(a)}
    return {a["account_id"] for a in live if not person(a) and _s(a["institution_id"]) in has_people}


class Placer:
    """Decides, and records, where a contact found by email belongs. Make one per run."""

    def __init__(self, accts: list, contacts: list, mail=None):
        """mail: messages with sender / to_recipients / cc_recipients; None reads the emails table."""
        import server
        self.accts = accts
        self.employers = employers(accts)
        self.off = company_people.taken_off()
        self.mail = mail
        self.on = {}                       # address -> the accounts its contact is on
        for c in contacts:
            names = set(server._acct_names(c))
            for e in EMAIL_RE.findall(f"{_s(c.get('primary_email'))} {_s(c.get('other_emails'))}".lower()):
                self.on.setdefault(e, set()).update(names)
        self._reload()

    def _reload(self):
        self.insts = {i["institution_id"]: i for i in webdb.rows("institutions")}
        self.by_domain = {}
        for i in self.insts.values():
            if _s(i.get("domain")):
                self.by_domain.setdefault(_s(i["domain"]).lower(), i["institution_id"])

    def _institution(self, dom: str, account) -> str:
        """The account's institution, else the one with this domain, or ""."""
        iid = _s((account or {}).get("institution_id"))
        return iid if iid in self.insts else self.by_domain.get(dom, "")

    def _written_with(self, email: str) -> set:
        """Every other address on a message this one is on."""
        if self.mail is None:
            if not webdb.has_table("emails"):
                return set()
            like = f"%{email}%"
            rows = webdb.rows("emails", "sender LIKE ? OR to_recipients LIKE ? OR cc_recipients LIKE ?", (like,) * 3)
        else:
            rows = self.mail
        out = set()
        for m in rows:
            seen = {a.lower() for f in ("sender", "to_recipients", "cc_recipients") for a in EMAIL_RE.findall(_s(m.get(f)))}
            if email in seen:
                out |= seen
        return out - {email}

    def place(self, email, account=None, contact_id="", beside=(), named=False) -> dict:
        """{"account": name or "", "institution": label or "", "why"} for a person at this address.
        `account` is the one account the address's domain (or the meeting title, `named`) points at;
        `beside` is who else was in the meeting. Writes nothing."""
        email = _s(email).lower()
        dom = domain_of(email)
        out = {"account": "", "institution": "", "why": "no_match"}
        if not dom or dom in FREE_MAIL_DOMAINS or bank_counterparties.on_our_bank_domain(email):
            if account and named:
                out.update(account=account["account_name"], why="title")
            return out
        iid = self._institution(dom, account)
        if iid:
            i = self.insts[iid]
            out.update(institution=_s(i.get("legal_name")) or _s(i.get("domain")), why="institution")
        elif account and _s(account.get("type")) != "Individual":
            out.update(institution=_s(account.get("legal_name")) or account["account_name"], why="institution")
        if not account or (contact_id, account["account_name"]) in self.off:
            return out
        name = account["account_name"]
        if named:
            out.update(account=name, why="title")
        elif account["account_id"] not in self.employers and any(
                name in self.on.get(e, ()) for e in set(beside) | self._written_with(email)):
            out.update(account=name, why="colleague")
        return out

    def link(self, user, contact_id, email, account=None) -> str:
        """Link the contact to the institution place() named, making it when the company has none yet
        (and then linking the company to it too, as when both have this very domain). A contact that has an institution keeps it.
        Returns the institution_id, or ""."""
        import server
        c = webdb.one("contacts", "contact_id", contact_id)
        if not c or _s(c.get("institution_id")):
            return ""
        dom = domain_of(email)
        iid, theirs = self._institution(dom, account), _s((account or {}).get("domain")).lower() == dom
        if not iid:
            if not account or _s(account.get("type")) == "Individual":
                return ""
            label = _s(account.get("legal_name")) or account["account_name"]
            iid = server.contact_edit.find_institution(label)
            if not iid:
                iid = server.saveRecord(user, {"table": "Institutions", "values": {
                    "legal_name": label, "domain": _s(account.get("domain"))}})["id"]
            self._reload()
            theirs = True
        if account and theirs and not _s(account.get("institution_id")) and _s(account.get("type")) != "Individual":
            server.setAccountInstitution(user, account["account_id"], iid)
            account["institution_id"] = iid
        server.setContactInstitution(user, contact_id, iid)
        return iid
