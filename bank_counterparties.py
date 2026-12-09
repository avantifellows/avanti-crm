"""Our BANKS are counterparties, never donors — even when the same bank also gives to us.

A bank Avanti banks with often runs a CSR arm that funds it: same company, same email
domains, two unrelated relationships. Left alone, the email matcher cannot tell them
apart, so the bank's system mail (balance alerts, wire notices) becomes a CONTACT on the
donor's timeline and the task extractor files banking chores ("follow up on the rejected
wire", "add a signatory") on the donor's page. That happened in September 2026.

The line is drawn where the two relationships actually split:

  * bank_domains — whole domains that are ONLY ever the bank (alerts, account management,
    card marketing). Every subdomain included. No donor writes from them.
  * bank_addresses — named bank-side people on a domain the bank SHARES with its CSR arm.
    The domain cannot be excluded (the donor's staff write from it too), so the bankers
    are listed one by one, each on the evidence of their own mail (account opening, KYC,
    approval matrix, statements). Never list a CSR contact here, or the donor goes dark.
  * our_bank_domains — domains of every bank we bank with. Nothing is excluded on these;
    they stop GUESSING: link_orphan_contacts may not attach a contact on one of them to an
    account by domain stem or name, because a bank's staff are overwhelmingly bankers.

Worked example, with org config
    bank_domains = ["bank.example"], bank_addresses = ["rm@csr-bank.example"],
    our_bank_domains = ["bank.example", "csr-bank.example"]
  is_bank("alerts@mail.bank.example")      → True   (subdomain of a bank-only domain)
  is_bank("rm@csr-bank.example")           → True   (a named banker)
  is_bank("csr.lead@csr-bank.example")     → False  (the donor side of a shared domain)
  on_our_bank_domain("csr.lead@csr-bank.example") → True  (no guessing a link for them)

A bank counterparty is treated like one of our own addresses: it never gets a vote on which
donor a thread belongs to (link_profiles.counterparties) and is never proposed as a new
contact (link_profiles._is_noise). The lists are Avanti's private config (org_config.py);
grow bank_addresses there when a new banker appears.
"""
from __future__ import annotations

import org_config


def _domain(email: str) -> str:
    e = (email or "").strip().lower()
    return e.rsplit("@", 1)[1] if "@" in e else ""


def _under(domain: str, roots) -> bool:
    return any(domain == d or domain.endswith("." + d) for d in roots)


def on_our_bank_domain(email: str) -> bool:
    """True when `email` sits on (a subdomain of) a domain of a bank we bank with."""
    d = _domain(email)
    return bool(d) and _under(d, org_config.get("our_bank_domains", []))


def is_bank(email: str) -> bool:
    """True when `email` is one of our banks rather than anyone we raise money from."""
    d = _domain(email)
    if not d:
        return False
    if email.strip().lower() in {a.lower() for a in org_config.get("bank_addresses", [])}:
        return True
    return _under(d, org_config.get("bank_domains", []))
