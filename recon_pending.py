"""Money not yet in the bank, as rows for Bank Recon's Bank deposits view.

Bank deposits lists Chase credits, so a cheque scanned before it was deposited, or a Stripe
bank transfer still clearing, used to show only under Transactions: the deposits list looked
complete while money was still on its way (server._is_pending_gift says which rows these are).
Each becomes a childless row with status "pending", in the same shape getReconciliation uses.

A credit Chase itself still shows as pending (it's in the account, not yet posted) is listed too,
from what the last bank pull saw (stripe_fc_import.BANK_PENDING_KEY). It isn't a donations row
until it posts, so it can't be tagged yet; it was simply invisible before, which read as "the bank
has money the CRM doesn't" (Nov 2026).
"""
from __future__ import annotations

import json


def rows(donations: list[dict]) -> list[dict]:
    import server
    return [{"deposit": d, "children": [], "child_count": 0, "child_sum": 0.0, "delta": 0.0,
             "status": "pending", "is_aggregator": False}
            for d in donations if server._is_pending_gift(d)] + bank_rows(donations)


def bank_rows(donations: list[dict]) -> list[dict]:
    """Credits pending at Chase as of the last bank pull, minus any that have since been imported.
    Nothing older than three days: a pull that stopped running mustn't leave a ghost list."""
    import webdb
    from datetime import datetime, timedelta, timezone
    from stripe_fc_import import BANK_PENDING_KEY
    try:
        snap = json.loads(webdb.config_get(BANK_PENDING_KEY) or "{}")
        at = datetime.fromisoformat(str(snap.get("at") or "").replace("Z", "+00:00"))
    except ValueError:
        return []
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - at > timedelta(days=3):
        return []
    have = {d.get("donation_id") for d in donations}
    out = []
    for p in snap.get("rows") or []:
        if f"DON-STRIPEFC-{p['id']}" in have:
            continue
        dep = {"donation_id": f"BANKPENDING-{p['id']}", "platform": "Chase", "entity": "AF USA",
               "date": p.get("date") or "", "amount": p.get("amount") or 0, "currency": "USD",
               "bank_ref": p.get("description") or "", "donor_name": "", "account_id": "",
               "source": "bank-pending", "bank_pending": True}
        out.append({"deposit": dep, "children": [], "child_count": 0, "child_sum": 0.0, "delta": 0.0,
                    "status": "pending", "is_aggregator": False})
    return out
