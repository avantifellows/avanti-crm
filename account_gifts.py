"""What an account has given — ONE rule for every page that shows it.

The account page's Asks & Giving table, the donor's public Giving page (/donor/<token>), the
Giving list and the per-account rollups each used to filter `donations` on their own. They
drifted: a Stripe bank transfer still clearing counted in the account page's lifetime and the
Giving list but not on the donor's page, and a workplace match showed on the donor's page as a
second, unlabelled gift. Every one of them now asks this module.

Each donations row is one of:
  gift     money from the account, in the bank — counts toward giving
  match    an employer's workplace match of a gift (tag Workplace-Match, parent_donation_id =
           the employee's gift) — counts, shown under the gift it matched
  pending  in no bank yet: an undeposited cheque or a transfer still clearing
           (constants.PENDING_SOURCES) — shown as on its way, never counted until it lands
  None     not giving: no donor yet, or a non-donation tag (constants.NON_DONATION_TAGS), which
           includes the principal of a corpus gift (corpus.py shows it on its own)
"""
from __future__ import annotations

import gift_receipts
from constants import NON_DONATION_TAGS, PENDING_SOURCES

GIFT, MATCH, PENDING = "gift", "match", "pending"
WORKPLACE_MATCH = "Workplace-Match"


def kind(d: dict) -> str | None:
    if not d.get("account_id") or (d.get("tag_type") or "") in NON_DONATION_TAGS:
        return None
    if (d.get("source") or "").startswith(PENDING_SOURCES):
        return PENDING
    return MATCH if d.get("tag_type") == WORKPLACE_MATCH else GIFT


def counts(d: dict) -> bool:
    """Does this row count toward an account's giving? (gift or match, in the bank)"""
    return kind(d) in (GIFT, MATCH)


def _by_currency(rows: list) -> dict:
    out: dict = {}
    for d in rows:
        cur = d.get("currency") or "USD"
        out[cur] = out.get(cur, 0.0) + float(d.get("amount") or 0)
    return out


def for_account(account_id: str, donations: list, entity: str | None = None) -> dict:
    """An account's giving rows, newest first, each tagged with its `kind`.

      rows      every gift, match and pending row (flat; a match keeps its parent_donation_id),
                each with `has_receipt` = its receipt PDF can be opened (gift_receipts.py)
      gifts     the received gifts, each with `matches` = the employer matches under it; a match
                whose gift isn't on this account stands as its own entry
      pending   money on its way
      received / pending_total / matched   {currency: amount}; received includes matches,
                pending is never in it
    """
    rows = []
    for d in donations:
        if d.get("account_id") != account_id or (entity and (d.get("entity") or "") != entity):
            continue
        k = kind(d)
        if k:
            rows.append(dict(d, kind=k, has_receipt=gift_receipts.has_receipt(d)))
    rows.sort(key=lambda r: str(r.get("date") or ""), reverse=True)
    received = [r for r in rows if r["kind"] != PENDING]
    ids = {r["donation_id"] for r in received}
    under: dict = {}
    for r in received:
        if r["kind"] == MATCH and r.get("parent_donation_id") in ids:
            under.setdefault(r["parent_donation_id"], []).append(r)
    gifts = [dict(r, matches=under.get(r["donation_id"], [])) for r in received
             if not (r["kind"] == MATCH and r.get("parent_donation_id") in ids)]
    pending = [r for r in rows if r["kind"] == PENDING]
    return {"rows": rows, "gifts": gifts, "pending": pending,
            "received": _by_currency(received), "pending_total": _by_currency(pending),
            "matched": _by_currency([r for r in received if r["kind"] == MATCH])}


def pending_by_entity(donations: list, accounts_by_id: dict) -> dict:
    """entity → the pending gifts across all accounts, newest first (the Giving list's panel)."""
    import receipts   # the method line the receipt will print, so the two read the same
    out: dict = {}
    for d in donations:
        if kind(d) != PENDING:
            continue
        a = accounts_by_id.get(d["account_id"]) or {}
        out.setdefault(d.get("entity") or "", []).append({
            "donation_id": d["donation_id"], "account_id": d["account_id"],
            "account_name": a.get("account_name") or d.get("account_name") or "",
            "date": str(d.get("date") or "")[:10], "amount": float(d.get("amount") or 0),
            "currency": d.get("currency") or "USD", "how": receipts.derived_method(d, "tax")})
    for v in out.values():
        v.sort(key=lambda x: x["date"], reverse=True)
    return out
