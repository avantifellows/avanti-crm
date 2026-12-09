#!/usr/bin/env python3
"""Push the Mailchimp-import cleanup back into the CRM contacts table.

The import pass found four defects in contacts, all of them originating in the CRM
rather than in Mailchimp, so fixing the export alone would leave them to recur on every
future run:

  A. NAME NOISE     'Asha Rao37' — digits carried over from an email local part,
                    bare initials used as a surname, hash tokens in the name field.
  B. MANGLED ORG    contacts.organisation back-filled by title-casing the email domain:
                    'Justjobsnetwork', 'Povertyactionlab' (J-PAL), 'Uniglobetandv'.
                    Replaced with the resolved name only where we have a real one.
  C. TLD TYPO       '@gmail.co' — a truncated '@gmail.com', so the contact is currently
                    unreachable.
  D. NON-PERSON     Shared mailboxes, ESP/bulk senders, bounce and campaign addresses
                    (email_common.non_person_email). These are not people.

Writes with webdb.update_fields — a targeted per-column write. Deliberately NOT
saveRecord: saveRecord on edit is full-record, so a partial values dict blanks every
field it omits. Values written are always TEXT ('1', never int 1) because the CRM's flag
columns are TEXT and an int 0 there once hid 51 accounts.

Dry-run by default; --apply writes. Class D only archives with --archive-non-person,
since archiving hides a record and that is a judgement call, not a typo fix.

Run it where the DB lives:
    ./venv/bin/python scripts/clean_crm_contacts.py                      # local snapshot
    AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python scripts/clean_crm_contacts.py --apply
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import os

import contact_hygiene  # noqa: E402


def resolved_org_names(cache_path: str) -> dict:
    """domain → properly-cased organisation name, from the grounded-lookup cache the
    enrichment pass already paid for."""
    if not os.path.exists(cache_path):
        return {}
    with open(cache_path) as f:
        cache = json.load(f)
    return {d: v["org"] for d, v in cache.get("domains", {}).items() if v.get("org")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--archive-non-person", action="store_true",
                    help="also set archived='1' on class-D contacts")
    ap.add_argument("--cache", default="data/local/mailchimp_org_cache.json")
    ap.add_argument("--db-note", default="", help=argparse.SUPPRESS)
    ap.add_argument("--report", default="crm_contact_cleanup.csv")
    args = ap.parse_args()

    import webdb
    import email_common

    dom_org = resolved_org_names(args.cache)
    changes: list[dict] = []
    counts: collections.Counter = collections.Counter()

    for c in webdb.rows("contacts"):
        cid = c["contact_id"]
        email = (c.get("primary_email") or "").strip()
        full = (c.get("full_name") or "").strip()
        org = (c.get("organisation") or "").strip()
        el = email.lower()
        upd: dict = {}
        why = []

        # C. unambiguous TLD typo — do this first so later checks see the real domain

        fixed, was_fixed = contact_hygiene.fix_tld_typo(email)
        if was_fixed:
            upd["primary_email"] = fixed
            why.append("tld-typo")
            el = upd["primary_email"].lower()

        # A. name noise
        cleaned_full, reason = contact_hygiene.clean_full_name(full)
        if cleaned_full and cleaned_full != full:
            upd["full_name"] = cleaned_full
            why.append(f"name:{reason}")

        # B. organisation that is really the email domain stem
        if org and contact_hygiene.looks_mangled(org, el):
            better = dom_org.get(el.split("@")[-1], "")
            if better and better.lower() != org.lower():
                upd["organisation"] = better
                why.append("org-name")
            else:
                why.append("org-mangled-no-replacement")

        # D. not a person
        flag = email_common.non_person_email(el)
        if flag:
            why.append(f"non-person:{flag}")
            if args.archive_non_person and str(c.get("archived") or "") != "1":
                upd["archived"] = "1"     # TEXT, never int — flag columns are TEXT

        if not why:
            continue
        for w in why:
            counts[w.split(":")[0]] += 1
        changes.append({
            "contact_id": cid, "email": email,
            "new_email": upd.get("primary_email", ""),
            "full_name": full, "new_full_name": upd.get("full_name", ""),
            "organisation": org, "new_organisation": upd.get("organisation", ""),
            "archive": upd.get("archived", ""),
            "why": "; ".join(why), "_upd": upd,
        })

    print(f"contacts scanned: {len(webdb.rows('contacts'))}")
    print(f"contacts with a finding: {len(changes)}")
    for k, n in counts.most_common():
        print(f"  {n:6d}  {k}")
    writes = [c for c in changes if c["_upd"]]
    print(f"\ncontacts that would be WRITTEN: {len(writes)}")

    with open(args.report, "w", newline="") as f:
        cols = ["contact_id", "email", "new_email", "full_name", "new_full_name",
                "organisation", "new_organisation", "archive", "why"]
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        for c in changes:
            w.writerow({k: c[k] for k in cols})
    print(f"→ {args.report}")

    if not args.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0

    done = failed = 0
    for c in writes:
        try:
            webdb.update_fields("contacts", "contact_id", c["contact_id"], c["_upd"])
            done += 1
        except Exception as e:  # noqa: BLE001
            failed += 1
            if failed <= 5:
                print(f"  ERR {c['contact_id']}: {str(e)[:140]}")
    print(f"\nupdated {done}, failed {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
