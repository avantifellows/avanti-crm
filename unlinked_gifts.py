"""Gifts not linked to a grant, for finance (grant redesign PR 6).

A grant's Received (grant_money.py) adds up the gifts linked to it (donations.grant_id). On
21 Dec 2026 only 40 of 82 committed grants had a linked gift, so Received reads low until the
rest are linked. This lists the gifts that could close that gap: money in the bank (account_gifts
counts it) from an account holding a committed grant of the same entity, dated inside that
grant's term, and linked to no grant. Each row names the grants it could pay, and the page links
one with donation_grants.setDonationGrant, the one write path for a gift's grant.

A gift that is the account's own giving and not a grant's payment stays unlinked on purpose:
the list is a worklist, not a rule that every gift belongs to a grant.
"""
from __future__ import annotations

import webdb


def _live(g: dict) -> bool:
    return not str(g.get("archived") or "").strip()


def _in_term(dt: str, g: dict) -> bool:
    start = str(g.get("start_date") or "")[:10]
    end = str(g.get("end_date") or "")[:10]
    return bool(dt) and (not start or dt >= start) and (not end or dt <= end)


def rows(donations: list | None = None, grants: list | None = None) -> dict:
    import account_gifts
    import grant_funnel
    f = grant_funnel.funnel()
    grants = [g for g in (grants if grants is not None else webdb.rows("grants"))
              if _live(g) and grant_funnel.bucket(g.get("status"), f) == "committed"]
    donations = donations if donations is not None else webdb.rows("donations")
    name2id = {a["account_name"]: a["account_id"] for a in webdb.rows("accounts") if a.get("account_name")}
    by_acct: dict = {}
    for g in grants:
        aid = name2id.get(g.get("account") or "")
        if aid:
            by_acct.setdefault(aid, []).append(g)
    linked = {d.get("grant_id") for d in donations if d.get("grant_id")}
    out = []
    for d in donations:
        if (d.get("grant_id") or "").strip() or not account_gifts.counts(d):
            continue
        dt = str(d.get("date") or "")[:10]
        ent = d.get("entity") or ""
        fits = [g for g in by_acct.get(d.get("account_id") or "", [])
                if (g.get("entity") or "AF India") == ent and _in_term(dt, g)]
        if not fits:
            continue
        out.append({"donation_id": d["donation_id"], "date": dt, "account_id": d.get("account_id") or "",
                    "account_name": d.get("account_name") or "", "entity": ent,
                    "amount": float(d.get("amount") or 0), "currency": (d.get("currency") or "").upper(),
                    "via": d.get("platform") or d.get("payment_method") or "",
                    "has_receipt": bool(d.get("receipt_link")),
                    "grants": [{"grant_id": g["grant_id"], "grant_name": g.get("grant_name") or "",
                                "grant_code": g.get("grant_code") or ""} for g in fits]})
    out.sort(key=lambda r: r["date"], reverse=True)
    with_gift = sum(1 for g in grants if g["grant_id"] in linked)
    return {"rows": out, "committed_grants": len(grants), "with_linked_gift": with_gift}


def listUnlinkedGifts(user):
    """Gifts in the bank from an account with a committed grant, dated inside that grant's term,
    and linked to no grant: {rows: [{donation_id, date, account_name, entity, amount, currency,
    via, has_receipt, grants: [{grant_id, grant_name, grant_code}]}], committed_grants,
    with_linked_gift}. Read-only; link a row with setDonationGrant."""
    return rows()
