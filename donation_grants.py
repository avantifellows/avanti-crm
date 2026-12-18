"""Which grant a gift pays: donations.grant_id.

Most gifts stand on their own. Some are a tranche of a grant the CRM already holds: the clearest
case is AF USA's operating transfers to AF India, each paid against one of the AFU-* grants that
mirror US-raised money on AF India's books (see the AF USA grant mirror model in docs/MODULES.md).
Left unlinked, such a transfer looks like the AF USA account giving AF India money of its own, and
the Giving sheet counted it beside the grants it pays: India's and the US's money mixed.

A linked gift counts toward its grant, never as its account's own giving (giving_history.py skips
it and reports it as the account's tranches). The link is set by hand on Bank Recon or through
the connector with setDonationGrant, and by the nightly import for each new AF USA transfer
(stripe_fc_import.mirror_india_transfers, through transfer_grant).
"""
from __future__ import annotations

import webdb

# The grant an AF USA → AF India transfer pays when nobody says otherwise: AF USA's flexible,
# org-wide grant to AF India. Org config can name another code (org_config key below).
_DEFAULT_TRANSFER_GRANT = "AFU-ORG"


def _live(g: dict) -> bool:
    return not str(g.get("archived") or "").strip()


def _editor(user):
    import server
    if not server._is_editor(user):
        raise PermissionError("Only an editor can link a gift to a grant")


def _account_name(account_id: str) -> str:
    a = webdb.one("accounts", "account_id", account_id) if account_id else None
    return (a or {}).get("account_name") or ""


def setDonationGrant(user, donation_id, grant_id=""):
    """Say which grant this gift pays ('' clears it). The grant must be live, of the gift's
    entity, and on the gift's account: a tranche is paid by the grant's own funder."""
    _editor(user)
    d = webdb.one("donations", "donation_id", donation_id)
    if not d:
        raise ValueError(f"gift {donation_id!r} not found")
    gid = (grant_id or "").strip()
    if gid:
        g = webdb.one("grants", "grant_id", gid)
        if not g or not _live(g):
            raise ValueError(f"grant {gid!r} not found")
        if (g.get("entity") or "AF India") != (d.get("entity") or ""):
            raise ValueError(f"grant {g.get('grant_code') or gid} is {g.get('entity') or 'AF India'}'s; "
                             f"this gift is {d.get('entity') or 'unassigned'}'s")
        acct = _account_name(d.get("account_id") or "")
        if not acct or (g.get("account") or "") != acct:
            raise ValueError(f"grant {g.get('grant_code') or gid} is not on this gift's account")
    old = d.get("grant_id") or ""
    if old != gid:
        webdb.update_fields("donations", "donation_id", donation_id, {"grant_id": gid})
        webdb.log_change("donations", donation_id, "edit", user, [{"field": "grant_id", "old": old, "new": gid}])
    return {"ok": True, "grant_id": gid}


def transfer_grant(grants: list | None = None) -> str:
    """The grant_id a new AF USA → AF India transfer is tagged to: the live grant whose code is
    org config `afusa_transfer_grant_code` (default AFU-ORG). '' when there is none, so the
    transfer stays unlinked and shows rather than landing on a wrong grant."""
    import org_config
    code = org_config.get("afusa_transfer_grant_code", _DEFAULT_TRANSFER_GRANT) or ""
    for g in (grants if grants is not None else webdb.rows("grants")):
        if (g.get("grant_code") or "") == code and _live(g):
            return g.get("grant_id") or ""
    return ""


def is_tranche(d: dict) -> bool:
    """A gift paid against a grant (counts toward the grant, not as the account's giving)."""
    return bool((d.get("grant_id") or "").strip())
