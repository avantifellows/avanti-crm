"""Donor PAN + address for AF India gifts — the 80G receipt and Form 10BD need both, per
gift. Visible to CRM admins only.

WHY A SEPARATE TABLE, NOT COLUMNS ON `donations`. Same reasoning as contact_phones.py:
donations are read by every list view, the change log, the nightly parquet export and the
receipts code, none of which know who is asking. A PAN column would reach all of them. Here
the only readers are the two RPCs below, and both refuse anyone who is not an admin. The
change log records THAT a PAN was stored, never the PAN.

Written by the /give/india webhook and the money chain's razorpay_pull (from the payment's
Razorpay notes, which is where the giving page puts them). One row per donation, keyed on
the same DON-RAZORPAY-<payment> id, so a replay or a re-pull rewrites the same row.
"""
from __future__ import annotations

import re

import webdb

DDL = ("CREATE TABLE IF NOT EXISTS donation_pan ("
       "donation_id TEXT PRIMARY KEY, pan TEXT, address TEXT, updated_at TEXT)")
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def _require_admin(user: str) -> None:
    import server  # late: server imports this module
    if not server._is_admin(user):
        raise PermissionError("Only an admin can see donors' PANs")


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


def record(donation_id: str, notes) -> bool:
    """Store the PAN + address from a payment's notes, if it carries a valid PAN. Trusted
    server-side writers only (the webhook, the Razorpay pull). Returns True if stored."""
    if not isinstance(notes, dict):
        return False
    pan = str(notes.get("pan") or "").strip().upper()
    if not donation_id or not PAN_RE.match(pan):
        return False
    address = " ".join(str(notes.get("address") or "").split())[:250]
    ensure_table()
    with webdb._conn() as c:
        prev = c.execute("SELECT pan, address FROM donation_pan WHERE donation_id = ?",
                         (donation_id,)).fetchone()
        if prev and prev["pan"] == pan and prev["address"] == address:
            return True
        c.execute("INSERT INTO donation_pan (donation_id, pan, address, updated_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(donation_id) DO UPDATE SET pan=excluded.pan, address=excluded.address, "
                  "updated_at=excluded.updated_at", (donation_id, pan, address, webdb.now_iso()))
    webdb.log_change("donations", donation_id, "edit", "system",
                     [{"field": "pan", "old": "", "new": "(set)"}])
    return True


def getDonationPan(user, donation_id):
    """One gift's PAN + address ({} if none). Admins only."""
    _require_admin(user)
    ensure_table()
    with webdb._conn() as c:
        r = c.execute("SELECT pan, address FROM donation_pan WHERE donation_id = ?",
                      (str(donation_id or ""),)).fetchone()
    return {"donation_id": donation_id, "pan": r["pan"], "address": r["address"]} if r else {}


def listDonationPans(user, since="", until=""):
    """Every gift with a stored PAN, dated [since, until] (ISO dates, either may be blank):
    donor, date, amount, PAN, address — the rows for 80G receipts and Form 10BD. Admins only."""
    _require_admin(user)
    ensure_table()
    q = ("SELECT d.donation_id, d.date, d.donor_name, d.donor_email, d.amount, d.currency, "
         "d.payment_method, p.pan, p.address FROM donation_pan p "
         "JOIN donations d ON d.donation_id = p.donation_id WHERE 1=1")
    args = []
    if since:
        q += " AND d.date >= ?"
        args.append(since)
    if until:
        q += " AND d.date <= ?"
        args.append(until)
    with webdb._conn() as c:
        return [dict(r) for r in c.execute(q + " ORDER BY d.date", args).fetchall()]
