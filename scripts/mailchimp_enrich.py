#!/usr/bin/env python3
"""Enrich the Mailchimp import candidates: fill Organization, infer TAGS, and mark
interaction priority — so comms reviews a mostly-filled sheet instead of a blank one.

Runs on top of scripts/mailchimp_import_candidates.py's row builder. Three passes:

ORGANIZATION (was blank on ~2,200 of 2,706 rows)
  A. CRM domain map — learned from CRM rows that already pair an email domain with an
     organisation, plus accounts.domain. Zero guessing, and it reuses the spelling the
     CRM/Mailchimp already use ('Acme RE', not 'Acmere').
  B. Grounded web lookup PER DOMAIN, not per person — 1,196 rows collapse to ~740
     domains, so this is ~740 lookups instead of 1,196, and every person on a domain
     gets a consistent answer.
  C. Free-mail addresses (gmail/yahoo/…) carry no signal, so those need a per-person
     grounded lookup by name + email.

TAGS (blank on every row — the CRM has never originated a tag)
  Inferred from CRM facts: a real donation makes someone a Donor, an account without
  one makes them a Prospect, and the region comes from their country (falling back to
  the donating entity). Anything we cannot place gets FALLBACK_TAG so it is still
  importable and still identifiable as machine-assigned.

PRIORITY
  'H' when a human has actually interacted with them in the last year — a real email
  to/from them, a donation, or event attendance. That is the list worth mailing first.

Every derived value carries a source column (Organization Source, Tags Source,
Interaction). A guess must never be indistinguishable from a known fact: comms has to
be able to see what to verify. Web answers also record the URLs they came from.

Grounded lookups are cached to --cache so re-runs cost nothing.

Usage:
    ./venv/bin/python scripts/mailchimp_enrich.py                  # no web calls
    ./venv/bin/python scripts/mailchimp_enrich.py --web            # + grounded domains
    ./venv/bin/python scripts/mailchimp_enrich.py --web --web-people
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os
import re
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import contact_hygiene  # noqa: E402

from mailchimp_import_candidates import (  # noqa: E402
    ALLOWED_TAGS, HEADER, REQUIRED, resolve_country)

FALLBACK_TAG = "CRM Import Aug 6 2026"

FREE_MAIL = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.co.uk",
    "yahoo.in", "hotmail.com", "hotmail.co.uk", "outlook.com", "icloud.com", "me.com",
    "mac.com", "aol.com", "live.com", "msn.com", "rediffmail.com", "protonmail.com",
    "proton.me", "ymail.com", "mail.com", "gmx.com", "zoho.com", "yandex.com",
}

EUROPE = {
    "United Kingdom", "Netherlands", "Germany", "France", "Spain", "Switzerland",
    "Italy", "Sweden", "Norway", "Denmark", "Finland", "Ireland", "Belgium",
    "Austria", "Portugal", "Poland", "Luxembourg", "Czechia",
}

# Audit columns, appended AFTER the sheet's A→K block so a paste into the sheet is
# unaffected. Instructions say don't reshuffle A→K — this doesn't.
EXTRA = ["Priority", "Last Interaction", "Interaction", "Email Flag", "Name Flag",
         "Organization Source", "POC Source", "Tags Source", "Org Evidence", "Missing"]

# emails.viewing_user is the staff mailbox a message was pulled from, so it names the
# Avanti person on the thread. Mailchimp's POC column holds a first name, which is
# exactly what these resolve to. Shared/system mailboxes are not people and must never
# become a POC.
NOT_A_POC = {"crm", "grants", "info", "contact", "noreply", "no-reply"}


def mailbox_to_first_name(viewing_user: str) -> str:
    """'asha_example' -> 'Asha', 'ravi_avantifellowsusa' -> 'Ravi', 'crm_…' -> ''."""
    head = (viewing_user or "").strip().lower().split("_")[0]
    if not head or head in NOT_A_POC:
        return ""
    return head.capitalize()


TLD_TYPO = contact_hygiene.TLD_TYPO   # shared: see contact_hygiene


def email_verdict(email: str) -> tuple[str, str]:
    """(cleaned_email, flag). '' flag means a usable personal address.

    Fixes an unambiguous TLD typo first (so the corrected address gets classified, and
    so a fixed address can be matched against the audience), then defers to
    email_common.non_person_email — one shared definition of "not a person" across the
    CRM, the Mailchimp push and this tooling.
    """
    import email_common
    e = (email or "").strip()
    local, _, dom = e.partition("@")
    if dom.lower() in TLD_TYPO:
        return f"{local}@{TLD_TYPO[dom.lower()]}", "tld-typo-fixed"
    return e, email_common.non_person_email(e)


def addrs(*fields: str) -> set[str]:
    """Every email address in one or more recipient-ish strings."""
    out = set()
    for f in fields:
        for m in re.findall(r"[\w.+-]+@[\w.-]+\.\w+", f or ""):
            out.add(m.strip().lower())
    return out


def load_cache(path: str) -> dict:
    if os.path.exists(path):
        with open(path) as f:
            c = json.load(f)
    else:
        c = {}
    # 'misses' counts failed attempts SEPARATELY from answers. Caching an absent item
    # as a permanent empty answer is how a truncated response turns into 437 fake
    # UNKNOWNs that never get retried — the first version of this did exactly that.
    c.setdefault("domains", {})
    c.setdefault("people", {})
    c.setdefault("misses", {})
    return c


def save_cache(path: str, cache: dict) -> None:
    with open(path, "w") as f:
        json.dump(cache, f, indent=1)


def ask_domains(batch: list[str]) -> dict:
    """Grounded lookup: domain → organisation name. UNKNOWN is a valid answer and is
    strongly preferred over a plausible-sounding invention."""
    import llm_utils
    listing = "\n".join(f"- {d}" for d in batch)
    prompt = (
        "For each email domain below, name the organisation that owns it. Use web "
        "search. Give the organisation's common public name as it would appear in a "
        "CRM (e.g. 'acmetrust.org' -> 'Acme Trust', 'in.example.com' -> 'Example'), not a "
        "legal entity name and not a URL.\n"
        "If you cannot identify the owner from a credible source, answer exactly "
        "UNKNOWN. A wrong guess is far worse than UNKNOWN — these names get emailed "
        "to donors.\n"
        "If the domain is a personal/free email provider, answer UNKNOWN.\n\n"
        f"{listing}\n\n"
        'Reply ONLY with a JSON array: [{"domain":"...","organization":"..."}]'
    )
    text, sources = llm_utils.gemini_search(prompt, max_tokens=8000)
    uris = "; ".join(s["uri"] for s in (sources or [])[:3])
    out = {}
    for item in llm_utils.parse_json_list(text, tag="orgdomain"):
        if not isinstance(item, dict):
            continue
        d = (item.get("domain") or "").strip().lower().lstrip("@")
        org = (item.get("organization") or "").strip()
        if d and org and org.upper() != "UNKNOWN":
            out[d] = {"org": org, "evidence": uris}
    return out


def ask_people(batch: list[tuple[str, str]]) -> dict:
    """Grounded lookup: (name, email) → current employer/organisation."""
    import llm_utils
    listing = "\n".join(f"- {nm} <{em}>" for nm, em in batch)
    prompt = (
        "These are contacts of an Indian education nonprofit (Avanti Fellows). For "
        "each, identify the organisation/company they work for, using web search "
        "(LinkedIn, company sites, news).\n"
        "Answer exactly UNKNOWN unless a credible public source supports it. Do NOT "
        "infer an employer from a name, a country, or a similar-sounding person. A "
        "wrong employer gets emailed to a donor — UNKNOWN is much better.\n"
        "If the person appears to be an individual donor with no relevant "
        "organisation, answer INDIVIDUAL.\n"
        "Also give the city and country they are based in, same evidence standard — "
        'blank if not supported. Country must be a country ("United States", "India"), '
        "never a state or region.\n\n"
        f"{listing}\n\n"
        'Reply ONLY with a JSON array: '
        '[{"email":"...","organization":"...","city":"...","country":"..."}]'
    )
    text, sources = llm_utils.gemini_search(prompt, max_tokens=8000)
    uris = "; ".join(s["uri"] for s in (sources or [])[:3])
    out = {}
    for item in llm_utils.parse_json_list(text, tag="orgperson"):
        if not isinstance(item, dict):
            continue
        em = (item.get("email") or "").strip().lower()
        org = (item.get("organization") or "").strip()
        if not em:
            continue
        city = (item.get("city") or "").strip()
        country = resolve_country((item.get("country") or "").strip())
        if country.upper() == "UNKNOWN":
            country = ""
        if city.upper() == "UNKNOWN":
            city = ""
        if org.upper() == "UNKNOWN":
            org = ""
        elif org.upper() == "INDIVIDUAL":
            org = "Individual"
        if org or city or country:
            out[em] = {"org": org, "city": city, "country": country, "evidence": uris}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/local/crm.sqlite")
    ap.add_argument("--out", default="mailchimp_import_enriched.csv")
    ap.add_argument("--cache", default="data/local/mailchimp_org_cache.json")
    ap.add_argument("--web", action="store_true", help="grounded lookup for unknown domains")
    ap.add_argument("--web-people", action="store_true", help="grounded lookup per free-mail person")
    ap.add_argument("--trust-web-person", action="store_true",
                help="count per-person web org guesses as a filled field (default: "
                     "they are flagged for verification and do NOT satisfy ready)")
    ap.add_argument("--batch", type=int, default=10,
                help="items per grounded call. 30 truncated the JSON reply and "
                     "silently lost ~2/3 of each batch; 10 answers cleanly.")
    ap.add_argument("--max-tries", type=int, default=2,
                help="give up on an item after this many failed lookups")
    ap.add_argument("--max-batches", type=int, default=999)
    ap.add_argument("--as-of", default="2026-08-06", help="'last year' is measured back from here")
    args = ap.parse_args()

    tmp = os.path.join(tempfile.mkdtemp(), "crm.sqlite")
    shutil.copy(args.db, tmp)
    os.environ["AVANTI_DATASTORE"] = "sqlite"
    os.environ["AVANTI_SQLITE_PATH"] = tmp

    import webdb
    import email_common
    import constants
    import mailchimp_api as mc

    y, m, d = (int(x) for x in args.as_of.split("-"))
    cutoff = f"{y - 1:04d}-{m:02d}-{d:02d}"

    key = mc._load_key()
    in_mc = {(x.get("email_address") or "").strip().lower()
             for x in mc.iter_members(mc.MASTER_AUDIENCE, key=key,
                                      fields="members.email_address,total_items")}
    print(f"Master audience: {len(in_mc)} addresses")

    # ---- CRM domain → organisation, learned from the CRM's own filled rows --------
    dom_org: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    for c in webdb.rows("contacts"):
        org = (c.get("organisation") or "").strip()
        em = (c.get("primary_email") or "").strip().lower()
        if org and "@" in em:
            dom_org[em.split("@")[-1]][org] += 1
    for a in webdb.rows("accounts"):
        dm = (a.get("domain") or "").strip().lower()
        dm = dm.lstrip("@").replace("https://", "").replace("http://", "").replace("www.", "").split("/")[0]
        nm = (a.get("account_name") or "").strip()
        if dm and nm:
            dom_org[dm][nm] += 1
    crm_domains = {}
    for dm, ctr in dom_org.items():
        if dm in FREE_MAIL:
            continue
        # Drop domain-derived stems before voting, so one curated name beats five
        # copies of 'Justjobsnetwork'. If every candidate is a stem, keep none and let
        # the web pass name it properly.
        clean = {o: n for o, n in ctr.items() if not contact_hygiene.looks_mangled(o, f"x@{dm}")}
        pool = clean or {}
        if not pool:
            continue
        best = max(pool.values())
        # tie-break toward the fuller name ('The Example Foundation' over 'Example')
        crm_domains[dm] = sorted([o for o, n in pool.items() if n == best], key=len)[-1]
    print(f"CRM can name {len(crm_domains)} domains from its own data")

    # ---- interaction history: last real human touch per email --------------------
    last_touch: dict[str, tuple[str, str]] = {}      # email -> (date, kind)
    poc_mail: dict[str, str] = {}                    # email -> staff first name
    poc_rank: dict[str, tuple[int, str]] = {}        # email -> (was_sent, date)

    def touch(email: str, date: str, kind: str) -> None:
        e, dt = (email or "").strip().lower(), (date or "")[:10]
        if not e or not dt:
            return
        if e not in last_touch or dt > last_touch[e][0]:
            last_touch[e] = (dt, kind)

    staff_dom = ("@avantifellows.org", "@avantifellowsusa.org")
    # A message with a big external recipient list is a blast or an admin thread, not a
    # relationship. The CRM's mail contains a 270-recipient "Provident Fund" thread;
    # counting a CC on that as donor contact would flag most of the list as H and make
    # the column worthless. Personal threads are small.
    MAX_RECIPIENTS = 10
    for r in webdb.rows("emails"):
        ts = (r.get("ts") or "")[:10]
        if not ts:
            continue
        # Count only the counterparty, never our own staff addresses, so an internal
        # thread about someone does not read as an interaction WITH them.
        ext = {e for e in addrs(r.get("to_recipients"), r.get("cc_recipients"),
                                r.get("sender")) if not e.endswith(staff_dom)}
        if len(ext) > MAX_RECIPIENTS:
            continue
        for e in ext:
            touch(e, ts, "email")
        # Who owns the relationship: the Avanti person on the thread. Mail we SENT is
        # much stronger evidence of ownership than mail that merely landed in an inbox,
        # so a sent message always outranks a received one regardless of date.
        who = mailbox_to_first_name(r.get("viewing_user") or "")
        if who:
            rank = (1 if str(r.get("is_sent") or "") == "1" else 0, ts)
            for e in ext:
                if rank > poc_rank.get(e, (-1, "")):
                    poc_rank[e] = rank
                    poc_mail[e] = who

    non = set(getattr(constants, "NON_DONATION_TAGS", ()))
    donor_emails, donor_entity = set(), {}
    for dn in webdb.rows("donations"):
        if (dn.get("tag_type") or "") in non:
            continue
        try:
            amt = float(dn.get("amount") or 0)
        except (TypeError, ValueError):
            amt = 0.0
        if amt <= 0:
            continue
        em = (dn.get("donor_email") or "").strip().lower()
        if em:
            donor_emails.add(em)
            donor_entity.setdefault(em, (dn.get("entity") or "").strip())
            touch(em, dn.get("date") or "", "donation")

    ev_year = {e["event_id"]: (e.get("year") or "") for e in webdb.rows("events")}
    cid_email = {c["contact_id"]: (c.get("primary_email") or "").strip().lower()
                 for c in webdb.rows("contacts")}
    attended = set()
    for a in webdb.rows("event_attendance"):
        em = cid_email.get(a.get("contact_id") or "")
        if not em:
            continue
        attended.add(em)
        yr = ev_year.get(a.get("event_id") or "", "")
        if re.fullmatch(r"\d{4}", yr or ""):
            touch(em, f"{yr}-06-30", "event")     # events carry a year, not a date
    print(f"interaction history covers {len(last_touch)} addresses")

    # ---- build rows ---------------------------------------------------------------
    accounts = {a["account_id"]: a for a in webdb.rows("accounts")}
    by_name = {(a.get("account_name") or "").strip(): a for a in webdb.rows("accounts")}
    initials2first = {(t.get("initials") or "").upper(): (t.get("name") or "").split()[0]
                      for t in webdb.rows("team")
                      if (t.get("initials") or "").strip() and (t.get("name") or "").strip()}
    kinds = webdb.contact_kinds()
    staff_emails = {(t.get("email") or "").strip().lower() for t in webdb.rows("team")
                    if (t.get("email") or "").strip()}

    tags_crm: dict[str, set[str]] = {}
    for r in webdb.rows("contact_lists"):
        if (r.get("list_name") or "") in ALLOWED_TAGS and (r.get("source") or "") != "removed":
            tags_crm.setdefault(r["contact_id"], set()).add(r["list_name"])

    def region(country: str, entity: str) -> str:
        if country == "India":
            return "India"
        if country == "United States":
            return "USA"
        if country in EUROPE:
            return "Europe"
        if country:
            return "Global"
        if entity == "AF USA":
            return "USA"
        if entity == "AF India":
            return "India"
        return ""

    rows = []
    dropped: collections.Counter = collections.Counter()
    for c in webdb.rows("contacts"):
        email = (c.get("primary_email") or "").strip()
        el = email.lower()
        if str(c.get("archived") or "") == "1" or not email_common.mailable_email(email):
            continue
        if kinds.get(c["contact_id"]) == "imported":
            continue
        if (c.get("mail_status") or "") in ("unsubscribed", "cleaned"):
            continue
        if el in in_mc or el in staff_emails or el.endswith(staff_dom):
            continue
        if el.split("@")[0] in {"test", "testing", "dummy", "example"} or el.endswith("@avanti.org"):
            continue
        # Role and machine addresses are not people — drop them rather than mail
        # "Dear Hr". A corrected TLD typo stays in, under its fixed address.
        email, eflag = email_verdict(email)
        el = email.lower()
        if eflag and eflag != "tld-typo-fixed":
            dropped[eflag] += 1
            continue
        if el in in_mc:            # re-check: the typo fix may match an existing member
            dropped["already_in_mc_after_typo_fix"] += 1
            continue

        acc = accounts.get(c.get("account") or "") or by_name.get((c.get("account") or "").strip())
        atype = ((acc or {}).get("type") or "").strip()
        first, middle, last, nflag = contact_hygiene.split_for_mailchimp(
            c.get("full_name") or "")
        loc = [p.strip() for p in (c.get("location") or "").split(",") if p.strip()]
        if not loc:
            loc = [p.strip() for p in ((acc or {}).get("location") or "").split(",") if p.strip()]
        city = loc[0] if loc else ""
        country = resolve_country(loc[-1]) if len(loc) > 1 else ""

        org, org_src, org_ev = (c.get("organisation") or "").strip(), "", ""
        if org and contact_hygiene.looks_mangled(org, el):
            org = ""            # domain stem, not a name — let a lookup do better
        if org:
            org_src = "crm-contact"
        elif atype == "Individual":
            org, org_src = "Individual", "crm-account-type"
        else:
            dm = el.split("@")[-1]
            if dm in crm_domains:
                org, org_src = crm_domains[dm], "crm-domain"

        orgpoc = ("Individual Donor" if atype == "Individual"
                  else "Organization POC" if (acc is not None and atype) else "")
        raw_poc = ((acc or {}).get("fr_poc") or c.get("owner") or "").strip()
        poc = "" if (not raw_poc or "/" in raw_poc) else initials2first.get(raw_poc.upper(), raw_poc)
        poc_src = "crm" if poc else ""
        if not poc and poc_mail.get(el):
            poc, poc_src = poc_mail[el], "mail-history"

        tg = sorted(tags_crm.get(c["contact_id"], set()))
        tag_src = "crm-mailchimp" if tg else ""
        if not tg:
            reg = region(country, donor_entity.get(el, ""))
            if el in donor_emails and reg:
                tg, tag_src = [f"Donors {reg}"], "inferred-donation"
            elif acc is not None and reg:
                tg, tag_src = [f"Prospects {reg}"], "inferred-account"
            else:
                tg, tag_src = [FALLBACK_TAG], "fallback"

        touched = last_touch.get(el)
        rows.append({
            "Email Address": email, "First Name": first, "Middle Name": middle,
            "Last Name": last, "Organization": org, "City": city, "Country": country,
            "Avanti Fellows POC": poc, "Nick Name": "",
            "Organization POC/Individual Donor": orgpoc,
            "TAGS": ",".join(f'"{t}"' for t in tg),
            "Priority": "H" if (touched and touched[0] >= cutoff) else "",
            "Last Interaction": touched[0] if touched else "",
            "Interaction": touched[1] if touched else "",
            "Email Flag": eflag, "Name Flag": nflag,
            "Organization Source": org_src, "POC Source": poc_src,
            "Tags Source": tag_src, "Org Evidence": org_ev,
            "Missing": "",
        })
    print(f"candidate rows: {len(rows)}")
    for k, n in dropped.most_common():
        print(f"  dropped {n:5d}  {k}")

    # ---- pass B/C: grounded web lookups -----------------------------------------
    cache = load_cache(args.cache)
    need_dom = sorted({r["Email Address"].lower().split("@")[-1] for r in rows
                       if not r["Organization"]
                       and r["Email Address"].lower().split("@")[-1] not in FREE_MAIL})
    need_dom = [d for d in need_dom if d not in cache["domains"]
                and cache["misses"].get(d, 0) < args.max_tries]
    print(f"domains needing a web lookup: {len(need_dom)}")
    if args.web and need_dom:
        for i in range(0, min(len(need_dom), args.batch * args.max_batches), args.batch):
            batch = need_dom[i:i + args.batch]
            try:
                got = ask_domains(batch)
            except Exception as e:  # noqa: BLE001
                print(f"  domain batch {i // args.batch} FAILED: {str(e)[:160]}")
                continue
            for dm in batch:
                if got.get(dm):
                    cache["domains"][dm] = got[dm]
                else:
                    cache["misses"][dm] = cache["misses"].get(dm, 0) + 1
            save_cache(args.cache, cache)
            print(f"  domains {i + len(batch)}/{min(len(need_dom), args.batch * args.max_batches)}"
                  f" — named {sum(1 for d in batch if got.get(d))}/{len(batch)}")

    need_ppl = [(f"{r['First Name']} {r['Last Name']}".strip(), r["Email Address"].lower())
                for r in rows if not r["Organization"]
                and r["Email Address"].lower().split("@")[-1] in FREE_MAIL]
    need_ppl = [p for p in need_ppl if p[1] not in cache["people"]
                and cache["misses"].get(p[1], 0) < args.max_tries]
    print(f"free-mail people needing a web lookup: {len(need_ppl)}")
    if args.web_people and need_ppl:
        for i in range(0, min(len(need_ppl), args.batch * args.max_batches), args.batch):
            batch = need_ppl[i:i + args.batch]
            try:
                got = ask_people(batch)
            except Exception as e:  # noqa: BLE001
                print(f"  people batch {i // args.batch} FAILED: {str(e)[:160]}")
                continue
            for _, em in batch:
                if got.get(em):
                    cache["people"][em] = got[em]
                else:
                    cache["misses"][em] = cache["misses"].get(em, 0) + 1
            save_cache(args.cache, cache)
            print(f"  people {i + len(batch)}/{min(len(need_ppl), args.batch * args.max_batches)}"
                  f" — named {sum(1 for _, e in batch if got.get(e))}/{len(batch)}")

    for r in rows:
        el = r["Email Address"].lower()
        person = cache["people"].get(el)
        hit = person or cache["domains"].get(el.split("@")[-1])
        if not r["Organization"] and hit and hit.get("org"):
            r["Organization"] = hit["org"]
            r["Organization Source"] = "web-person" if person else "web-domain"
            r["Org Evidence"] = hit.get("evidence", "")
        # City/country only ever come from a per-person lookup — an organisation's HQ
        # is not where its employee lives, so domain answers must never fill these.
        if person:
            city = (person.get("city") or "").split(",")[0].strip()
            if city and city.lower() == (person.get("country") or "").lower():
                city = ""          # 'city: United States' is not a city
            if not r["City"] and city:
                r["City"] = city
            if not r["Country"] and person.get("country"):
                r["Country"] = person["country"]

    # 'Organization POC' vs 'Individual Donor' is just which of the two a contact is,
    # and a known Organization already settles it. Deriving it from account type alone
    # left 2,357 rows blank purely because the contact had no account record.
    for r in rows:
        if r["Organization POC/Individual Donor"] or not r["Organization"]:
            continue
        r["Organization POC/Individual Donor"] = (
            "Individual Donor" if r["Organization"].strip().lower() == "individual"
            else "Organization POC")

    # A per-person web guess is NOT a filled field. Spot-checking these produced
    # a free-mail address with one surname -> another family's foundation, and a
    # free-mail address with a surname -> "<Surname> Family Foundation" — surnames pattern-matched into plausible-looking
    # employers. Domain answers are near-deterministic and stay trusted; person answers
    # are a suggestion for comms to confirm, so they never satisfy the ready gate.
    for r in rows:
        miss = [f for f in REQUIRED if not r[f].strip()]
        if r["Organization Source"] == "web-person" and not args.trust_web_person:
            miss.append("Organization (web guess — verify)")
        r["Missing"] = "; ".join(miss)

    ready = [r for r in rows if not r["Missing"]]
    print(f"\nREADY (all 9 fields)  {len(ready)} / {len(rows)}")
    print(f"  of those, Priority H  {sum(1 for r in ready if r['Priority'] == 'H')}")
    print(f"Priority H overall     {sum(1 for r in rows if r['Priority'] == 'H')}")
    print("\nOrganization filled by:")
    for k, n in collections.Counter(r["Organization Source"] or "(still blank)"
                                   for r in rows).most_common():
        print(f"  {n:6d}  {k}")
    print("\nName/email cleaning:")
    for k, n in collections.Counter(
            r["Name Flag"] for r in rows if r["Name Flag"]).most_common():
        print(f"  {n:6d}  name: {k}")
    for k, n in collections.Counter(
            r["Email Flag"] for r in rows if r["Email Flag"]).most_common():
        print(f"  {n:6d}  email: {k}")
    print("\nPOC filled by:")
    for k, n in collections.Counter(r["POC Source"] or "(still blank)"
                                    for r in rows).most_common():
        print(f"  {n:6d}  {k}")
    print("\nTags assigned by:")
    for k, n in collections.Counter(r["Tags Source"] for r in rows).most_common():
        print(f"  {n:6d}  {k}")
    print("\nStill blocking:")
    gaps: collections.Counter = collections.Counter()
    for r in rows:
        for f in (r["Missing"].split("; ") if r["Missing"] else []):
            gaps[f] += 1
    for f, n in gaps.most_common():
        print(f"  {n:6d}  {f}")

    with open(args.out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER + EXTRA)
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["Missing"] != "", r["Priority"] != "H",
                                                r["Email Address"])))
    print(f"\n→ {args.out}  ({len(rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
