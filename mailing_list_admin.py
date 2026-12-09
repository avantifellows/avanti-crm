"""Create a CRM-only mailing list (Nov 2026).

Until now the list catalog (`mailing_lists`) only grew from the Mailchimp import, so there was no
way to keep a list of "who we messaged in this round" without first inventing a Mailchimp tag.
A thank-you round (Diwali 2026) needed exactly that: one list of everyone messaged, one of the
people deliberately left out, so the next round starts from the CRM instead of a spreadsheet.

A list made here has `membership_kind='crm'` and no Mailchimp tag or audience, so the nightly
two-way sync (`mailchimp_api._sync_list_tags`, which only touches `membership_kind='tag'`) never
pushes it. Membership is managed with the existing `setContactList` / `bulkSetContactList`.
"""
from __future__ import annotations

import webdb

FAMILY = "Outreach"          # shown as its own group on the Mailing Lists page
_MAX_NAME = 80


def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can create a list")


def createMailingList(user, list_name, label=""):
    """Add a CRM-only list to the catalog. Refuses a blank, over-long or already-used name."""
    _editor(user)
    name = " ".join(str(list_name or "").split())
    if not name:
        raise ValueError("List name is required")
    if len(name) > _MAX_NAME:
        raise ValueError(f"List name is longer than {_MAX_NAME} characters")
    rows = webdb.rows("mailing_lists")
    if any((r.get("list_name") or "").lower() == name.lower() for r in rows):
        raise ValueError(f"A list called {name!r} already exists")
    order = max([int(r.get("sort_order") or 0) for r in rows] or [0]) + 1
    webdb.insert("mailing_lists", {
        "list_name": name, "label": (str(label or "").strip() or name), "family": FAMILY,
        "mc_audience_id": "", "mc_tag": "", "membership_kind": "crm",
        "active": "1", "sort_order": order, "created_by": user, "created_at": webdb.now_iso(),
    })
    webdb.log_change("mailing_lists", name, "create", user,
                     [{"field": "list_name", "old": "", "new": name}])
    import server
    server._snapshot_mailing()
    return {"ok": True, "list_name": name}
