"""Keep the last-contact date of individual donors' contacts, from the emails the CRM already stores.

It opens no mailbox. Until Dec 2026 it searched staff inboxes over twelve months once a week; now it is
a nightly step that reads the `emails` rows the pull stored and matched to an account. Those rows are
deleted after about 90 days (cleanup.EMAIL_RETENTION_DAYS), and the date the pages show is worked out
from them (link_profiles.build_contact_activity), so without this the date would vanish with the mail.
The date only ever moves forward. No stored email proves nothing about earlier contact, so it never
marks anyone Inactive.

  python find_last_contact.py [--dry-run]
"""
from __future__ import annotations

import sys

import webdb


def _stored_dates() -> dict[str, str]:
    """{address: date of the newest stored donor email from or to it}"""
    from link_profiles import _addrs
    out: dict[str, str] = {}
    for e in webdb.rows("emails", "IFNULL(matched_account_ids,'') <> ''"):
        day = str(e.get("ts") or "")[:10]
        for a in _addrs(e.get("sender")) | _addrs(e.get("to_recipients")) | _addrs(e.get("cc_recipients")):
            if day > out.get(a, ""):
                out[a] = day
    return out


def run(dry_run: bool = False) -> dict:
    webdb.ensure_schema()
    dates = _stored_dates()
    individuals = {a["account_name"] for a in webdb.rows("accounts") if a.get("type") == "Individual"}
    stats = {"checked": 0, "updated": 0}
    for c in webdb.rows("contacts"):
        # Individuals only: a stored date also makes someone a "correspondent" (webdb.contact_kinds),
        # which decides who is pushed to Mailchimp.
        if not (c.get("account") in individuals or str(c.get("contact_id", "")).startswith("C-IND-")):
            continue
        stats["checked"] += 1
        day = dates.get((c.get("primary_email") or "").strip().lower(), "")
        if day > str(c.get("last_contact_on") or "")[:10]:
            stats["updated"] += 1
            if not dry_run:
                webdb.update_fields("contacts", "contact_id", c["contact_id"],
                                    {"last_contact_on": day, "comm_status": "Active"})
    return stats


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    print("[dry-run] result:" if dry else "result:", run(dry_run=dry))
