"""Fundraisers on the account pages (9 Dec 2026): which fundraiser a donor came through,
what an account organised, and what it matched.

Nothing is stored here. Every link is read from the tables the fundraiser pages already keep
(fundraisers.py): a gift made on a page has a `fundraiser_gifts` row naming its donation, and a
donation names its account. So a refund drops out, a new gift shows up, and a merged account
takes its gifts with it, with no tag to keep in step.

  for_account(acc_id, contact_ids)   the account page's "Fundraisers" tab, the "came in via"
                                     badge and the per-gift "via <page>" tag
  tag_rows(rows)                     the Accounts list: `fundraisers` (titles) on each row, for
                                     the "Came via fundraiser" filter

Three ways an account is tied to a page:
  gave       one of its donations is a gift on the page
  organised  the page's organiser (fundraisers.contact_id) is one of its contacts
  matched    it is the page's matcher (fundraisers.match_account_id)

"Raised for us" on the organiser's account is soft credit, like a workplace match on the
employer's page: the money is the givers', in their accounts' totals, and is never added to the
organiser's giving.

Rejected pages are left out: they never took a gift, and they are not the team's.
"""
from __future__ import annotations

import fundraisers as F
import webdb


def _pages() -> list[dict]:
    F.ensure_tables()
    with webdb._conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT * FROM fundraisers WHERE IFNULL(status,'') != 'rejected' ORDER BY created_at DESC").fetchall()]


def _page_info(f: dict) -> dict:
    return {"fundraiser_id": f["fundraiser_id"], "title": f.get("title") or f["fundraiser_id"],
            "status": f.get("status") or "", "home": f.get("home") or "", "ends_on": f.get("ends_on") or "",
            "organiser_name": f.get("organiser_name") or ""}


def _account_gifts(acc_id: str) -> list[dict]:
    """This account's gifts on any page, newest first, each with its page."""
    F.ensure_tables()
    with webdb._conn() as c:
        return [dict(r) for r in c.execute(
            "SELECT g.fundraiser_id, d.donation_id, d.date, d.amount, d.currency, d.tag_type, d.source, "
            "IFNULL(g.sub,'') AS sub FROM fundraiser_gifts g JOIN donations d ON d.donation_id = g.donation_id "
            "WHERE d.account_id = ? ORDER BY d.date DESC, d.donation_id DESC", (acc_id,)).fetchall()]


def _first_gift(acc_id: str) -> dict | None:
    """The account's earliest gift that counts (any channel), so "came in via" means the
    fundraiser was where the giving started, not just somewhere they gave."""
    import account_gifts
    with webdb._conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT donation_id, date, tag_type, source, platform, amount, currency, account_id "
            "FROM donations WHERE account_id = ? ORDER BY date, donation_id", (acc_id,)).fetchall()]
    for d in rows:
        if account_gifts.kind(d) == account_gifts.GIFT:
            return d
    return None


def for_account(acc_id: str, contact_ids=()) -> dict:
    """{gave, organised, matched, by_donation, came_via, count} for one account page."""
    acc_id = str(acc_id or "")
    cids = {c for c in (contact_ids or ()) if c}
    pages = {f["fundraiser_id"]: f for f in _pages()}

    gifts = [g for g in _account_gifts(acc_id) if g["fundraiser_id"] in pages]
    gave, by_donation = [], {}
    for g in gifts:
        f = pages[g["fundraiser_id"]]
        counts = F._counts(g) and F._in_time(f, g)
        gave.append({**_page_info(f), "donation_id": g["donation_id"], "date": str(g.get("date") or "")[:10],
                     "amount": float(g.get("amount") or 0), "currency": (g.get("currency") or "").upper(),
                     "monthly": bool(g.get("sub")), "counts": counts})
        by_donation[g["donation_id"]] = {"fundraiser_id": f["fundraiser_id"], "title": f.get("title") or ""}

    mine = [f for f in pages.values()
            if (f.get("contact_id") and f["contact_id"] in cids) or (f.get("match_account_id") or "") == acc_id]
    rows = F._gift_rows([f["fundraiser_id"] for f in mine])
    organised, matched = [], []
    for f in mine:
        t = F.totals(f, rows.get(f["fundraiser_id"], []))
        info = {**_page_info(f), "totals": t}
        if f.get("contact_id") and f["contact_id"] in cids:
            organised.append(info)
        if (f.get("match_account_id") or "") == acc_id:
            matched.append(info)

    came_via = None
    first = _first_gift(acc_id)
    if first and first["donation_id"] in by_donation:
        came_via = {**by_donation[first["donation_id"]], "date": str(first.get("date") or "")[:10]}

    n = len({x["fundraiser_id"] for x in gave + organised + matched})
    return {"gave": gave, "organised": organised, "matched": matched, "by_donation": by_donation,
            "came_via": came_via, "count": n}


def tag_rows(rows: list[dict]) -> list[dict]:
    """Add `fundraisers` (the titles of pages each account gave through) to Accounts-list rows.
    Rows are keyed on `id` (the account id). Returns the same list."""
    pages = {f["fundraiser_id"]: (f.get("title") or f["fundraiser_id"]) for f in _pages()}
    if not pages:
        return rows
    by_acct: dict = {}
    with webdb._conn() as c:
        for r in c.execute("SELECT DISTINCT d.account_id, g.fundraiser_id FROM fundraiser_gifts g "
                           "JOIN donations d ON d.donation_id = g.donation_id "
                           "WHERE IFNULL(d.account_id,'') != ''").fetchall():
            if r["fundraiser_id"] in pages:
                by_acct.setdefault(r["account_id"], []).append(pages[r["fundraiser_id"]])
    for row in rows:
        t = by_acct.get(row.get("id"))
        if t:
            row["fundraisers"] = sorted(t)
    return rows
