#!/usr/bin/env python3
"""Which CRM contacts are NOT in the Mailchimp Master audience, and which of those
carry every field comms requires before an import.

Follows the manual process in the "Mailchimp Master Sheet" (Google Sheet, tabs 04/05):
a contact is imported only when ALL required fields are filled; anything short goes to
a pending tab instead. This writes the same split as two CSVs in the sheet's own column
order (tab '01. Subscribed', A→K), so the output can be pasted straight in.

Required for READY (per the comms team): Email, First Name, Last Name, Organization, City,
Country, Avanti Fellows POC, Organization POC/Individual Donor, TAGS.
Optional: Middle Name, Nick Name.

Field mapping (CRM → sheet):
  Email/First/Middle/Last  contacts.primary_email, contacts.full_name (split)
  Organization             contacts.organisation; else "Individual" ONLY when the
                           linked account type is 'Individual' — a positive assertion
                           that they are an individual donor, never a guess to paper
                           over a missing employer.
  City / Country           contacts.location ("City, Country"), account as fallback
  Avanti Fellows POC       account.fr_poc → contacts.owner, initials resolved to a
                           first name via the team table (CRM stores 'DS', Mailchimp
                           stores the first name)
  Org POC/Individual Donor "Organization POC" when the contact sits on an org account,
                           "Individual Donor" when the account type is 'Individual'
  TAGS                     contact_lists membership, restricted to the FR + Comms tag
                           vocabulary, rendered '"Tag A","Tag B"'

Usage:
    ./venv/bin/python scripts/mailchimp_import_candidates.py [--db data/local/crm.sqlite]
"""
from __future__ import annotations

import argparse
import csv
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The only tags comms allows on the Master audience. 'All Contacts' and
# 'CRM Import Jul 2026' are operational bookkeeping and deliberately excluded.
FR_TAGS = [
    "Donors USA", "Donors India", "Govt Officials", "Prospects USA", "Prospects India",
    "Prospects Global", "Peers USA", "Peers India", "Peers Global", "Prospects Europe",
    "Donors Europe", "Donors Global", "Alumni", "USA Board Member", "India Board Member",
    "Not Tagged",
]
COMMS_TAGS = [
    "Podcast Season 1 Guest", "Avanti Fellows Staff", "US Visit October 2024 Attendees",
    "US Visit October 2025 Attendees", "Podcast Season 2 Guest", "Website Entry",
]
ALLOWED_TAGS = set(FR_TAGS) | set(COMMS_TAGS)

# Sheet tab '01. Subscribed', columns A→K. Order is load-bearing — do not reshuffle.
HEADER = ["Email Address", "First Name", "Middle Name", "Last Name", "Organization",
          "City", "Country", "Avanti Fellows POC", "Nick Name",
          "Organization POC/Individual Donor", "TAGS"]
REQUIRED = ["Email Address", "First Name", "Last Name", "Organization", "City",
            "Country", "Avanti Fellows POC", "Organization POC/Individual Donor", "TAGS"]


# CRM `location` is free text and usually "City, State" for India and the US
# ("Mumbai, MH", "Bay Area, CA") — taking the last comma-part as Country would put a
# state into Mailchimp's Country column. Resolve the tail to a real country instead.
_IN_STATES = {
    "mh", "maharashtra", "ka", "karnataka", "dl", "delhi", "new delhi", "tn",
    "tamil nadu", "up", "uttar pradesh", "wb", "west bengal", "gj", "gujarat", "rj",
    "rajasthan", "hr", "haryana", "pb", "punjab", "tg", "telangana", "ap",
    "andhra pradesh", "kl", "kerala", "mp", "madhya pradesh", "br", "bihar", "or",
    "odisha", "as", "assam", "jh", "jharkhand", "ch", "chandigarh", "uk",
    "uttarakhand", "goa", "hp", "himachal pradesh", "cg", "chhattisgarh",
}
_US_STATES = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il", "in",
    "ia", "ks", "ky", "la", "me", "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv",
    "nh", "nj", "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd", "tn",
    "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc", "california", "new york",
    "texas", "washington", "massachusetts", "illinois", "new jersey", "virginia",
    "georgia", "florida", "pennsylvania", "michigan", "ohio", "colorado", "arizona",
    "maryland", "connecticut", "minnesota", "north carolina", "oregon", "wisconsin",
}
# 'IN', 'OR', 'DE' etc. are valid in BOTH sets — resolve those by the country the rest
# of the record implies rather than guessing, so they stay blank and land in pending.
_AMBIGUOUS = _IN_STATES & _US_STATES
_COUNTRY_ALIASES = {
    "usa": "United States", "us": "United States", "u.s.": "United States",
    "u.s.a.": "United States", "united states": "United States",
    "united states of america": "United States", "america": "United States",
    "india": "India", "bharat": "India", "uk": "United Kingdom",
    "united kingdom": "United Kingdom", "england": "United Kingdom",
    "uae": "United Arab Emirates", "singapore": "Singapore", "canada": "Canada",
    "australia": "Australia", "germany": "Germany", "france": "France",
    "switzerland": "Switzerland", "netherlands": "Netherlands", "japan": "Japan",
    "hong kong": "Hong Kong", "kenya": "Kenya", "nigeria": "Nigeria",
    # geocoded province names that arrive in the country slot
    "north holland": "Netherlands", "south holland": "Netherlands",
    "new south wales": "Australia", "victoria": "Australia",
    "community of madrid": "Spain", "catalonia": "Spain", "ontario": "Canada",
    "british columbia": "Canada", "quebec": "Canada", "bavaria": "Germany",
    "zurich": "Switzerland", "geneva": "Switzerland",
}


def resolve_country(tail: str) -> str:
    """Last comma-part of a CRM location → a real country name, or '' if it is a
    state we cannot attribute (those rows go to pending rather than carry a guess)."""
    t = (tail or "").strip().lower().rstrip(".")
    if not t:
        return ""
    if t in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[t]
    if t in _AMBIGUOUS:
        return ""
    if t in _IN_STATES:
        return "India"
    if t in _US_STATES:
        return "United States"
    return tail.strip()          # already a country we don't have an alias for


def split_name(full: str) -> tuple[str, str, str]:
    """'Ana Maria De Souza' → ('Ana', 'Maria De', 'Souza'). First + last are what the
    required-field check looks at; the middle is whatever sits between them."""
    parts = (full or "").split()
    if not parts:
        return "", "", ""
    if len(parts) == 1:
        return parts[0], "", ""
    return parts[0], " ".join(parts[1:-1]), parts[-1]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="data/local/crm.sqlite")
    ap.add_argument("--out-dir", default=".")
    args = ap.parse_args()

    # Work on a COPY: importing webdb runs schema migrations, and those must never
    # touch the snapshot (or, worse, a real DB) as a side effect of a read-only report.
    tmp = os.path.join(tempfile.mkdtemp(), "crm.sqlite")
    shutil.copy(args.db, tmp)
    os.environ["AVANTI_DATASTORE"] = "sqlite"
    os.environ["AVANTI_SQLITE_PATH"] = tmp

    import webdb
    import email_common
    import mailchimp_api as mc

    key = mc._load_key()
    in_mc = {(m.get("email_address") or "").strip().lower()
             for m in mc.iter_members(mc.MASTER_AUDIENCE, key=key,
                                      fields="members.email_address,total_items")}
    print(f"Master audience currently holds {len(in_mc)} addresses")

    initials2first = {}
    for t in webdb.rows("team"):
        ini = (t.get("initials") or "").strip()
        nm = (t.get("name") or "").strip()
        if ini and nm:
            initials2first[ini.upper()] = nm.split()[0]

    accounts = {a["account_id"]: a for a in webdb.rows("accounts")}
    by_name = {(a.get("account_name") or "").strip(): a for a in webdb.rows("accounts")}

    tags: dict[str, set[str]] = {}
    for r in webdb.rows("contact_lists"):
        name = r.get("list_name") or ""
        if name in ALLOWED_TAGS and (r.get("source") or "") != "removed":
            tags.setdefault(r["contact_id"], set()).add(name)

    kinds = webdb.contact_kinds()

    def poc(c: dict, acc: dict | None) -> str:
        raw = ((acc or {}).get("fr_poc") or c.get("owner") or "").strip()
        if not raw or "/" in raw:      # 'AS/VG' is ambiguous — treat as unfilled
            return ""
        return initials2first.get(raw.upper(), raw)

    # Our own staff are not donors — an @avantifellows(usa).org address in a donor
    # audience is an import error, not a contact. Sourced from the team table so it
    # tracks joiners/leavers instead of a hardcoded list.
    staff_emails = {(t.get("email") or "").strip().lower() for t in webdb.rows("team")
                    if (t.get("email") or "").strip()}
    for t in webdb.rows("team"):
        for e in (t.get("other_emails") or "").replace(";", ",").split(","):
            if e.strip():
                staff_emails.add(e.strip().lower())

    def is_junk(email: str, name: str) -> bool:
        e, n = email.lower(), (name or "").strip().lower()
        return (e.split("@")[0] in {"test", "testing", "dummy", "example"}
                or e.endswith("@avanti.org")      # not a real Avanti domain
                or n.split()[:1] == ["test"])        # the word "test" alone or leading the name

    ready, pending = [], []
    stats = {"contacts": 0, "already_in_mc": 0, "imported_kind": 0,
             "unmailable": 0, "suppressed": 0, "archived": 0, "staff": 0, "junk": 0}

    for c in webdb.rows("contacts"):
        stats["contacts"] += 1
        email = (c.get("primary_email") or "").strip()
        if str(c.get("archived") or "") == "1":
            stats["archived"] += 1
            continue
        if not email_common.mailable_email(email):
            stats["unmailable"] += 1
            continue
        if kinds.get(c["contact_id"]) == "imported":
            stats["imported_kind"] += 1
            continue
        if (c.get("mail_status") or "") in ("unsubscribed", "cleaned"):
            stats["suppressed"] += 1
            continue
        if email.lower() in in_mc:
            stats["already_in_mc"] += 1
            continue
        # Match on the DOMAIN too, not just the team table: staff hold several address
        # forms (first@ on the India domain vs first_last@ on the AF USA one) and only
        # one is on the roster. crm@ / no-reply style senders are caught here as well.
        if (email.lower() in staff_emails
                or email.lower().endswith(("@avantifellows.org", "@avantifellowsusa.org"))):
            stats["staff"] += 1
            continue
        if is_junk(email, c.get("full_name") or ""):
            stats["junk"] += 1
            continue

        acc = accounts.get(c.get("account") or "") or by_name.get((c.get("account") or "").strip())
        atype = ((acc or {}).get("type") or "").strip()
        first, middle, last = split_name(c.get("full_name") or "")

        org = (c.get("organisation") or "").strip()
        if not org and atype == "Individual":
            org = "Individual"

        if atype == "Individual":
            orgpoc = "Individual Donor"
        elif acc is not None and atype:
            orgpoc = "Organization POC"
        else:
            orgpoc = ""

        loc = [p.strip() for p in (c.get("location") or "").split(",") if p.strip()]
        if not loc:
            loc = [p.strip() for p in ((acc or {}).get("location") or "").split(",") if p.strip()]
        city = loc[0] if loc else ""
        country = resolve_country(loc[-1]) if len(loc) > 1 else ""

        tg = sorted(tags.get(c["contact_id"], set()))
        row = {
            "Email Address": email, "First Name": first, "Middle Name": middle,
            "Last Name": last, "Organization": org, "City": city, "Country": country,
            "Avanti Fellows POC": poc(c, acc), "Nick Name": "",
            "Organization POC/Individual Donor": orgpoc,
            "TAGS": ",".join(f'"{t}"' for t in tg),
        }
        missing = [f for f in REQUIRED if not row[f].strip()]
        (ready if not missing else pending).append((row, missing))

    print("\nCRM contact funnel:")
    for k in ("contacts", "archived", "unmailable", "imported_kind", "suppressed",
              "already_in_mc", "staff", "junk"):
        print(f"  {k:16s} {stats[k]:6d}")
    print(f"  {'NOT in Mailchimp':16s} {len(ready) + len(pending):6d}")
    print(f"\n  READY (all 9 fields)  {len(ready):6d}")
    print(f"  PENDING DETAILS       {len(pending):6d}")

    # TAGS can never be auto-filled: every contact_lists row in the CRM has
    # source='mailchimp', i.e. tags only ever arrived BY being pulled from Mailchimp,
    # so a contact outside the audience has none by construction. Tagging is a comms
    # judgement call. Report readiness with and without it so the tag decision is
    # separated from genuine data gaps.
    no_tag_req = [f for f in REQUIRED if f != "TAGS"]
    tag_only = [r for r, miss in pending if miss == ["TAGS"]]
    print(f"  …of which need ONLY a tag  {len(tag_only):6d}"
          f"   (every other required field already filled)")
    almost = [r for r, miss in pending
              if set(miss) <= {"TAGS", "Avanti Fellows POC"}]
    print(f"  …need only tag and/or POC {len(almost):6d}")

    gaps: dict[str, int] = {}
    for _, miss in pending:
        for f in miss:
            gaps[f] = gaps.get(f, 0) + 1
    print("\nWhat blocks the pending rows:")
    for f, n in sorted(gaps.items(), key=lambda kv: -kv[1]):
        print(f"  {n:6d}  {f}")

    for label, rowset in (("ready", ready), ("pending", pending)):
        path = os.path.join(args.out_dir, f"mailchimp_import_{label}.csv")
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=HEADER + (["Missing"] if label == "pending" else []))
            w.writeheader()
            for row, miss in rowset:
                out = dict(row)
                if label == "pending":
                    out["Missing"] = "; ".join(miss)
                w.writerow(out)
        print(f"\n→ {path}  ({len(rowset)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
