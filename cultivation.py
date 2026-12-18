"""Cultivation fields on an account: Priority reason, Introduced by, Funder interests.

The Giving page reads them (with the rest of each account's history) through
giving_history.getGivingHistory; this module owns the fields and their one write path.
Below, the design note for the open-ask columns they feed:

Both tiles are one row per ACCOUNT (an account with three asks is one relationship being worked,
not three), and neither owes paperwork yet, so the Committed columns (documents missing, reports
overdue) say nothing there. What matters is who owns it, what happens next, when we last heard
from them, how long it has sat, who decides, and what the account has given us before. Most of
the answers already live in the CRM; `giving_history.getGivingHistory` gathers them in one read:

  accounts  {account_id: {...}} for every account with a live Pipeline or Cultivation grant or an
            open individual target gift:
    next step       the soonest open task on the account (any of its grants included)
    last heard      the later of the last email FROM the funder (activity, direction 'in') and
                    the last meeting held (grant_meetings). An email we sent with no reply does
                    not count, which is what accounts.last_contact_on counts.
    decision maker  the contact tagged Decision maker (account_people), else the Grant Lead
    given           what the account has given, per entity, across all its grants and gifts:
                    account_gifts.counts decides what counts (pending money and non-donation
                    tags are out), fx converts each gift into the entity's currency
    priority, priority reason, introduced by, funder interests   account fields
  grants    {grant_id: {stage_since, in_stage_days}}: days since the grant's status last changed
            (changelog; the log starts in June 2026, so an older ask counts from its first
            logged change, or from its creation date)

The last three account fields are new columns (webdb._COLUMN_MIGRATIONS), edited with
`setAccountCultivation`. Priority reason is a fixed list; the other two are free text.
"""
from __future__ import annotations

from datetime import date

import webdb

PRIORITY_REASONS = ("Size of potential gift", "Strong fit", "Warm intro", "Timing",
                    "Low fit", "Unresponsive", "Small ticket")
FREE_TEXT = ("introduced_by", "funder_interests")
FIELDS = ("priority_reason",) + FREE_TEXT


def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can edit an account")


def setAccountCultivation(user, account_id, field, value=""):
    """Set one cultivation field on an account: a targeted update, never a partial saveRecord
    (which would blank the account's other fields)."""
    _editor(user)
    if field not in FIELDS:
        raise ValueError(f"{field!r} is not a cultivation field (use one of: {', '.join(FIELDS)})")
    v = (value or "").strip()
    if field == "priority_reason" and v and v not in PRIORITY_REASONS:
        raise ValueError(f"invalid priority reason {value!r} (use one of: {', '.join(PRIORITY_REASONS)}, or blank)")
    row = webdb.one("accounts", "account_id", account_id)
    if not row:
        raise ValueError("account not found")
    old = row.get(field) or ""
    if old != v:
        webdb.update_fields("accounts", "account_id", account_id, {field: v})
        webdb.log_change("accounts", account_id, "edit", user, [{"field": field, "old": old, "new": v}])
    return {"ok": True, field: v}


def getAccountContactsBrief(user, account_id):
    """The contacts on one account ({contact_id, name, title}, by name) and who is tagged Decision
    maker: what the Giving sheet's Decision maker cell offers when clicked."""
    import account_people
    import server
    a = webdb.one("accounts", "account_id", account_id)
    if not a:
        raise ValueError("account not found")
    name = a.get("account_name") or ""
    out = [{"contact_id": c.get("contact_id"), "name": c.get("full_name") or "", "title": c.get("job_title") or ""}
           for c in server._rows("contacts")
           if name in server._acct_names(c) and not str(c.get("archived") or "").strip() and c.get("full_name")]
    out.sort(key=lambda c: c["name"].lower())
    dm = [p["contact_id"] for p in account_people.for_account(account_id) if p.get("role") == "decision_maker"]
    return {"contacts": out, "decision_makers": dm}


def setDecisionMaker(user, account_id, contact_id=""):
    """Make one contact the account's Decision maker (account_people), taking the tag off whoever
    held it; "" clears it. The same tag the account page's Who to talk to sets."""
    import account_people
    _editor(user)
    if not webdb.one("accounts", "account_id", account_id):
        raise ValueError("account not found")
    if contact_id and not webdb.one("contacts", "contact_id", contact_id):
        raise ValueError("contact not found")
    webdb.ensure_schema()
    ch: list = []
    with webdb._conn() as c:
        held = [r[0] for r in c.execute("SELECT contact_id FROM account_people WHERE account_id=? AND role='decision_maker'",
                                        (account_id,)).fetchall()] if account_people._table(c) else []
        for old in held:
            if old != contact_id:
                ch += account_people.apply(c, user, account_id, old, "decision_maker", on=False)
        if contact_id and contact_id not in held:
            ch += account_people.apply(c, user, account_id, contact_id, "decision_maker", on=True)
    if ch:
        webdb.log_change("accounts", account_id, "edit", user, ch)
    return {"ok": True, "people": account_people.for_account(account_id)}
