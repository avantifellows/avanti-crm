"""Tag unlinked contacts to accounts by exact email-domain match.

For every contact with no account_id whose email domain equals an account's
`domain`, set its account_id on the pipeline contacts table. Only fills blanks
— never overwrites an existing link. Generic mail domains and our own domains
are skipped. (The link is transient within a run: the canonical CRM owns
contact↔account links; this only helps the run's own matching/brief. New links
the team should keep surface as discoveries to promote in the web app.)
"""

from __future__ import annotations

import re

import pandas as pd

import datastore
import email_match

EMAIL = re.compile(r"[\w.%+\-]+@([\w.\-]+)")


def _s(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()
GENERIC = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "icloud.com",
           "avantifellows.org", "avantifellowsusa.org"}


def main():
    acc = datastore.read("accounts")
    dom2id = {}
    employers = email_match.employers(acc.to_dict("records"))   # their people may be donors themselves
    for _, a in acc.iterrows():
        d = str(a.get("domain") or "").strip().lower()
        if d and a["account_id"] not in employers:
            dom2id.setdefault(d, a["account_id"])

    con = datastore.read("contacts")
    linked = 0
    for i, r in con.iterrows():
        if _s(r.get("account_id")):
            continue
        m = EMAIL.search(_s(r.get("primary_email")).lower())
        if not m:
            continue
        d = m.group(1).lower()
        if d in GENERIC or d not in dom2id:
            continue
        con.at[i, "account_id"] = dom2id[d]
        linked += 1
    datastore.write(con, "contacts")
    print(f"[apply_contact_links] domain-linked {linked} contacts")


if __name__ == "__main__":
    main()
