"""Contact picker search: the "Assign existing contact" dialog (account page) and the
"Add contact to institution" dialog ask this as the user types.

Both dialogs used to call `listContacts`, the Contacts page's RPC, which joins every
contact to donations, giving, events, tasks, champions and mailing lists. On prod that
is ~2.2 s and 3.7 MB for 5,031 contacts, and the dialogs sat empty until it arrived,
only to show a name, an organisation and an email. This reads those few columns
straight from SQLite and returns the first page of matches, so a dialog fills as
soon as it opens and each keystroke is a small, fast request.

Read-only, editor-only (not in server._READ_OK): only editors can assign a contact. The
connector may call it (agent_rpc.ALLOW_READS).
"""
from __future__ import annotations

import webdb

LIMIT = 60

_SQL = ('SELECT contact_id, full_name, organisation, primary_email, account, job_title FROM contacts '
        "WHERE IFNULL(archived, '') = ''")


def _accounts(v) -> list[str]:
    """`contacts.account` is a comma-separated list (one contact, several accounts)."""
    return [s.strip() for s in str(v or "").split(",") if s.strip()]


def pickContacts(user, q="", accountName="", limit=LIMIT):
    """Live contacts matching every word of `q` in name, organisation, email or account,
    leaving out anyone already on `accountName`. Unassigned contacts first, then by name.
    Returns {"rows": [{id, name, org, email, account, role}], "total": n} — `total` counts every
    match, so the dialog can say how many more a sharper search would reveal."""
    words = str(q or "").lower().split()
    acct = str(accountName or "").strip()
    try:
        limit = max(1, min(int(limit or LIMIT), 200))
    except (TypeError, ValueError):
        limit = LIMIT
    with webdb._conn() as c:
        found = c.execute(_SQL).fetchall()
    hits = []
    for cid, name, org, email, account, role in found:
        names = _accounts(account)
        if acct and acct in names:
            continue
        if words:
            hay = f"{name or ''} {org or ''} {email or ''} {account or ''}".lower()
            if not all(w in hay for w in words):
                continue
        hits.append((bool(names), (name or "").lower(), cid, name or "", org or "", email or "", account or "", role or ""))
    hits.sort(key=lambda h: (h[0], h[1]))
    return {"rows": [{"id": h[2], "name": h[3], "org": h[4], "email": h[5], "account": h[6], "role": h[7]}
                     for h in hits[:limit]],
            "total": len(hits)}
