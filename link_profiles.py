"""Connects email activity to donors, and builds the per-donor views.

This is the "who does this belong to, and what's been happening" module. It
takes the raw mail the pipeline pulled in and works out which donor each
message is about, notices new people worth tracking, measures how recently we
talked to each donor, and assembles the account brief the web app displays. The functions run in this order (each exposed as `run_<name>()`):

  run_process_emails
        Read the Gmail dumps, and for each message decide which donor
        account it belongs to, trying these in order of trust:
          1. a human-set link (someone told us this address is donor X)
          2. the address is a known contact on an account
          3. the address's domain matches an account's domain
          4. the donor's distinctive name appears in the SUBJECT line
        Only the COUNTERPARTIES are considered — our own addresses never decide
        whose thread it is (see counterparties()).
        Writes emails.parquet (one row per message) recording the matches + why.

  run_enrich_contacts_from_emails
        Spot email senders/recipients who aren't contacts yet (skipping noise
        like no-reply@, and our own staff) and add them to this run's working
        contacts. Because the CRM is the source of truth, these surface as
        "discoveries" for the team to accept in the web app — they don't get
        written straight into the master record.

  run_build_activity
        For each contact, work out last_contact_on / who last contacted them /
        a Warm-Cold-Dormant status from how long ago that was; roll those up to
        the account. Pure transforms here are unit-tested.

  run_build_activity_feed
        The last N emails per account and per contact — the activity feed shown
        under each donor/contact in the web app.

  run_account_brief
        One combined per-account view joining account details + linked contacts
        + recent Discord channel activity + recent email — the thing the
        dossiers, digests and per-owner DMs all read from.

(The matching is deliberately rule-based, not AI — it's fast, cheap, and every
match records its reason so it can be audited. An older build_profile step that
wrote donor_profile.parquet was retired — nothing consumed it.)
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from email.utils import getaddresses
from pathlib import Path

import pandas as pd

import bank_counterparties
import channel_match
import contact_hygiene
import datastore
import email_common
import email_match
import org_config


# === process_emails.py ===

AVANTI_DOMAINS = {"avantifellows.org", "avantifellowsusa.org", "avanti.in"}   # avanti.in: ours (2026-09-26)
GENERIC_DOMAINS = {
    "gmail.com", "outlook.com", "yahoo.com", "hotmail.com", "icloud.com",
    "googlemail.com",
    # google.com is a donor's (Google) real domain BUT also a mega Workspace domain —
    # recruiters, internal ED-search threads, anyone @google.com would domain-match the
    # Google account and flood it with unrelated mail. Excluded from the domain sweep;
    # real Google contacts still match by their exact address (email_to_account).
    "google.com",
    # equant.co.in is our ACCOUNTING FIRM. One of its staff is also an individual donor,
    # so their contact address made every firm staffer domain-match that donor's account.
    # Excluded from the domain sweep only; the donor still matches by their exact address.
    "equant.co.in",
} | AVANTI_DOMAINS

# Extra email domains that belong to an account beyond its primary `domain`.
# Some donors correspond from several corporate domains (e.g. a bank's staff write
# from both its brand domain and its parent's). Aliases are authoritative — they
# override any domain inferred from a contact's email. They name real donors, so the
# live map is org config `domain_aliases` ({domain: account_id}); this dict adds to it.
DOMAIN_ALIASES: dict = {}

NOISE_SENDERS = {
    "mailer-daemon@googlemail.com", "noreply@uber.com", "support@luma.com",
    "zapier@avantifellows.org", "zoom@avantifellows.org",
    "social@avantifellows.org", "comments-noreply@docs.google.com",
    "invoice+statements@mail.anthropic.com",
}
NOISE_DOMAINS = {
    "ascendinternational.org", "mail.beehiiv.com", "mail.anthropic.com",
    "googlegroups.com", "yourstory.com", "substack.com",
    "ft.live.ft.com", "mail.live.ft.com", "hindugroup.org.in",
    "emailer.taxmann.com", "kotaksecurities.com",
    "uniglobetandv.in", "sattva.co.in", "mystartupcfo.com", "agarwaljetley.com",
    "maed.in", "lastbench.studio", "vestrylaight.com", "workbay.in",
    "udhyam.org", "t4.education", "savelifefoundation.org",
}

# Account-name phrases too common in ordinary mail to match on. Donor names that collide
# with everyday words live in org config `name_blocklist`; this set adds to it.
# "unrestricted" and "anonymous" are the names of bookkeeping buckets, not funders: the
# catch-all account for unrestricted gifts and the anonymous-gift buckets. The subject
# pass turns them into one-word patterns, so a prize mailing about "unrestricted prize
# funding" (Oct 2026) was filed on the catch-all, and its AI summary then told the team to
# chase the prize there. No real mail is about these accounts by name.
NAME_BLOCKLIST = {"agency", "afusa", "unrestricted", "anonymous"}


def domain_of(email: str) -> str:
    if not email or "@" not in email:
        return ""
    return email.split("@", 1)[1].lower().strip()


def counterparties(sender: str, tos: list[str], ccs: list[str]) -> list[str]:
    """The addresses on a message that are NOT ours — everyone matching runs over.

    Whose thread this is, is decided by who we are talking TO. That one of us is on it
    says nothing about which donor it concerns, so our own addresses never get a vote:
    they are neither a `link:`, an `email:` nor a `domain:` match.

    Leaving ourselves in attached every thread a colleague touched to any account they
    are a contact of — and one account has eleven such contacts, `ACC-AFUSA`, the AF USA
    entity, whose "contacts" are Avanti's own US staff. 695 threads landed on it (Notion
    invoices, Chase balance alerts, newsletters, Google Docs share notices): 47% of every
    auto-todo in the CRM, against 2 real open tasks. `GENERIC_DOMAINS` already folds in
    `AVANTI_DOMAINS`, but only the `domain:` pass consulted it — the `email:` pass matched
    our exact addresses straight out of `email_to_account`, which is where all 695 came from.

    A message with no counterparty at all (one of us to another of us) matches nothing,
    which is the honest answer for it.

    Our BANKS are dropped the same way (bank_counterparties): AF USA banks with JPMorgan
    Chase, which is also a donor, and our banker's @jpmorgan.com mail was domain-matching
    the donor and filing wire / signatory chores on its page.

    A malformed address (no domain at all) is dropped too: it can match nothing, and
    counting it would let a message through the "no counterparty" guard on nothing.
    """
    return [e for e in [sender] + list(tos) + list(ccs)
            if e and domain_of(e) and domain_of(e) not in AVANTI_DOMAINS
            and not bank_counterparties.is_bank(e)]


def build_email_map(accounts: pd.DataFrame, contacts: pd.DataFrame) -> dict[str, str]:
    """Contact address → account id, for the `email:` pass (and the domain inference)."""
    # account name → id, so a contact linked only by account NAME (no account_id FK —
    # common) still maps its email to an account. Without this, e.g. an individual donor
    # at a gmail.com address (domain-excluded) had NO match path and never appeared.
    _name2id = {str(a["account_name"]).strip().lower(): a["account_id"]
                for _, a in accounts.iterrows() if pd.notna(a.get("account_name"))}

    def _acct_id_for(c):
        if pd.notna(c.get("account_id")) and str(c.get("account_id")).strip():
            return c["account_id"]
        for nm in str(c.get("account") or "").split(","):     # first resolvable account name
            aid = _name2id.get(nm.strip().lower())
            if aid:
                return aid
        return None

    email_to_account: dict[str, str] = {}
    for _, c in contacts.iterrows():
        aid = _acct_id_for(c)
        if not aid:
            continue
        if pd.notna(c["primary_email"]):
            email_to_account[str(c["primary_email"]).lower().strip()] = aid
        if pd.notna(c.get("other_emails")):
            for e in re.split(r"[,;\s]+", str(c["other_emails"])):
                e = e.strip().lower()
                if "@" in e:
                    email_to_account[e] = aid
    return email_to_account


def build_domain_map(accounts: pd.DataFrame, email_to_account: dict[str, str]
                     ) -> tuple[dict[str, str], dict[str, set[str]]]:
    """Domain → account for the `domain:` pass, plus the contact domains left out of it.

    Three sources, in order of trust:
      1. DOMAIN_ALIASES — authoritative, override everything;
      2. an account's own `domain` field (typed, or learnt by account_domains.persist);
      3. a domain INFERRED from the addresses of the account's contacts.

    (3) used to be first-come: whichever contact was read first claimed the whole domain
    for its account. That is wrong whenever a domain's people sit on several accounts:
      * an intermediary — a CSR consultant, bank, law firm — whose staff are contacts on
        each client. Two staff of one CSR consultancy sat on one funder's account, so every
        thread from that consultancy (working with four other funders) was filed under it:
        in Nov 2026, 444 of that funder's 561 email events in 90 days, and every AI layer
        reading account_events (status briefs, concerns, summaries) reported other
        funders' business as theirs;
      * an employer of several individual donors — all of one tech company's mail went to
        whichever of its employee-donors was read first.
    So a contact domain is inferred only when its owner is clear: every address on it
    points at one account, or more than half of them (at least two) sit on one
    ORGANISATION account — a firm's 36 contacts outweigh the one alumnus of it who
    is a contact elsewhere. Anything else is returned in `shared` and left to the
    exact-address pass, which still matches each person to their own account.

    An account whose company also has people with their own Individual account
    (email_match.employers) takes no domain at all, typed or inferred: only its own contacts'
    addresses file to it. A stranger's mail there may be about their own giving.
    """
    aliases = {**org_config.get("domain_aliases", {}), **DOMAIN_ALIASES}
    domain_to_account: dict[str, str] = {}
    employers = email_match.employers(accounts.to_dict("records"))
    for _, a in accounts.iterrows():
        if pd.notna(a.get("domain")) and a["domain"] and a["account_id"] not in employers:
            d = str(a["domain"]).lower().strip()
            if d and d not in GENERIC_DOMAINS:
                domain_to_account.setdefault(d, a["account_id"])

    # Pipeline parquet carries `account_type`; the live table calls it `type`.
    type_col = "account_type" if "account_type" in accounts.columns else "type"
    individual = {a["account_id"] for _, a in accounts.iterrows()
                  if str(a.get(type_col) or "").strip().lower() == "individual"}

    by_domain: dict[str, Counter] = {}
    for em, aid in email_to_account.items():
        d = domain_of(em)
        if d and d not in GENERIC_DOMAINS:
            by_domain.setdefault(d, Counter())[aid] += 1
    shared: dict[str, set[str]] = {}
    for d, per_acct in by_domain.items():
        if d in domain_to_account or d in aliases:
            continue
        owner, n = per_acct.most_common(1)[0]
        if owner in employers:
            shared[d] = set(per_acct)
        elif len(per_acct) == 1 or (owner not in individual and n >= 2
                                  and n * 2 > sum(per_acct.values())):
            domain_to_account[d] = owner
        else:
            shared[d] = set(per_acct)
    # Explicit aliases win (override any inferred mapping).
    for d, aid in aliases.items():
        domain_to_account[d] = aid
    return domain_to_account, shared


def build_name_patterns(accounts: pd.DataFrame, blocked: set[str]) -> list[tuple[re.Pattern, str, str]]:
    """One (pattern, account_id, phrase) per account for the subject-line name pass.

    The phrase is the legal name (else the account name) with any parenthetical, company
    suffixes and words under three letters dropped, cut to three words. A phrase in
    `blocked` or under five letters gets no pattern, so that account is never matched by name.
    """
    name_patterns: list[tuple[re.Pattern, str, str]] = []
    for _, a in accounts.iterrows():
        candidates = []
        if pd.notna(a.get("legal_name")) and a["legal_name"]:
            candidates.append(str(a["legal_name"]))
        candidates.append(str(a["account_name"]))

        for raw in candidates:
            clean = re.sub(r"\s*\([^)]*\)\s*", " ", raw).strip()
            clean = re.sub(r"\b(LLC|Ltd|Limited|Inc\.?|Pvt\.?|Pvt Ltd|Co\.?|LLP|Co\.?, Ltd\.?|SE|S\.A\.|S\.A|GmbH|Foundation Trust|Foundation|Trust)\b\.?", "", clean, flags=re.IGNORECASE).strip()
            words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9&]*", clean) if len(w) >= 3]
            if not words:
                continue
            phrase = " ".join(words[:3]) if len(words) >= 2 else words[0]
            phrase_norm = phrase.lower()
            if phrase_norm in blocked or len(phrase_norm.replace(" ", "")) < 5:
                continue
            pat = re.compile(rf"\b{re.escape(phrase)}\b", re.IGNORECASE)
            name_patterns.append((pat, a["account_id"], phrase))
            break
    return name_patterns


def _donor_link_for(email: str):
    try:
        import donor_links
        return donor_links.account_for(email)
    except Exception:
        return None


def run_process_emails():
    try:
        import donor_links
        donor_links.pull_from_gcs_if_configured()
    except Exception:
        pass

    contacts = pd.read_parquet(datastore.path("contacts"))
    accounts = pd.read_parquet(datastore.path("accounts"))
    accounts_lookup = {a["account_id"]: a["account_name"] for _, a in accounts.iterrows()}

    email_to_account = build_email_map(accounts, contacts)

    print(f"Loaded {len(contacts)} contacts, {len(accounts)} accounts.")
    print(f"Built email→account map: {len(email_to_account)} entries.")

    domain_to_account, shared = build_domain_map(accounts, email_to_account)
    print(f"Domain→account map: {len(domain_to_account)} entries.")
    if shared:
        # Loud on purpose: each of these is a domain the sweep will NOT match, so its mail
        # reaches an account only through an exact contact address (or a typed domain).
        print(f"  {len(shared)} contact domain(s) span several accounts — not inferred: "
              + ", ".join(f"{d} ({len(a)})" for d, a in sorted(shared.items())[:12])
              + (" …" if len(shared) > 12 else ""))

    blocked = NAME_BLOCKLIST | set(org_config.get("name_blocklist", []))
    name_patterns = build_name_patterns(accounts, blocked)

    print(f"Name patterns: {len(name_patterns)} (one per account, blocking generics)")

    rows = []
    # Folds one mailbox's overlapping daily pull windows (gmail_pull writes a batch per start day).
    # Gmail ids are per mailbox, so an email in two team inboxes has two ids and both copies are
    # kept, one row per viewing_user — reconcile and discovery_owner rely on that (checked on prod
    # 5 Dec 2026: 3,158 emails in 2-10 mailboxes, every copy present). Readers that want one row
    # per email collapse copies themselves (account_events.collapse).
    seen_msg_ids: set[str] = set()
    dead_links: dict[str, str] = {}  # email → stale account_id (target not a live account)
    for path in sorted(glob.glob("data/gmail_*.json")):
        with open(path) as f:
            data = json.load(f)
        for thread in data.get("threads", []):
            tid = thread["id"]
            for msg in thread.get("messages", []):
                mid = msg.get("id")
                if mid and mid in seen_msg_ids:
                    continue
                if mid:
                    seen_msg_ids.add(mid)
                sender = (msg.get("sender") or "").lower()
                sender_domain = domain_of(sender)
                tos = [t.lower() for t in (msg.get("toRecipients") or [])]
                ccs = [c.lower() for c in (msg.get("ccRecipients") or [])]
                # Matching below is on bare addresses; the display names ride along only
                # into the stored to_recipients/cc_recipients so contact discovery can
                # read a real name back out. Absent for messages pulled before 2026-08.
                rcpt_names = msg.get("recipientNames") or {}
                subject = msg.get("subject") or ""
                snippet = msg.get("snippet") or ""
                ts = msg.get("date") or ""
                labels = msg.get("labelIds") or []

                is_sent = "SENT" in labels
                # Every match below runs over these — see counterparties().
                external = counterparties(sender, tos, ccs)
                if not external and not is_sent:
                    continue
                if sender in NOISE_SENDERS or sender_domain in NOISE_DOMAINS:
                    continue

                matched = set()
                match_reasons = []

                # Human-set links (donor_links) take precedence — someone
                # explicitly told us this sender belongs to a donor.
                for e in external:
                    aid = _donor_link_for(e)
                    if not aid:
                        continue
                    if aid not in accounts_lookup:
                        # Stale link: the target account was renamed/retired, so
                        # the id no longer exists. Skip it (would orphan the mail
                        # to a dead id) and surface it instead of silently routing.
                        dead_links[e] = aid
                        continue
                    if aid not in matched:
                        matched.add(aid)
                        match_reasons.append(f"link:{e}")

                for e in external:
                    if e in email_to_account:
                        aid = email_to_account[e]
                        if aid not in matched:
                            matched.add(aid)
                            match_reasons.append(f"email:{e}")

                for e in external:
                    d = domain_of(e)
                    if d in domain_to_account:
                        aid = domain_to_account[d]
                        if aid not in matched:
                            matched.add(aid)
                            match_reasons.append(f"domain:{d}")

                # Subject-only: name mentions in the BODY (e.g. third-party
                # pitches listing a donor among many past sponsors) were
                # producing false positives — auto-attaching unrelated threads
                # to the donor's account. Subject hits are high-signal.
                search_text = subject
                for pat, aid, phrase in name_patterns:
                    if aid in matched:
                        continue
                    if pat.search(search_text):
                        matched.add(aid)
                        match_reasons.append(f"name:{phrase}")

                rows.append({
                    "thread_id": tid,
                    "message_id": msg.get("id"),
                    "ts": ts,
                    "is_sent": is_sent,
                    "viewing_user": msg.get("viewing_user") or thread.get("viewing_user") or "",   # gmail_pull stamps it
                    "sender": sender,
                    "sender_name": msg.get("sender_name") or "",
                    "to_recipients": email_common.with_display_names(tos, rcpt_names),
                    "cc_recipients": email_common.with_display_names(ccs, rcpt_names),
                    "subject": subject,
                    "snippet": snippet[:500],
                    "labels": ",".join(labels),
                    "matched_account_ids": ",".join(sorted(matched)),
                    "matched_account_names": ", ".join(accounts_lookup.get(a, a) for a in sorted(matched)),
                    "match_reasons": "; ".join(match_reasons),
                    "n_matches": len(matched),
                })

    df = pd.DataFrame(rows)
    df["ts"] = pd.to_datetime(df["ts"], errors="coerce", utc=True)
    df = df.sort_values("ts", ascending=False).reset_index(drop=True)
    df["pulled_at"] = datetime.now(timezone.utc).isoformat()
    df.to_parquet(datastore.path("emails"), index=False)

    print(f"\n✓ Wrote emails.parquet ({len(df)} messages)")
    print(f"  Matched to ≥1 account: {(df['n_matches'] > 0).sum()}")
    print(f"  Unmatched: {(df['n_matches'] == 0).sum()}")

    if dead_links:
        print(f"\n⚠ {len(dead_links)} donor_links point at retired account ids "
              f"(skipped — fix the link target in donor_links.json):")
        for e, aid in sorted(dead_links.items()):
            print(f"    {e} → {aid}")

    print("\n=== Top matched accounts (by message count) ===")
    matched_rows = df[df["n_matches"] > 0].copy()
    matched_rows["account_list"] = matched_rows["matched_account_ids"].str.split(",")
    exploded = matched_rows.explode("account_list")
    top = exploded["account_list"].value_counts().head(20)
    for aid, n in top.items():
        name = accounts_lookup.get(aid, "?")
        print(f"  {n:3d}  {aid:30s}  {name}")


# === enrich_contacts_from_emails.py ===

CONTACTS_PARQUET = datastore.path("contacts")
EMAILS_PARQUET = datastore.path("emails")
SINCE_DAYS = 90

NOISE_LOCALS = {
    "no-reply", "noreply", "do-not-reply", "donotreply", "notifications",
    "notification", "alerts", "alert", "support", "help", "info",
    "team", "hello", "contact", "admin", "postmaster", "mailer-daemon",
    "bounce", "bounces", "news", "newsletter", "updates", "billing",
    "accounts", "receipts", "invoice", "invoices", "security", "abuse",
}
NOISE_DOMAIN_TOKENS = (
    "noreply", "mailer", "mailgun", "sendgrid", "mandrill", "amazonses",
)
SKIP_DOMAINS = {
    "avantifellows.org",
    # personal mailbox shouldn't seed new contacts via sender — handled by
    # filtering on viewing_user too.
}

ADDR_RE = re.compile(r'(?:"?([^"<>]*?)"?\s*)?<?([\w.+\-]+@[\w.\-]+\.\w+)>?')


def _parse_address(raw: str) -> tuple[str, str] | None:
    if not raw or not isinstance(raw, str):
        return None
    m = ADDR_RE.search(raw)
    if not m:
        return None
    name = (m.group(1) or "").strip().strip('"').strip()
    email = m.group(2).strip().lower()
    return name, email


def _parse_list(raw: str) -> list[tuple[str, str]]:
    """(name, address) pairs from a stored To/Cc field. getaddresses, not a split on
    ',' — now that the pull keeps display names, a quoted one contains a comma
    ('"Doe, Jane" <jane@example.com>') and splitting shreds the address."""
    if not raw or not isinstance(raw, str):
        return []
    out = []
    for name, addr in getaddresses([raw]):
        a = (addr or "").strip().lower()
        if a:
            out.append(((name or "").strip().strip('"').strip(), a))
    return out


def _is_noise(email: str) -> bool:
    if bank_counterparties.is_bank(email):   # our bank is never a contact to discover
        return True
    local, _, domain = email.partition("@")
    if local in NOISE_LOCALS:
        return True
    if any(t in domain for t in NOISE_DOMAIN_TOKENS):
        return True
    if domain in SKIP_DOMAINS:
        return True
    return False


_name_from_email = contact_hygiene.name_from_email


def _org_from_domain(domain: str) -> str:
    """The domain stem as an organisation name, but only when the result is plausibly a
    real name.

    'google.com' -> 'Google' is right; 'justjobsnetwork.org' -> 'Justjobsnetwork' and
    'povertyactionlab.org' -> 'Povertyactionlab' (J-PAL) are not names at all, and this
    function is where those came from — 200 contacts and 45 exported rows worth. Guarded
    by the same rule that cleans them up, so the defect cannot be reintroduced here.
    """
    if not domain or domain in email_common.FREE_MAIL_DOMAINS:
        return ""
    root = domain.split(".")[0]
    candidate = root.capitalize()
    if contact_hygiene.looks_mangled(candidate, f"x@{domain}"):
        return ""                      # a jammed stem is worse than no organisation
    return candidate


def collect_candidates(emails: pd.DataFrame, known_emails: set[str], since_days: int) -> dict[str, dict]:
    """Walk emails, collect first-seen entry per new address.

    Also accumulates the evidence the person gate needs: how many humans were on the
    thread, the subject lines seen for that address, and `we_wrote` — whether one of our
    staff ever addressed them directly (To/Cc of a message we sent), the two-way signal.
    Screening happens in screen_candidates() so this stays a pure collection step.
    """
    df = emails.copy()
    df["ts_dt"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=since_days)
    df = df[df["ts_dt"] >= cutoff]

    found: dict[str, dict] = {}
    for _, r in df.iterrows():
        addrs: list[tuple[str, str]] = []
        sender_parsed = _parse_address(r.get("sender") or "")
        if sender_parsed:
            addrs.append(sender_parsed)
        addrs.extend(_parse_list(r.get("to_recipients") or ""))
        addrs.extend(_parse_list(r.get("cc_recipients") or ""))

        # Humans on this message, excluding our own staff: the "several people" half of
        # the create rule, and the signal that separates a thread from a blast.
        participants = len({e for _, e in addrs
                            if e and domain_of(e) not in (AVANTI_DOMAINS | {""})})
        subject = str(r.get("subject") or "")
        # Sent by one of us → everyone it was addressed to is someone we wrote to.
        ours = bool(sender_parsed) and domain_of(sender_parsed[1]) in AVANTI_DOMAINS
        addressed = {e for _, e in addrs[1 if sender_parsed else 0:]} if ours else set()

        for name, email in addrs:
            if email in known_emails:
                continue
            if _is_noise(email):
                continue
            if email in found:
                # keep the widest participant count and accumulate subjects as evidence
                f = found[email]
                f["participants"] = max(f["participants"], participants)
                f["we_wrote"] = f["we_wrote"] or email in addressed
                if subject and subject not in f["text"]:
                    f["text"] = (f["text"] + " | " + subject)[:600]
                continue
            domain = email.split("@", 1)[1] if "@" in email else ""
            display_name = name or _name_from_email(email)
            parts = display_name.split()
            found[email] = {
                "full_name": display_name,
                "first_name": parts[0] if parts else display_name,
                "last_name": " ".join(parts[1:]) if len(parts) > 1 else "",
                "primary_email": email,
                "organisation": _org_from_domain(domain),
                "domain": domain,
                "first_seen_ts": str(r.get("ts") or "")[:19],
                "participants": participants,
                "we_wrote": email in addressed,
                "text": subject[:600],
            }
    return found


def screen_candidates(candidates: dict, use_llm: bool = True) -> dict:
    """Drop candidates that are not individual humans in work correspondence.

    This is the gate that stops the nightly run recreating what a cleanup archived: a
    rejected address is remembered in person_checks and added to ignore_list, so it is
    never proposed again. Rule first, LLM only for the genuinely ambiguous —
    see person_gate.
    """
    if not candidates:
        return candidates
    try:
        import person_gate
    except Exception as e:  # noqa: BLE001
        print(f"[enrich_contacts] person_gate unavailable ({e}) — creating nothing this "
              f"run rather than adding unscreened contacts", file=sys.stderr)
        return {}
    keep, rejected = person_gate.screen(
        {e: {"name": c.get("full_name"), "participants": c.get("participants"),
             "text": c.get("text"), "we_wrote": c.get("we_wrote")} for e, c in candidates.items()},
        use_llm=use_llm)
    print(f"[enrich_contacts] screened {len(candidates)}: keep {len(keep)}, "
          f"rejected {len(rejected)}")
    for e, why in list(rejected.items())[:15]:
        print(f"    reject {e} — {why}")
    return {e: c for e, c in candidates.items() if e in keep}


def next_contact_id(existing: pd.DataFrame) -> int:
    if existing.empty or "contact_id" not in existing.columns:
        return 1
    nums = []
    for cid in existing["contact_id"].dropna():
        m = re.match(r"C-(\d+)$", str(cid))
        if m:
            nums.append(int(m.group(1)))
    return (max(nums) + 1) if nums else 1


def run_enrich_contacts_from_emails():
    if not Path(CONTACTS_PARQUET).exists():
        sys.exit(f"ERROR: {CONTACTS_PARQUET} missing — run build_crm first")
    if not Path(EMAILS_PARQUET).exists():
        print(f"[enrich_contacts] {EMAILS_PARQUET} missing — nothing to do")
        return

    contacts = pd.read_parquet(CONTACTS_PARQUET)
    emails = pd.read_parquet(EMAILS_PARQUET)
    if emails.empty:
        print("[enrich_contacts] emails.parquet empty — nothing to do")
        return

    known = set(contacts["primary_email"].dropna().str.lower().tolist())
    other_email_series = contacts.get("other_emails")
    if other_email_series is not None:
        for v in other_email_series.dropna():
            for e in re.split(r"[,;\s]+", str(v).lower()):
                if "@" in e:
                    known.add(e)

    candidates = collect_candidates(emails, known, SINCE_DAYS)
    if not candidates:
        print("[enrich_contacts] no new contacts to add")
        return
    # Screen BEFORE creating: a contact created here is exported to Mailchimp later, so
    # a shared mailbox or campaign sender that slips through gets emailed as a donor.
    candidates = screen_candidates(candidates,
                                   use_llm=os.environ.get("AVANTI_PERSON_GATE_LLM", "1") == "1")
    if not candidates:
        print("[enrich_contacts] all candidates rejected by the person gate")
        return

    next_id = next_contact_id(contacts)
    now_iso = datetime.now(timezone.utc).isoformat()
    new_rows = []
    for c in candidates.values():
        new_rows.append({
            "contact_id": f"C-{next_id:05d}",
            "account_id": None,
            "first_name": c["first_name"],
            "last_name": c["last_name"],
            "full_name": c["full_name"],
            "primary_email": c["primary_email"],
            "other_emails": None,
            "organisation": c["organisation"] or None,
            "job_title": None,
            "city_region": None,
            "state": None,
            "country": None,
            "primary_avanti_contact": None,
            "legal_entity": None,
            "priority": None,
            "tags": None,
            "linkedin": None,
            "introduced_by": None,
            "next_steps": None,
            "notes": f"Auto-added from email enrichment (first seen {c['first_seen_ts']}, domain {c['domain']})",
            "asks": None,
            "donations_2024": 0.0,
            "donations_2025": 0.0,
            "donations_2026": 0.0,
            "total_donations_till_date": 0.0,
            "created_at": now_iso,
            "phone": None,
            "source_labels": None,
            "notes_gcontacts": None,
            "birthday": None,
            "source": "email_enrich",
        })
        next_id += 1

    new_df = pd.DataFrame(new_rows)
    # Align columns with the master so concat keeps the original schema
    for col in contacts.columns:
        if col not in new_df.columns:
            new_df[col] = None
    new_df = new_df[contacts.columns]

    merged = pd.concat([contacts, new_df], ignore_index=True)
    merged.to_parquet(CONTACTS_PARQUET, index=False)
    print(f"[enrich_contacts] ✓ added {len(new_rows)} new contact(s) — total now {len(merged)}")


# === build_activity.py ===

DERIVED_COLS = ["last_contact_on", "contacted_by", "comm_status"]
_EMAIL = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def comm_status(last_ts, now=None) -> str:
    """Bucket a contact by how long since last contact."""
    if last_ts is None or pd.isna(last_ts):
        return "None"
    now = now or pd.Timestamp.now(tz="UTC")
    days = (now - last_ts).days
    if days <= 14:
        return "Active"
    if days <= 45:
        return "Warm"
    if days <= 120:
        return "Cold"
    return "Dormant"


def _addrs(v) -> set[str]:
    """Lowercased email addresses from a list or delimited string field."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return set()
    text = " ".join(v) if isinstance(v, (list, tuple)) else str(v)
    return {m.lower() for m in _EMAIL.findall(text)}


def build_contact_activity(emails: pd.DataFrame, contacts: pd.DataFrame, now=None) -> pd.DataFrame:
    """One row per contact with activity: contact_id, last_ts, last_contact_on,
    contacted_by, comm_status. Contacts with no email activity are omitted."""
    now = now or pd.Timestamp.now(tz="UTC")
    addr2cid: dict[str, str] = {}
    for _, c in contacts.iterrows():
        for a in _addrs(c.get("primary_email")) | _addrs(c.get("other_emails")):
            addr2cid.setdefault(a, c["contact_id"])

    latest: dict[str, tuple] = {}  # contact_id -> (ts, contacted_by)
    if not emails.empty:
        em = emails.copy()
        em["ts_dt"] = pd.to_datetime(em["ts"], utc=True, errors="coerce")
        for _, e in em.iterrows():
            ts = e["ts_dt"]
            if pd.isna(ts):
                continue
            parties = _addrs(e.get("sender")) | _addrs(e.get("to_recipients")) | _addrs(e.get("cc_recipients"))
            by = e.get("viewing_user") or ""
            for a in parties:
                cid = addr2cid.get(a)
                if cid and (cid not in latest or ts > latest[cid][0]):
                    latest[cid] = (ts, by)

    rows = [{
        "contact_id": cid,
        "last_ts": ts,
        "last_contact_on": ts.strftime("%Y-%m-%d"),
        "contacted_by": by,
        "comm_status": comm_status(ts, now),
    } for cid, (ts, by) in latest.items()]
    return pd.DataFrame(rows, columns=["contact_id", "last_ts", "last_contact_on", "contacted_by", "comm_status"])


def rollup_account_activity(contact_act: pd.DataFrame, contacts: pd.DataFrame, now=None) -> pd.DataFrame:
    """Account-level activity = the most-recent contact across its contacts."""
    now = now or pd.Timestamp.now(tz="UTC")
    cid2acc = dict(zip(contacts["contact_id"], contacts["account_id"]))
    best: dict[str, tuple] = {}  # account_id -> (ts, contacted_by)
    for _, r in contact_act.iterrows():
        acc = cid2acc.get(r["contact_id"])
        if not acc or (isinstance(acc, float) and pd.isna(acc)):
            continue
        ts = r["last_ts"]
        if acc not in best or ts > best[acc][0]:
            best[acc] = (ts, r["contacted_by"])
    rows = [{
        "account_id": acc,
        "last_contact_on": ts.strftime("%Y-%m-%d"),
        "contacted_by": by,
        "comm_status": comm_status(ts, now),
    } for acc, (ts, by) in best.items()]
    return pd.DataFrame(rows, columns=["account_id", "last_contact_on", "contacted_by", "comm_status"])


def _merge_into_table(name: str, key: str, act: pd.DataFrame) -> None:
    """Add/refresh the derived columns on a parquet table, keyed by `key`."""
    df = datastore.read(name)
    df = df.drop(columns=[c for c in DERIVED_COLS if c in df.columns], errors="ignore")
    cols = [key] + DERIVED_COLS
    df = df.merge(act[cols] if not act.empty else pd.DataFrame(columns=cols), on=key, how="left")
    datastore.write(df, name)


def run_build_activity():
    try:
        emails = datastore.read("emails")
    except FileNotFoundError:
        print("[build_activity] no emails table — skipping", file=sys.stderr)
        return
    contacts = datastore.read("contacts")
    cact = build_contact_activity(emails, contacts)
    aact = rollup_account_activity(cact, contacts)

    _merge_into_table("contacts", "contact_id", cact)
    _merge_into_table("accounts", "account_id", aact)
    print(f"[build_activity] contacts with activity: {len(cact)} · accounts: {len(aact)}")


# === build_activity_feed.py ===

COLS = ["entity_type", "entity_id", "ts", "source", "direction", "who", "subject", "snippet"]


def _s(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)


def build_email_activity(emails: pd.DataFrame, contacts: pd.DataFrame, per: int = 10) -> pd.DataFrame:
    if emails.empty:
        return pd.DataFrame(columns=COLS)
    e = emails.copy()
    e["ts_dt"] = pd.to_datetime(e["ts"], utc=True, errors="coerce")
    e = e[e["ts_dt"].notna()].sort_values("ts_dt", ascending=False)
    addr2cid: dict[str, str] = {}
    for _, c in contacts.iterrows():
        for a in _EMAIL.findall((_s(c.get("primary_email")) + " " + _s(c.get("other_emails"))).lower()):
            addr2cid.setdefault(a, c["contact_id"])
    acc_n: dict[str, int] = {}
    con_n: dict[str, int] = {}
    rows = []
    for _, m in e.iterrows():
        rec = {
            "ts": m["ts_dt"].strftime("%Y-%m-%d %H:%M"), "source": "email",
            "direction": "out" if bool(m.get("is_sent")) else "in",
            "who": _s(m.get("sender_name")) or _s(m.get("sender")),
            "subject": _s(m.get("subject"))[:140], "snippet": _s(m.get("snippet"))[:200],
        }
        for aid in _s(m.get("matched_account_ids")).split(","):
            aid = aid.strip()
            if aid and acc_n.get(aid, 0) < per:
                rows.append({"entity_type": "account", "entity_id": aid, **rec})
                acc_n[aid] = acc_n.get(aid, 0) + 1
        seen = set()
        parties = _EMAIL.findall((_s(m.get("sender")) + " " + _s(m.get("to_recipients")) + " " + _s(m.get("cc_recipients"))).lower())
        for a in parties:
            cid = addr2cid.get(a)
            if cid and cid not in seen and con_n.get(cid, 0) < per:
                rows.append({"entity_type": "contact", "entity_id": cid, **rec})
                con_n[cid] = con_n.get(cid, 0) + 1
                seen.add(cid)
    return pd.DataFrame(rows, columns=COLS)


def run_build_activity_feed():
    if not datastore.exists("emails"):
        print("[build_activity_feed] no emails — skipping", file=sys.stderr)
        return
    feed = build_email_activity(datastore.read("emails"), datastore.read("contacts"))
    datastore.write(feed, "activity")
    print(f"[build_activity_feed] {len(feed)} activity rows "
          f"({feed['entity_id'].nunique()} entities)" if not feed.empty else "[build_activity_feed] 0 rows")


# === build_profile.py ===

PROFILE_PATH = datastore.path("donor_profile")


def latest_in_type(rows: pd.DataFrame, note_type: str) -> dict | None:
    sub = rows[rows["note_type"] == note_type]
    if sub.empty:
        return None
    r = sub.iloc[0]
    return {"ts": r["ts"], "author": r["author"], "content": r["content"]}


def run_build_profile():
    if not Path(datastore.path("donor_log")).exists():
        print("[build_profile] donor_log.parquet missing — writing empty profile")
        pd.DataFrame(columns=["account_id"]).to_parquet(PROFILE_PATH, index=False)
        return

    log_df = pd.read_parquet(datastore.path("donor_log"))
    accounts = pd.read_parquet(datastore.path("accounts"))

    log_df = log_df.sort_values("ts", ascending=False)
    cutoff_60d = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=60)
    log_df["ts_dt"] = pd.to_datetime(log_df["ts"], utc=True, errors="coerce")

    rows = []
    for _, a in accounts.iterrows():
        aid = a["account_id"]
        sub = log_df[log_df["account_id"] == aid]
        n_total = len(sub)
        recent = sub[sub["ts_dt"] >= cutoff_60d]

        open_next_steps = recent[recent["note_type"].isin({"next_step", "reminder"})]
        decisions = recent[recent["note_type"] == "decision"]
        blockers = recent[recent["note_type"] == "blocker"]

        authors = Counter(sub["author"].tolist())

        rows.append({
            "account_id": aid,
            "account_name": a["account_name"],
            "log_count_total": n_total,
            "log_count_60d": len(recent),
            "last_contact_ts": (sub["ts_dt"].max().isoformat() if not sub.empty and pd.notna(sub["ts_dt"].max()) else None),
            "latest_status": latest_in_type(sub, "status"),
            "open_next_steps": open_next_steps[["ts", "author", "content", "structured"]].to_dict(orient="records") if not open_next_steps.empty else [],
            "recent_decisions": decisions[["ts", "author", "content"]].to_dict(orient="records") if not decisions.empty else [],
            "open_blockers": blockers[["ts", "author", "content"]].to_dict(orient="records") if not blockers.empty else [],
            "top_authors": dict(authors.most_common(5)),
            "profile_updated_at": datetime.now(timezone.utc).isoformat(),
        })

    df = pd.DataFrame(rows)
    df["latest_status"] = df["latest_status"].apply(lambda v: json.dumps(v) if v else None)
    df["open_next_steps"] = df["open_next_steps"].apply(json.dumps)
    df["recent_decisions"] = df["recent_decisions"].apply(json.dumps)
    df["open_blockers"] = df["open_blockers"].apply(json.dumps)
    df["top_authors"] = df["top_authors"].apply(json.dumps)
    df.to_parquet(PROFILE_PATH, index=False)
    print(f"✓ Wrote {PROFILE_PATH} ({len(df)} accounts, {df['log_count_total'].sum()} log entries)")


# === account_brief.py ===

EXCLUDE_TYPES = {"LegalEntity"}
MIN_COMMON_PREFIX = 6


def norm(s) -> str:
    if pd.isna(s) or not s:
        return ""
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def channel_stem(channel_name: str) -> str:
    s = re.sub(r"-fr-[a-z\-]+$", "", channel_name)
    s = re.sub(r"-fr$", "", s)
    s = re.sub(r"-[a-z]{2}$", "", s)
    s = re.sub(r"[^a-z0-9]", "", s.lower())
    return s


def find_channel(account_name: str, legal_name, channels_stems, channels_tokens=None):
    """Link an account to a Discord channel.

    1) Common-prefix match on the normalized name (high precision).
    2) Fallback: shared *distinctive* token (≥5 chars, not a stopword).
       Catches "AIP - Asha Rao" ↔ #asha-rao-aip where the names
       share no prefix. Only accepts an unambiguous best channel.
    """
    candidates = [norm(account_name)]
    if legal_name and not pd.isna(legal_name):
        candidates.append(norm(legal_name))
    candidates = [c for c in candidates if len(c) >= MIN_COMMON_PREFIX]

    best_match = None
    best_overlap = MIN_COMMON_PREFIX - 1
    for stem, ch in channels_stems:
        if not stem or len(stem) < MIN_COMMON_PREFIX:
            continue
        for q in candidates:
            cp = len(os.path.commonprefix([stem, q]))
            if cp > best_overlap:
                best_overlap = cp
                best_match = ch
    if best_match is not None:
        return best_match

    # --- token fallback ---
    if not channels_tokens:
        return None
    acct_toks = channel_match.tokens(account_name) | channel_match.tokens(legal_name)
    if not acct_toks:
        return None
    scored = []
    for toks, ch in channels_tokens:
        shared = acct_toks & toks
        if shared:
            scored.append((sum(len(t) for t in shared), ch))
    if not scored:
        return None
    scored.sort(key=lambda x: x[0], reverse=True)
    # Reject ambiguous ties (two channels equally plausible).
    if len(scored) > 1 and scored[0][0] == scored[1][0]:
        return None
    return scored[0][1]


def _structured_context(n: int = 6, updates_days: int = 60) -> tuple[dict, dict]:
    """Per-account next-steps + recent-updates bullet text, sourced from the L4
    reconcile stores (account_tasks open items + account_updates), keyed by
    account_id. Replaces the per-channel LLM prose that build_brief/dossiers
    used to read from channel_summaries."""
    def _bullets(df: pd.DataFrame, col: str) -> dict:
        out: dict[str, str] = {}
        if df.empty:
            return out
        for aid, sub in df.groupby("account_id"):
            items = [str(v).strip() for v in sub[col].head(n) if str(v).strip()]
            if items:
                out[aid] = "\n".join(f"- {x}" for x in items)
        return out

    next_steps: dict = {}
    try:
        tasks = pd.read_parquet(datastore.path("account_tasks"))
        op = tasks[tasks["status"].fillna("open") == "open"].copy()
        if not op.empty:
            op["_t"] = op.apply(
                lambda r: f"{r['text']} (due {r['deadline']})"
                if str(r.get("deadline") or "").strip() else str(r["text"]), axis=1)
            next_steps = _bullets(op, "_t")
    except FileNotFoundError:
        pass

    updates: dict = {}
    try:
        upd = pd.read_parquet(datastore.path("account_updates"))
        if not upd.empty:
            cut = (datetime.now(timezone.utc) - timedelta(days=updates_days)).isoformat()
            upd = upd[upd["created_at"].fillna("") >= cut].sort_values("ts", ascending=False)
            updates = _bullets(upd, "text")
    except FileNotFoundError:
        pass
    return next_steps, updates


def build_brief() -> pd.DataFrame:
    accounts = pd.read_parquet(datastore.path("accounts"))
    contacts = pd.read_parquet(datastore.path("contacts"))
    channels = pd.read_parquet(datastore.path("channel_summaries"))
    emails = pd.read_parquet(datastore.path("emails"))

    channels_stems = [(channel_stem(ch["channel_name"]), ch) for _, ch in channels.iterrows()]
    channels_tokens = [(channel_match.channel_tokens(ch["channel_name"]), ch) for _, ch in channels.iterrows()]
    contact_counts = contacts.groupby("account_id").size()

    # Explicit channel→account links (human-set) win over fuzzy matching.
    channel_by_name = {str(ch["channel_name"]).lower().lstrip("#"): ch for _, ch in channels.iterrows()}
    explicit_channel = {}  # account_id -> channel row
    try:
        import channel_links
        channel_links.pull_from_gcs_if_configured()
        for chan_name, acct_id in channel_links.all_links().items():
            ch_row = channel_by_name.get(chan_name)
            if ch_row is not None:
                explicit_channel[acct_id] = ch_row
    except Exception:
        pass

    emails_exploded = emails.assign(aid=emails["matched_account_ids"].str.split(",")).explode("aid")
    emails_exploded = emails_exploded[emails_exploded["aid"].astype(str).str.len() > 0]
    email_counts = emails_exploded.groupby("aid").size()
    last_email = emails_exploded.groupby("aid")["ts"].max()

    # Structured per-account context now comes from the L4 reconcile stores
    # (account_tasks open items + account_updates recent), not per-channel LLM
    # prose. The brief column names keep their `discord_` prefix for consumer
    # stability, but the content spans Discord + email + notes.
    next_steps_by_aid, updates_by_aid = _structured_context()

    rows = []
    for _, a in accounts.iterrows():
        if a["account_type"] in EXCLUDE_TYPES:
            continue
        aid = a["account_id"]
        ch = explicit_channel.get(aid)
        if ch is None:
            ch = find_channel(a["account_name"], a.get("legal_name"), channels_stems, channels_tokens)
        rows.append({
            "account_id": aid,
            "account_name": a["account_name"],
            "legal_name": a.get("legal_name"),
            "domain": a.get("domain"),
            "type": a["account_type"],
            "fr_poc": a.get("fr_poc_initials"),  # = the single 'FR POC' sheet column
            "committed": a.get("committed_status"),
            "fy26_grant": a.get("total_grant_approved_fy26"),
            "fy27_grant": a.get("total_grant_approved_fy27"),
            "n_contacts": int(contact_counts.get(aid, 0)),
            "n_emails_30d": int(email_counts.get(aid, 0)),
            "last_email": last_email.get(aid).strftime("%Y-%m-%d") if aid in last_email.index and pd.notna(last_email.get(aid)) else None,
            "discord_channel": ch["channel_name"] if ch is not None else None,
            "discord_msgs": int(ch["msg_count"]) if ch is not None else 0,
            "discord_next_steps": next_steps_by_aid.get(aid),
            "discord_updates": updates_by_aid.get(aid),
        })

    return pd.DataFrame(rows).sort_values(
        ["n_emails_30d", "fy26_grant"], ascending=[False, False]
    ).reset_index(drop=True)


def run_account_brief():
    brief = build_brief()
    brief.to_parquet(datastore.path("account_brief"), index=False)

    print(f"✓ Wrote account_brief.parquet ({len(brief)} rows)\n")
    print("=== Top 25 accounts by recent email activity ===")
    print(brief.head(25)[
        ["account_name", "type", "fr_poc", "n_contacts", "n_emails_30d", "last_email", "discord_channel", "discord_msgs"]
    ].to_string(index=False))

    print("\n=== Accounts with Discord activity but few emails (chase) ===")
    chase = brief[(brief["discord_msgs"] > 5) & (brief["n_emails_30d"] < 3)].head(15)
    print(chase[["account_name", "type", "fr_poc", "n_emails_30d", "discord_channel", "discord_msgs"]].to_string(index=False))
