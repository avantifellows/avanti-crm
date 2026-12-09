"""Save an account's email domain when its own contacts make it obvious.

`accounts.domain` is what everything keys on to put people, emails and meetings on an account
(calendar_match, apply_contact_links, promoteDiscoveries, link_orphan_contacts). It was only ever
typed by hand, so an account created from a meeting or a call (a corporate funder, Oct
2026) sat with a blank domain and collected nothing. The pipeline did infer domains from linked
contacts (build_model.run_enrich_accounts, link_profiles), but only into parquet or memory — and
on prod that step is switched off — so the inference never reached the live record.

`persist` writes it to the LIVE account, conservatively:
  * the account is an ORGANISATION — never `type = 'Individual'`. A person's contacts carry
    their EMPLOYER's domain, and setting that on the person files every IBM / Cisco / LinkedIn
    email and contact under one donor. The first run (2026-10-05) did exactly that to 37
    individuals before this rule existed (link_profiles.GENERIC_DOMAINS records the same trap
    for a donor who works at our accounting firm);
  * the account's domain is blank (a typed domain is never changed);
  * contacts at a non-person address (bounce, no-reply, role mailbox) say nothing — that run
    gave Google `docos.bounces.google.com`;
  * every remaining linked contact shares ONE domain, which is not free-mail or a personal ISP
    (aol.com, sbcglobal.net…), not a subdomain of one, not Avanti's own, and not already
    another account's;
  * more than half of the domain's contacts, across ALL accounts, are this account's — a
    consultancy or employer whose people sit on several accounts belongs to none of them
    (two consultancy staff on one funder, Nov 2026: link_profiles.build_domain_map has the story);
  * and the domain is RECOGNISABLY the account's — its name (or the first part of a hyphenated
    name, acme-rt → "acme") is a word in the account or legal name — or at least two contacts
    share it. That is what kept an asset manager from `projectz.management` and a holding
    company from `ifip.group`, which one stray contact each had suggested.
Single-field change via update_fields + log_change, the same shape as an inline edit — not
saveRecord, whose full-record EDIT would blank the fields it isn't sent.
"""
from __future__ import annotations

import re

import calendar_match
import webdb


# Personal ISP / regional free-mail domains that GENERIC_DOMAINS (built for the email sweep)
# does not list. Seen on donor contacts in the first run.
PERSONAL = {"aol.com", "optonline.net", "earthlink.net", "sbcglobal.net", "comcast.net",
            "verizon.net", "att.net", "me.com", "mac.com", "live.com", "msn.com", "rediffmail.com",
            "protonmail.com", "proton.me", "ymail.com", "rocketmail.com", "gmx.com", "zoho.com",
            "yahoo.co.in", "yahoo.in", "yahoo.co.uk", "yahoo.es", "hotmail.co.uk", "outlook.in"}


def _domain(email: str) -> str:
    return calendar_match.domain_of(email).lstrip("@")


def _generic(d: str, generic: set) -> bool:
    """Free-mail, personal ISP, Avanti's own — or any subdomain of one (docos.bounces.google.com)."""
    bad = generic | PERSONAL | calendar_match.OWN_DOMAINS
    return d in bad or any(d.endswith("." + g) for g in bad) or d.startswith("yahoo.")


def _recognisable(d: str, a: dict) -> bool:
    """The domain's name is a word in the account or legal name (acme-rt.com → 'acme')."""
    label = d.split(".")[0]
    words = {label, label.split("-")[0]}
    hay = " " + re.sub(r"[^a-z0-9]+", " ", f"{a.get('account_name') or ''} {a.get('legal_name') or ''}".lower()) + " "
    return any(len(w) >= 3 and f" {w} " in hay for w in words)


def inferred(accounts: list[dict], contacts: list[dict], generic: set) -> dict:
    """account_id → domain, for the blank-domain ORGANISATION accounts whose contacts agree on
    one recognisable domain (see the module docstring for every rule)."""
    import email_common
    taken = {(a.get("domain") or "").lower().strip().lstrip("@") for a in accounts} - {""}
    by_name: dict = {}                # account name → {domain: set(contact ids)}
    for c in contacts:
        if str(c.get("archived") or "").strip():
            continue
        acct = (c.get("account") or "").strip()
        # `account` may hold several names (an advisor who introduced two funders) — such a
        # contact says nothing about either one's domain.
        if not acct or "," in acct:
            continue
        for em in [c.get("primary_email", "")] + re.split(r"[,;\s]+", str(c.get("other_emails") or "")):
            em = (em or "").strip().lower()
            d = _domain(em)
            if not d or _generic(d, generic) or email_common.non_person_email(em):
                continue
            by_name.setdefault(acct, {}).setdefault(d, set()).add(c.get("contact_id") or em)
    out = {}
    for a in accounts:
        if ((a.get("domain") or "").strip() or str(a.get("archived") or "").strip()
                or (a.get("type") or "").strip().lower() == "individual"):
            continue
        doms = by_name.get((a.get("account_name") or "").strip(), {})
        if len(doms) != 1:
            continue
        d, who = next(iter(doms.items()))
        if d in taken or not (_recognisable(d, a) or len(who) >= 2):
            continue
        # A domain whose people sit on OTHER accounts too is an intermediary's or an
        # employer's (see link_profiles.build_domain_map): two consultancy staff on Acme Corp must
        # not make the consultancy's domain Acme Corp's. Learn it only for the account holding most of them.
        everyone = sum(len(per.get(d, ())) for per in by_name.values())
        if len(who) * 2 <= everyone:
            continue
        out[a["account_id"]] = d
        taken.add(d)                  # never hand one domain to two accounts in a single run
    return out


def persist(user="system") -> dict:
    """Write inferred domains to the live accounts table. Returns {set: n, examples: [...]}."""
    import link_profiles
    # Read LIVE rows, not server._rows: the overlay layers the nightly parquet on top, and the
    # decision "is this domain blank?" must be about the record a person would edit.
    accts, contacts = webdb.rows("accounts"), webdb.rows("contacts")
    found = inferred(accts, contacts, link_profiles.GENERIC_DOMAINS)
    names = {a["account_id"]: a.get("account_name", "") for a in accts}
    for aid, d in found.items():
        webdb.update_fields("accounts", "account_id", aid, {"domain": d})
        # Own action name, so these are told apart from a person's edit (and undoable as a batch).
        webdb.log_change("accounts", aid, "learn-domain", user, [{"field": "domain", "old": "", "new": d}])
    return {"set": len(found), "examples": [f"{names.get(a, a)} → {d}" for a, d in list(found.items())[:12]]}


def undoLearntDomains(user, batch="2026-10-05 13:40", apply=False):
    """Undo learnt domains from one batch that the CURRENT rules would not set.

    For the first run's mistakes (2026-10-05 13:40, before the rules above: employer domains on
    37 individual donors, a bounce subdomain on Google, stray single-contact guesses). `batch`
    is the changelog timestamp prefix of that run — it was logged as a plain "edit", so the
    minute is what identifies it; later runs log "learn-domain" and match on that too. Only a
    domain still holding exactly the learnt value is blanked (a person's later edit wins), as a
    logged single-field change. Dry run unless apply=True. Admin only.
    """
    import link_profiles
    import server
    if not server._is_admin(user):
        raise PermissionError("Only an admin can undo learnt domains")
    accts = {a["account_id"]: a for a in webdb.rows("accounts")}
    learnt = [r for r in webdb.rows("changelog", "table_name='accounts' AND field='domain' AND ts LIKE ?",
                                    (f"{batch}%",))
              if r.get("action") in ("edit", "learn-domain") and (r.get("old") or "") == ""
              and (r.get("new") or "") and r.get("row_id") in accts]
    ids = {r["row_id"] for r in learnt}
    # Re-judge each with the current rules, as if its domain were still blank.
    probe = [{**a, "domain": ""} if a["account_id"] in ids else a for a in accts.values()]
    keep = inferred(probe, webdb.rows("contacts"), link_profiles.GENERIC_DOMAINS)
    undo = [(r["row_id"], accts[r["row_id"]].get("account_name", ""), r["new"]) for r in learnt
            if (accts[r["row_id"]].get("domain") or "") == r["new"] and keep.get(r["row_id"]) != r["new"]]
    if apply:
        for aid, _, d in undo:
            webdb.update_fields("accounts", "account_id", aid, {"domain": ""})
            webdb.log_change("accounts", aid, "unlearn-domain", user, [{"field": "domain", "old": d, "new": ""}])
    return {"apply": bool(apply), "batch": len(learnt), "undo": len(undo), "kept": len(learnt) - len(undo),
            "rows": [f"{n} → {d}" for _, n, d in undo]}
