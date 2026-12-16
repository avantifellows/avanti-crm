"""Void the receipt on a gift that stopped being a gift (Dec 2026).

A refund turns a donations row into a Reimbursement (stripe_api_import, razorpay_api_import), and
from then on every page that shows giving leaves it out: the account page, the donor's Giving
page, the totals, the Receipts queue. The receipt it already had did not go anywhere. Its number
stayed on the row, its PDF stayed in the receipts folder looking like any other, and the number
simply vanished from every list, leaving a gap in the sequence that nothing explained.

So when a row that holds a receipt number (receipt_no, or a Workplace-Match's ack_receipt_no) is
tagged Reimbursement, this:
  - stamps donations.receipt_void "<date> — <why>". The number stays: receipt numbers are a
    sequence, and a voided one must still be accounted for, not reissued.
  - renames the filed PDF "VOID <name>" when it is one the CRM generated (appProperties
    af_receipt=1; the same test _file_receipt_pdf uses before touching a file). A receipt the
    team filed by hand is left as it is, and the account log says to rename it.
  - logs it on the account: the number, the gift, and whether the receipt had been emailed.
    The donor is NOT told (Akshay, 9 Dec 2026); finance decides whether to write to them.

It works the other way too: a voided row that is a gift again (the refund failed at the donor's
bank, or someone retagged it) gets its receipt back. The stamp is cleared, "VOID " comes off the
PDF's name, and the account log says so. The number was never reissued, so it simply stands again.

It covers a refund and a manual retag alike. A partial refund stays a gift and keeps its receipt.
The Receipts queue lists voided receipts under Void (receipt_queue._queue).

When: giving.handle_event / giving_india.handle_event call later() with the rows a refund event
wrote; run() is a money chain step that catches the rest (refunds pulled by stripe_pull, Bank
Recon retags). Drive is touched on prod only; elsewhere the row is stamped and the PDF left alone.
"""
from __future__ import annotations

import threading
import traceback

import webdb
from constants import NON_DONATION_TAGS

REIMBURSEMENT = "Reimbursement"
PREFIX = "VOID "
_PROCESSORS = ("DON-STRIPE-", "DON-RAZORPAY-")


def due(ids=None) -> list[dict]:
    """Rows tagged Reimbursement that hold a receipt number and are not void yet."""
    sql = ("tag_type = ? AND IFNULL(receipt_void,'') = '' "
           "AND (IFNULL(receipt_no,'') <> '' OR IFNULL(ack_receipt_no,'') <> '')")
    rows = webdb.rows("donations", sql, (REIMBURSEMENT,))
    if ids is not None:
        want = set(ids)
        rows = [r for r in rows if r["donation_id"] in want]
    return rows


def due_back(ids=None) -> list[dict]:
    """Voided rows that are gifts again. Another not-a-gift tag (Not a donation, Revenue, ...)
    keeps the receipt void, and so does having no tag at all."""
    rows = [r for r in webdb.rows("donations", "IFNULL(receipt_void,'') <> ''")
            if (r.get("tag_type") or "") and r["tag_type"] not in NON_DONATION_TAGS]
    if ids is not None:
        want = set(ids)
        rows = [r for r in rows if r["donation_id"] in want]
    return rows


def _why(d: dict) -> str:
    return ("gift refunded" if d["donation_id"].startswith(_PROCESSORS)
            else "re-tagged Reimbursement: not a gift")


def _rename(link: str, void: bool = True) -> str:
    """Put PREFIX on the filed PDF's name (void) or take it off.
    'renamed' | 'manual' (a hand-filed receipt: left alone) | 'none' | 'off' (not prod).
    Raises on a Drive error so the caller logs it and the row stays due for the next run."""
    import server
    fid = server._drive_id_from_link(link or "")
    if not fid:
        return "none"
    if not server._is_prod():
        return "off"
    svc = server._drive_rw_svc()
    cur = svc.files().get(fileId=fid, supportsAllDrives=True, fields="name, appProperties").execute()
    if (cur.get("appProperties") or {}).get("af_receipt") != "1":
        return "manual"
    name = cur.get("name") or ""
    want = PREFIX + name.removeprefix(PREFIX) if void else name.removeprefix(PREFIX)
    if name != want:
        svc.files().update(fileId=fid, body={"name": want}, supportsAllDrives=True,
                           fields="id").execute()
    return "renamed"


def void(d: dict) -> dict | None:
    """Void one row's receipt(s). Returns what was done, or None if another run got there first."""
    today = webdb.now_iso()[:10]
    why = _why(d)
    stamp = f"{today} — {why}"
    with webdb._conn() as c:   # claim first: the webhook and the money chain may both be here
        if c.execute("UPDATE donations SET receipt_void = ? WHERE donation_id = ? "
                     "AND IFNULL(receipt_void,'') = ''", (stamp, d["donation_id"])).rowcount != 1:
            return None
    pdfs = {}
    try:
        for no_col, link_col in (("receipt_no", "receipt_link"), ("ack_receipt_no", "ack_receipt_link")):
            if (d.get(no_col) or "").strip():
                pdfs[d[no_col]] = _rename(d.get(link_col) or "")
    except Exception:
        with webdb._conn() as c:   # give the claim back so the next run tries again
            c.execute("UPDATE donations SET receipt_void = '' WHERE donation_id = ?", (d["donation_id"],))
        raise
    webdb.log_change("donations", d["donation_id"], "update", "system",
                     [{"field": "receipt_void", "old": "", "new": stamp}])
    sent = [f"{no} was emailed {at[:10]}" for no, at in ((d.get("receipt_no"), d.get("receipt_sent_at")),
                                                          (d.get("ack_receipt_no"), d.get("ack_receipt_sent_at")))
            if no and (at or "").strip()]
    by_hand = [no for no, how in pdfs.items() if how == "manual"]
    amount = f"{d.get('currency') or 'USD'} {float(d.get('amount') or 0):,.2f}"
    note = (f"Receipt {', '.join(pdfs)} void: {why} ({amount} on {d.get('date') or '?'}). "
            + (f"{'; '.join(sent)}; the donor has not been told. " if sent else "It was never emailed. ")
            + (f"{', '.join(by_hand)} was filed by hand: rename its PDF VOID yourself." if by_hand else ""))
    if d.get("account_id"):
        webdb.log("accounts", d["account_id"], "receipt void", note.strip(), "system")
    return {"donation_id": d["donation_id"], "receipts": pdfs, "emailed": bool(sent)}


def reinstate(d: dict) -> dict | None:
    """Give a row that is a gift again its receipt(s) back: void() in reverse, claimed the same way."""
    stamp = d["receipt_void"]
    with webdb._conn() as c:
        if c.execute("UPDATE donations SET receipt_void = '' WHERE donation_id = ? AND receipt_void = ?",
                     (d["donation_id"], stamp)).rowcount != 1:
            return None
    pdfs = {}
    try:
        for no_col, link_col in (("receipt_no", "receipt_link"), ("ack_receipt_no", "ack_receipt_link")):
            if (d.get(no_col) or "").strip():
                pdfs[d[no_col]] = _rename(d.get(link_col) or "", void=False)
    except Exception:
        with webdb._conn() as c:   # still void, so the next run tries again
            c.execute("UPDATE donations SET receipt_void = ? WHERE donation_id = ?", (stamp, d["donation_id"]))
        raise
    webdb.log_change("donations", d["donation_id"], "update", "system",
                     [{"field": "receipt_void", "old": stamp, "new": ""}])
    by_hand = [no for no, how in pdfs.items() if how == "manual"]
    note = (f"Receipt {', '.join(pdfs)} stands again: the gift is tagged {d['tag_type']}, not Reimbursement "
            f"(it was void: {stamp}). "
            + (f"{', '.join(by_hand)} was filed by hand: take VOID off its PDF yourself." if by_hand else ""))
    if d.get("account_id"):
        webdb.log("accounts", d["account_id"], "receipt reinstated", note.strip(), "system")
    return {"donation_id": d["donation_id"], "receipts": pdfs}


def run(ids=None) -> dict:
    """Void every receipt that is due, and give back every one that is due back (or only those
    among `ids`). A Drive failure leaves that row as it was, so the next run tries it again; the
    error is printed with its stack trace."""
    out = {"voided": [], "reinstated": [], "failed": []}
    for act, rows, key in ((void, due(ids), "voided"), (reinstate, due_back(ids), "reinstated")):
        for d in rows:
            try:
                r = act(d)
                if r:
                    out[key].append(r)
            except Exception:  # noqa: BLE001 — one row's Drive error must not stop the rest
                traceback.print_exc()
                out["failed"].append(d["donation_id"])
    return out


def later(donation_ids) -> None:
    """From a webhook: void (or give back) in the background so the webhook answers at once. Prod only, like
    giving_receipts.later; tests and staging call run() directly."""
    import server
    ids = list(donation_ids)
    if ids and server._is_prod() and (due(ids) or due_back(ids)):
        threading.Thread(target=run, args=(ids,), daemon=True).start()
