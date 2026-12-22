"""A grant's money in one view: committed, received, pending and scheduled (grant redesign PR 6).

Akshay, Dec 2026: one view of committed, received (adding the 80G receipts), pending and
scheduled, and the payout schedule against the receipts in one table. Before this the grant page
had Budget by year and the disbursement schedule as two boxes, and nothing totalled what had come
in or what was still to come.

This module works out nothing that another module already owns. It reads:
  * the yearly amounts        grants.fyNN_amount / fyNN_carry, summed per year by
                              server._funds_available (the figure the Giving sheet shows)
  * the payout schedule       grant_disbursements.schedule (rows, statuses, scheduled total)
  * the gifts paid on it      donations.grant_id (donation_grants.py), what counts as money in
                              the bank from account_gifts.kind, currency conversion from fx
  * the receipt on each gift  gift_receipts.has_receipt (donations.receipt_link)

The four figures, all in the grant's currency:
  committed   what the funder has committed over the grant's whole term: every year's budgeted
              amount, plus a year's carry forward only when no earlier year holds a budgeted
              amount. A carry is last year's unspent money, already inside last year's amount, so
              adding it again would count it twice (14 of the 17 committed grants with an FY27
              carry also hold an FY26 amount, 21 Dec 2026). The other 3 hold money committed
              before the CRM's years begin, so their carry is the only record of it.
  received    gifts linked to the grant that are in the bank (gift or match; account_gifts),
              the 80G-receipted ones included, converted with fx. `approx` when any was.
              Gifts linked but still clearing are `on_way`, never in received.
  pending     committed minus received, never below 0. `overdue` is the part of it in scheduled
              payouts past their due date; `unscheduled` the part no payout covers.
  scheduled   the payouts in the schedule (grant_disbursements' scheduled_total). `no_payout` is what
              committed holds beyond them (a payout is missing), `over_scheduled` the reverse.

`by_year` lists each year's budgeted, carry and funds available. The current year's funds is the
number the Giving sheet shows for the grant (getPipeline row `amount`): tests hold the two
together.

`rows` interleaves payouts and gifts in date order (undated payouts last), so the schedule and
what came in read as one list.

Read-only. Money is written only by the RPCs that own it: grant_disbursements (payouts),
donation_grants.setDonationGrant (gift to grant), setInlineField (yearly amounts) and
receipt_link (a gift's receipt).
"""
from __future__ import annotations

from datetime import date

import webdb

YEARS = range(21, 33)          # the grants table's fy21_amount … fy32_amount


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _grant(grant) -> dict:
    if isinstance(grant, dict):
        return grant
    g = webdb.one("grants", "grant_id", str(grant or "").strip())
    if not g or str(g.get("archived") or "").strip():
        raise ValueError(f"grant {grant!r} not found")
    return g


def currency(g: dict) -> str:
    return (g.get("currency") or ("USD" if g.get("entity") == "AF USA" else "INR")).upper()


def current_year(g: dict, today: str | None = None) -> int:
    """The fyNN column of today for the grant's entity: AF India Apr–Mar, AF USA calendar year
    (grant_renewals.year_of, the rule getPipeline uses)."""
    import grant_renewals
    d = date.fromisoformat(today) if today else date.today()
    return grant_renewals.year_of(d, g.get("entity") or "AF India")


def by_year(g: dict) -> list[dict]:
    """[{year, budgeted, carry, funds}] for every year with money, oldest first. `funds` is
    server._funds_available, the one definition of a year's money."""
    import server
    out = []
    for y in YEARS:
        b, c = _num(g.get(f"fy{y}_amount")), _num(g.get(f"fy{y}_carry"))
        if b or c:
            out.append({"year": y, "budgeted": b, "carry": c, "funds": server._funds_available(g, y)})
    return out


def committed(g: dict) -> float:
    """The term's commitment: see the module doc for why a carry counts only before any
    budgeted year."""
    total, seen_budget = 0.0, False
    for y in YEARS:
        b, c = _num(g.get(f"fy{y}_amount")), _num(g.get(f"fy{y}_carry"))
        if c and not seen_budget:
            total += c
        if b:
            total += b
            seen_budget = True
    return round(total, 2)


def _gift_rows(g: dict) -> list[dict]:
    import account_gifts
    import fx
    import gift_receipts
    cur = currency(g)
    out = []
    for d in webdb.rows("donations", "grant_id=?", (g["grant_id"],)) if webdb.has_table("donations") else []:
        amt = _num(d.get("amount"))
        if amt <= 0:
            continue
        dcur = (d.get("currency") or cur).upper()
        k = account_gifts.kind(d)
        out.append({"kind": "gift", "donation_id": d["donation_id"], "date": str(d.get("date") or "")[:10],
                    "amount": amt, "currency": dcur, "value": round(fx.convert(amt, dcur, cur), 2),
                    "approx": dcur != cur, "state": "pending" if k == account_gifts.PENDING else "received",
                    "counts": k in (account_gifts.GIFT, account_gifts.MATCH),
                    "via": d.get("platform") or d.get("payment_method") or "",
                    "receipt_no": d.get("receipt_no") or "",
                    "has_receipt": gift_receipts.has_receipt(d), "has_link": bool(d.get("receipt_link"))})
    return sorted(out, key=lambda r: r["date"])


def view(grant, today: str | None = None, *, with_linkable: bool = True) -> dict:
    """Everything the money box draws, from one read of each source: summary, by_year, rows,
    and the gifts that could be linked (left out with with_linkable=False, for summary())."""
    import fx
    import grant_disbursements
    g = _grant(grant)
    cur = currency(g)
    today = today or date.today().isoformat()
    sched = grant_disbursements.schedule(g["grant_id"], today=today)
    gifts = _gift_rows(g)
    counted = [r for r in gifts if r["counts"]]
    received = round(sum(r["value"] for r in counted), 2)
    on_way = round(sum(r["value"] for r in gifts if r["state"] == "pending"), 2)
    com = committed(g)
    pending = round(max(com - received, 0.0), 2)
    gap = round(com - sched["scheduled_total"], 2)   # under one rupee or dollar is rounding
    overdue = open_sched = 0.0
    for p in sched["rows"]:
        left = max(fx.convert(_num(p["amount"]), p["currency"] or cur, cur) - _num(p["covered"]), 0.0)
        if p["status"] in ("due", "part", "upcoming"):
            open_sched += left
        if p["status"] in ("due", "part") and p["due_date"] and p["due_date"] <= today:
            overdue += left
    by_cur: dict = {}
    for r in counted:
        by_cur[r["currency"]] = round(by_cur.get(r["currency"], 0.0) + r["amount"], 2)
    years = by_year(g)
    cy = current_year(g, today)
    summary = {
        "currency": cur,
        "committed": com,
        "received": received,
        "received_by_currency": by_cur,
        "gifts": len(counted),
        "approx": any(r["approx"] for r in counted),
        "on_way": on_way,
        "pending": pending,
        "overdue": round(min(overdue, pending), 2),
        "unscheduled": round(max(pending - open_sched, 0.0), 2),
        "scheduled": sched["scheduled_total"],
        "no_payout": gap if gap >= 1 else 0.0,
        "over_scheduled": -gap if gap <= -1 else 0.0,
        "payouts": len(sched["rows"]),
        "current_year": cy,
        "current_year_funds": next((y["funds"] for y in years if y["year"] == cy), 0.0),
    }
    pay = [{"kind": "payout", "disb_id": p["disb_id"], "date": p["due_date"], "amount": _num(p["amount"]),
            "currency": (p["currency"] or cur).upper(), "status": p["status"], "covered": p["covered"],
            "note": p["note"], "received_on": p["received_on"], "source": p["source"],
            "updated_by": p["updated_by"], "updated_at": p["updated_at"]} for p in sched["rows"]]
    rows = sorted(pay + gifts, key=lambda r: (r["date"] or "9999", 0 if r["kind"] == "payout" else 1))
    acct = webdb.one("accounts", "account_name", g.get("account") or "") if g.get("account") else None
    aid = (acct or {}).get("account_id") or ""
    return {"grant_id": g["grant_id"], "entity": g.get("entity") or "", "account_id": aid,
            "summary": summary, "by_year": years, "rows": rows,
            "linkable": linkable(g, aid) if with_linkable else []}


def linkable(g: dict, account_id: str, limit: int = 50) -> list[dict]:
    """Gifts on the grant's account and entity, in the bank, linked to no grant, newest first:
    what "Link a gift" on a payout row offers (setDonationGrant does the linking)."""
    import account_gifts
    if not account_id or not webdb.has_table("donations"):
        return []
    ent = g.get("entity") or "AF India"
    out = [{"donation_id": d["donation_id"], "date": str(d.get("date") or "")[:10], "amount": _num(d.get("amount")),
            "currency": (d.get("currency") or "").upper(), "via": d.get("platform") or d.get("payment_method") or ""}
           for d in webdb.rows("donations", "account_id=? AND IFNULL(grant_id,'')=''", (account_id,))
           if (d.get("entity") or "") == ent and account_gifts.counts(d) and _num(d.get("amount")) > 0]
    return sorted(out, key=lambda r: r["date"], reverse=True)[:limit]


def summary(grant, today: str | None = None) -> dict:
    """The four figures alone: the account page's Received and Pending columns (cleanup PR)."""
    return view(grant, today, with_linkable=False)["summary"]


def rows(grant, today: str | None = None) -> list[dict]:
    return view(grant, today)["rows"]


def getGrantMoney(user, grant_id):
    """A grant's money in one view: summary (committed, received, pending, scheduled, in the
    grant's currency; approx when a gift was converted), by_year (budgeted, carry and funds per
    year) and rows (payouts and linked gifts in date order). Read-only."""
    return view(grant_id)
