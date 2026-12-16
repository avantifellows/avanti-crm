"""What a refund, or a refund that fails, does to a gift's tag. Shared by the importers that see
refunds: stripe_api_import and razorpay_api_import.

A full refund makes the gift a Reimbursement. If the refund then fails (the donor's bank sends it
back, sometimes weeks later) the money is ours again, so the gift gets the tag it had before. What
that tag was comes from the changelog row written when the refund was recorded (action "stripe
refund" / "razorpay refund"). A row a person tagged Reimbursement has no such changelog row and is
left alone. The receipt follows the tag: receipt_void.run voids it, or gives it back.
"""
from __future__ import annotations

import webdb

REIMBURSEMENT = "Reimbursement"
DAYS = 60          # how far back the pulls re-read refunds: one can fail 30 days on, or later


def _action(r: dict) -> str:
    return f"{r['platform'].lower()} refund"


def _tag_before(c, r: dict) -> str | None:
    """The tag a refund took off this row ("" = it was first seen already refunded), or None
    if a refund is not why it is a Reimbursement: a person tagged it so."""
    row = c.execute("SELECT old, new FROM changelog WHERE table_name = 'donations' AND row_id = ? "
                    "AND action = ? ORDER BY rowid DESC LIMIT 1", (r["donation_id"], _action(r))).fetchone()
    return row[0] if row and row[1] == REIMBURSEMENT else None


def settle(c, r: dict, fresh: str, was: str) -> dict | None:
    """Set r["tag_type"] for what the processor now says about the gift. `fresh` is the tag the
    importer derived (Reimbursement = fully refunded), `was` the tag on the stored row ("" if
    new); r["tag_type"] is whichever of them the importer decided to keep. Returns the change for
    log(), or None if no refund moved the tag."""
    if fresh == REIMBURSEMENT:
        # A refund outranks the kept tag: otherwise a gift refunded after it was first recorded
        # keeps counting as giving (its donor link stays).
        r["tag_type"] = REIMBURSEMENT
    elif was == REIMBURSEMENT:
        before = _tag_before(c, r)
        if before is not None:      # the refund failed: give the gift its tag back
            r["tag_type"] = before or fresh
    if r["tag_type"] == was or REIMBURSEMENT not in (r["tag_type"], was):
        return None
    return {"row": dict(r), "old": was, "new": r["tag_type"]}


def log(changes: list) -> None:
    """Write settle()'s changes, after the importer's transaction: the tag change on the gift
    (_tag_before reads it back), and a failed refund on the donor's account, because the donor
    has not been repaid and someone has to arrange it another way."""
    for ch in filter(None, changes):
        r = ch["row"]
        webdb.log_change("donations", r["donation_id"], _action(r), "system",
                         [{"field": "tag_type", "old": ch["old"], "new": ch["new"]}])
        if ch["new"] != REIMBURSEMENT:
            note = (f"{r['platform']} refund of {r['currency']} {r['amount']:,.2f} (gift of {r['date']}) failed: "
                    f"the money is back with us and the donor has NOT been repaid. The gift is tagged {ch['new']} "
                    "again. If it should still go back, arrange it another way.")
            print(f"[refunds] {r['donation_id']}: {note}", flush=True)
            if r.get("account_id"):
                webdb.log("accounts", r["account_id"], "refund failed", note, "system")
