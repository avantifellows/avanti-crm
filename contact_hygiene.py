"""Contact-field hygiene: the shared rules for what a name, an organisation and an
address may look like.

Top level (not scripts/) on purpose: deploy.sh rsyncs only root *.py, so anything the
nightly pipeline or a prod cleanup needs must live here.

Two of these defects were manufactured by our own pipeline. link_profiles
`_org_from_email` title-cases the email domain stem, which is where 'Justjobsnetwork'
and 'Povertyactionlab' (J-PAL) came from, and `_name_from_email` jams the local part
into a name, which is where 'Anjanaoza98' came from. So the same rules that clean the
existing rows are the ones the creation path has to apply going forward, or the mess
regenerates nightly.
"""
from __future__ import annotations

import re

# Free providers where a near-miss TLD is a typo, not a real domain: gmail.co is always
# a truncated gmail.com. Only providers we can be certain about — real .co companies
# (acmelabs.co, samplecorp.co) exist and must be left alone.
TLD_TYPO = {
    "gmail.co": "gmail.com", "gmail.con": "gmail.com", "gmail.cm": "gmail.com",
    "gmail.om": "gmail.com", "gmial.com": "gmail.com", "gmai.com": "gmail.com",
    "yahoo.co": "yahoo.com", "yahoo.con": "yahoo.com", "hotmail.co": "hotmail.com",
    "hotmail.con": "hotmail.com", "outlook.co": "outlook.com",
}


def fix_tld_typo(email: str) -> tuple[str, bool]:
    """(email, was_fixed). An unambiguous truncated provider TLD is corrected, because
    the contact is otherwise unreachable."""
    e = (email or "").strip()
    local, _, dom = e.partition("@")
    if dom.lower() in TLD_TYPO:
        return f"{local}@{TLD_TYPO[dom.lower()]}", True
    return e, False


# A domain stem that ENDS in one of these is a jammed compound, not a brand:
# 'acmetrusts', 'samplealliance', 'povertyactionlab', 'rocketlearning'. Length alone
# cannot catch these — 'Acmetrusts' is 10 characters, and so are the genuine 'Salesforce'
# and 'Samplerock'.
# Kept to org-structure words, so brands that merely end in a common noun
# ('Blackrock', 'Bluestone', 'Salesforce') are not caught.
_ORG_SUFFIXES = (
    "trust", "trusts", "foundation", "foundations", "network", "networks", "fund",
    "funds", "group", "learning", "lab", "labs", "project", "projects", "association",
    "initiative", "initiatives", "alliance", "institute", "society", "charity",
    "ventures", "partners", "advisors", "consulting", "academy", "schools", "college",
    "university", "philanthropies", "trustees", "welfare", "mission", "sansthan",
)


def looks_mangled(org: str, email: str = "") -> bool:
    """True when an organisation name is a title-cased email domain stem rather than a
    real name — 'Justjobsnetwork', 'Povertyactionlab', 'Languageandlearningfoundation'.

    A real one-word brand ('Google', 'Microsoft', 'Northwind', 'IBM') is short or an
    acronym, so length plus 'no spaces' separates them without a hardcoded list. When an
    email is supplied the name must actually mirror its domain, so a genuine but unusual
    single-word name is left alone.
    """
    o = (org or "").strip()
    if not o or " " in o or "-" in o or "&" in o or "." in o:
        return False
    if o.isupper():                 # acronym like IBM / HDFC / EY
        return False
    low = o.lower()
    jammed_suffix = any(low.endswith(sfx) and len(low) > len(sfx) + 2
                        for sfx in _ORG_SUFFIXES)
    if len(o) < 11 and not jammed_suffix:   # 'Northwind' (9), 'Microsoft' (9) are fine
        return False
    if email and "@" in email:
        stem = email.lower().split("@")[-1].rsplit(".", 1)[0].split(".")[-1]
        return re.sub(r"[^a-z0-9]", "", o.lower()) == re.sub(r"[^a-z0-9]", "", stem)
    return True


def name_from_email(email: str) -> str:
    """A name from the local part, but ONLY when it actually separates words.

    'asha.example@' -> 'Asha Example' is a reasonable guess; 'ashaexample98@' is not — an old
    version returned 'Ashaexample98', which then sat in the CRM as a person's name and got
    exported to Mailchimp. A bare initial is dropped for the same reason: 'v.kapur@' says
    the surname is Kapur and the first name is *unknown*, not that it is 'V', and 20
    contacts were carrying 'V Kapur'-shaped names because an earlier version kept it.
    A blank name is honest and leaves the row for a human.

    Both creation paths share this one definition: contact discovery
    (link_profiles.collect_candidates, as the fallback when the message headers carried
    no display name) and the de-anonymizing of a donation by donor email
    (webdb.ensure_individual_accounts).
    """
    local = (email or "").split("@", 1)[0]
    if not re.search(r"[._\-+]", local):
        return ""                      # no separator → nothing to split, don't invent
    words = [re.sub(r"\d+$", "", w) for w in re.split(r"[._\-+]", local)]
    words = [w for w in words if len(w) > 1]      # drop bare initials, keep real words
    return " ".join(w.capitalize() for w in words)


_QUOTE_PAIRS = {"'": "'", '"': '"', "\u2018": "\u2019", "\u201c": "\u201d", "`": "`"}


def unquote_name(name: str) -> str:
    """Drop quotes wrapped around a whole name: "'Asha Example'" -> "Asha Example". Mail and
    calendar clients send display names like 'Name' <a@b.c>; three contacts were created with
    the quotes kept (Sep-Nov 2026). Only a matching pair around the whole string goes, so an
    apostrophe inside a name (O'Brien, D'Souza) is never touched."""
    s = (name or "").strip()
    while len(s) >= 2 and _QUOTE_PAIRS.get(s[0]) == s[-1]:
        s = s[1:-1].strip()
    return s


def clean_full_name(full: str) -> tuple[str, str]:
    """Conservative cleanup of a CRM full_name. (cleaned, reason).

    Only what is provably safe:
      * collapse repeated whitespace and trim ('Asha  Rao' -> 'Asha Rao')
      * strip digits that rode in from an email local part, and only at the END of a
        token ('Kumar37' -> 'Kumar'), never mid-name
      * drop a hash/base32 token that is obviously not a name

    It never re-cases and never removes an initial. Initials carry meaning in a full
    name: 'Asha G K' and 'Meera R Sample' are complete names, and 'TVR Rao' and
    'Anna van der Berg' are correctly capitalised already. An earlier version of this
    dropped the initials and title-cased everything, which would have corrupted 230
    contacts — hence the explicit tests.
    """
    s = (full or "").strip()
    if not s:
        return "", ""
    out, reasons = [], []
    if unquote_name(s) != s:
        reasons.append("quotes")
    for tok in unquote_name(s).split():
        # Two independent junk signals: a long consonant run, and sheer length. The
        # real offender in the data was a 76-char base32 blob sitting in a surname —
        # it contains vowels, so the consonant test alone missed it.
        if len(tok) >= 40:
            reasons.append("junk-token")
            continue
        if len(tok) >= 25 and not re.search(r"[aeiou].*[aeiou]", tok.lower()):
            reasons.append("junk-token")
            continue
        t2 = re.sub(r"(?<=[A-Za-z])\d+$", "", tok)
        if t2 != tok:
            reasons.append("digits-stripped")
        if t2:
            out.append(t2)
    cleaned = " ".join(out)
    if cleaned != s and not reasons:
        reasons.append("whitespace")
    return cleaned, "; ".join(sorted(set(reasons)))


def split_for_mailchimp(full: str) -> tuple[str, str, str, str]:
    """(first, middle, last, flag) for Mailchimp's separate name columns.

    Deliberately stricter than clean_full_name: a lone initial is fine inside a full
    name but useless as a Last Name column ('Dear Mr S'), so it is dropped and the row
    is left incomplete for a human rather than mailed. Never invents a surname.
    """
    parts = [p for p in (full or "").split() if p]
    if not parts:
        return "", "", "", ""
    flags = []

    def part(tok: str) -> str:
        if len(tok) >= 25 and not re.search(r"[aeiou].*[aeiou]", tok.lower()):
            flags.append("junk-token")
            return ""
        t = re.sub(r"\d+", "", tok).strip(".,;:_|/\\-")
        if t != tok:
            flags.append("digits-stripped")
        if len(t) <= 1:
            flags.append("initial-only")
            return ""
        return t

    if len(parts) == 1:
        return part(parts[0]), "", "", "; ".join(sorted(set(flags)))
    first = part(parts[0])
    last = part(parts[-1])
    middle = " ".join(p for p in (part(x) for x in parts[1:-1]) if p)
    return first, middle, last, "; ".join(sorted(set(flags)))
