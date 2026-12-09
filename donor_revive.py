"""A new gift brings its donor's archived account back (8 Dec 2026).

Why. A donor's giving page (/donor/<token>) refuses an archived account, and archived accounts
drop out of every list. Gifts still match to them: webdb.ensure_individual_accounts finds a
donor by email or name whether or not the account is archived. So a donor archived by a cleanup
who gives again gets a receipt whose "see all your giving" link says "This link is not valid or
has been revoked", and their gift sits on an account nobody sees. That happened to a board member's own
account on 8 Dec 2026: archived by the 11 Aug cleanup, four gifts since 27 Nov.

What it does. Any archived account with a gift (account_gifts.kind: a gift, a match, or one
still on its way, like a bank transfer clearing, whose provisional receipt links the page too)
dated on or after the day it was archived is unarchived, and the change is logged on the account
with the gift that triggered it. When the account was archived comes from the changelog; an
account with no recorded archive date is left alone, so old archives with old gifts stay put.
Merges delete the duplicate rather than archive it, so this never revives a merged-away account.

When. giving.py and giving_india.py call revive() with the rows each webhook wrote, so the
giving page works by the time the receipt email lands; the money chain runs it for everything
else (imports, hand tagging in Bank Recon).
"""
from __future__ import annotations

import webdb


def _archived_on(c, account_id: str) -> str:
    """The day (YYYY-MM-DD) this account was last archived, from the changelog, or ""."""
    r = c.execute("SELECT MAX(ts) FROM changelog WHERE table_name = 'accounts' AND row_id = ? "
                  "AND (field = 'archived' AND new = '1' OR action = 'archive')", (account_id,)).fetchone()
    return (r[0] or "")[:10] if r else ""


def revive(donation_ids=None) -> dict:
    """Unarchive the accounts these gifts (or, with None, any gift) belong to, when the gift is
    on or after the day the account was archived. Returns {"revived": [account_id, ...]}."""
    import account_gifts
    ids = list(dict.fromkeys(donation_ids)) if donation_ids is not None else None
    if ids is not None and not ids:
        return {"revived": []}
    sql = ("SELECT d.* FROM donations d JOIN accounts a ON a.account_id = d.account_id "
           "WHERE IFNULL(a.archived, '') = '1'")
    args: list = []
    if ids is not None:
        sql += f" AND d.donation_id IN ({','.join('?' * len(ids))})"
        args = ids
    revived: list[str] = []
    with webdb._conn() as c:
        gifts = [dict(r) for r in c.execute(sql, args).fetchall()]
        latest: dict[str, dict] = {}
        for d in gifts:
            if account_gifts.kind(d) and (d.get("date") or "") >= latest.get(d["account_id"], {}).get("date", ""):
                latest[d["account_id"]] = d
        for aid, d in sorted(latest.items()):
            since = _archived_on(c, aid)
            if not since or (d.get("date") or "") < since:
                continue
            c.execute("UPDATE accounts SET archived = '' WHERE account_id = ? AND archived = '1'", (aid,))
            revived.append(aid)
    for aid in revived:
        d = latest[aid]
        webdb.log_change("accounts", aid, "unarchive", "system",
                         [{"field": "archived", "old": "1", "new": ""}])
        webdb.log("accounts", aid, "unarchive",
                  f"new gift {d['donation_id']} on {d.get('date')} brought the account back", "system")
    return {"revived": revived}
