"""Link contacts on no account to the INSTITUTION their email domain names, and to the account
only when something clearer than the domain ties them to it (email_match has the rule).

find_account says which account a domain points at:

Match priority (per contact, must be unambiguous):
  1. account.domain == email_domain                  (e.g. @acme.com     → Acme)
  2. account.domain endswith / startswith email_domain stem (subdomain etc.)
  3. account.legal_name contains the email_domain stem as a word
     (e.g. acmesec.in → "Acmesec Securities India" → Acme)
  4. account.account_name contains the stem

Only links when exactly one account matches; multi-matches get flagged in
the printed report for manual review. A contact someone took off an account is never put
back on it (company_people.taken_off). Idempotent.

Usage on the VM:
  AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python link_orphan_contacts.py [--apply]
"""
from __future__ import annotations

import re
import sys

import bank_counterparties
import email_match
import webdb

USER = "link_orphan_contacts"

GENERIC = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.in", "yahoo.co.in",
           "hotmail.com", "outlook.com", "live.com", "icloud.com", "me.com",
           "protonmail.com", "proton.me", "rediffmail.com", "ymail.com"}


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _domain(email: str) -> str:
    e = (email or "").strip().lower()
    if "@" not in e:
        return ""
    return e.split("@", 1)[1].strip()


def _stem(domain: str) -> str:
    """rksv.in → 'rksv'; sub.acme.co.uk → 'acme'. Take the last 'real' label
    (skip 2-letter ccTLDs + co/com etc.) — good enough for matching.

    'bank' and 'fin' are skipped too: RBI moved every Indian bank to x.bank.in (NBFCs to
    x.fin.in), and treating 'bank' as the organisation stemmed kotak.bank.in, icici.bank.in
    and hsbc.bank.in all to "bank" — which matched the one account named "... Bank" (HDFC)."""
    parts = domain.split(".")
    skip = {"com", "in", "co", "uk", "us", "org", "net", "edu", "io", "ai", "bank", "fin"}
    real = [p for p in parts if p and p not in skip]
    return real[-1] if real else domain


def _has_word(haystack: str, needle: str) -> bool:
    if not haystack or not needle:
        return False
    return re.search(r"\b" + re.escape(needle) + r"\b", haystack, re.I) is not None


def find_account(email: str, accts: list[dict]) -> tuple[list[dict], str]:
    """Return (candidate_accounts, reason). Empty list means no signal."""
    d = _domain(email)
    if not d or d in GENERIC:
        return [], "generic_or_no_domain"
    # A bank we BANK with is also a possible funder, and its staff are overwhelmingly
    # bankers — so never guess which account one of them belongs to. A person links them.
    if bank_counterparties.on_our_bank_domain(email):
        return [], "our_bank_domain"
    stem = _stem(d)
    if len(stem) < 3:
        return [], "stem_too_short"
    # 1. exact domain match
    by_exact = [a for a in accts if _s(a.get("domain")).lower() == d]
    if by_exact:
        return by_exact, "domain_exact"
    # 2. domain suffix relationship (covers regional subdomains)
    by_suffix = [a for a in accts if _s(a.get("domain")).lower().endswith("." + d)
                 or d.endswith("." + _s(a.get("domain")).lower())
                 or (_s(a.get("domain")).lower() and _stem(_s(a.get("domain")).lower()) == stem)]
    if by_suffix:
        return by_suffix, "domain_stem"
    # 3. legal_name word match
    by_legal = [a for a in accts if _has_word(_s(a.get("legal_name")), stem)]
    if by_legal:
        return by_legal, "legal_name_word"
    # 4. account_name word match
    by_name = [a for a in accts if _has_word(_s(a.get("account_name")), stem)]
    if by_name:
        return by_name, "account_name_word"
    # 5. a hyphenated stem's first part — acme-rt.com is "Acme Research & Technologies", and
    #    "acme-rt" is not a word in that name. Only a long-enough head, and the caller still
    #    links only on a single candidate, so "acme" matching two accounts links nothing.
    head = stem.split("-", 1)[0]
    if head != stem and len(head) >= 4:
        by_head = [a for a in accts if _has_word(_s(a.get("account_name")), head)
                   or _has_word(_s(a.get("legal_name")), head)]
        if by_head:
            return by_head, "domain_head_word"
    return [], "no_match"


def run(apply: bool = False) -> dict:
    webdb.ensure_schema()
    accts = [a for a in webdb.rows("accounts") if _s(a.get("archived")) != "1"]
    contacts = webdb.rows("contacts")
    orphans = [c for c in contacts if not _s(c.get("account")) and _s(c.get("primary_email"))
               and _s(c.get("archived")) != "1"]
    stats = {"orphans": len(orphans), "linked": 0, "institution": 0, "ambiguous": 0, "no_match": 0}
    placer = email_match.Placer(accts, contacts)
    for c in orphans:
        cid, email = c["contact_id"], _s(c.get("primary_email"))
        cands, reason = find_account(email, accts)
        if len(cands) > 1:
            print(f"  ambig {cid:12s} {email:40s} → {len(cands)} candidates ({reason}): "
                  + ", ".join(a["account_name"] for a in cands[:4]))
            stats["ambiguous"] += 1
        acct = cands[0] if len(cands) == 1 else None
        got = placer.place(email, acct, cid)
        who = f"{cid:12s} {_s(c.get('full_name'))[:24]:24s} {email:40s}"
        if got["account"]:
            print(f"  link  {who} → {got['account']}  [{got['why']}, {reason}]")
            stats["linked"] += 1
            if apply:
                webdb.update_fields("contacts", "contact_id", cid, {"account": got["account"]})
                webdb.log("contacts", cid, "link", got["account"], USER)
        if got["institution"] and not _s(c.get("institution_id")):
            print(f"  inst  {who} → {got['institution']}")
            stats["institution"] += 1
            if apply:
                placer.link(USER, cid, email, acct)
        elif not got["account"] and not cands:
            stats["no_match"] += 1
    return stats


if __name__ == "__main__":
    apply = "--apply" in sys.argv
    print(("[apply] " if apply else "[preview] ") + "linking orphan contacts...")
    print("result:", run(apply=apply))
