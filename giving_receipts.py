"""Automatic receipts for gifts made on the CRM's own AF USA giving pages (8 Dec 2026).

Gifts on /give, /give/home/usa and every dollar fundraiser page used to wait in Bank Recon's
Receipts queue until someone pressed Send. Now they go out on their own:

  card gift          the tax receipt (the same PDF and email as the queue's Send) as soon as
                     Stripe reports the charge succeeded. Every monthly charge gets its own.
  bank transfer      a provisional receipt while the transfer clears (about four business
  (ACH)              days): the gift, how it was paid, that it is clearing, and that it is not
                     the tax receipt. Then the tax receipt as soon as it lands.

Which gifts: Stripe rows (DON-STRIPE-*) whose notes start "giving page:" (stripe_api_import
writes that from the customer's giving_frequency, which only giving.py sets), dated on or after
STARTED, tied to a donor account, and given a document by receipts.variant_for (so a refund
gets nothing). A gift with no account (a staff address, or under the individual-account
threshold) stays out, as it does in the queue. A receipt someone has already sent or skipped
in the queue is never sent again.

When: giving.handle_event calls later() with the rows each Stripe event wrote, so the email
goes out in a background thread and the webhook still answers Stripe at once. run() is a money
chain step that catches any that did not go (Gmail hiccup, a restart mid-send) for gifts from
the last RETRY_DAYS. Each send first claims a row in giving_auto_receipts, so the webhook, a
replayed event and the money chain never send the same one twice. Both are live on prod only;
tests and staging call on_gifts() directly, where send_gmail does not send.
"""
from __future__ import annotations

import html
import threading
import traceback
from datetime import date, datetime, timedelta, timezone

import webdb

STARTED = "2026-12-08"    # the day this shipped; earlier giving-page gifts were receipted by hand
RETRY_DAYS = 14           # an ACH clears in ~4 business days; leave room for holidays and slow banks
STALE_CLAIM = timedelta(hours=1)   # a claim this old with nothing sent died mid-send: free it
PROVISIONAL, RECEIPT = "provisional", "receipt"

DDL = ("CREATE TABLE IF NOT EXISTS giving_auto_receipts ("
       "donation_id TEXT, kind TEXT, claimed_at TEXT, sent_to TEXT, sent_at TEXT, "
       "PRIMARY KEY (donation_id, kind))")


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


def _ours(d: dict) -> bool:
    return ((d.get("donation_id") or "").startswith("DON-STRIPE-")
            and (d.get("entity") or "") == "AF USA"
            and (d.get("notes") or "").startswith("giving page:")
            and (d.get("date") or "") >= STARTED)


def due(d: dict | None) -> str | None:
    """What this gift needs from us now: PROVISIONAL, RECEIPT or None."""
    import receipts
    import server
    import stripe_api_import
    if not d or not _ours(d) or not d.get("account_id") or not float(d.get("amount") or 0) > 0:
        return None
    acct = webdb.one("accounts", "account_id", d["account_id"]) or {}
    if not receipts.variant_for(dict(d, account_type=acct.get("type") or "")):
        return None
    if (d.get("source") or "") == stripe_api_import.PENDING_SOURCE:
        return PROVISIONAL
    if server._is_pending_gift(d) or (d.get("source") or "") != "stripe_api":
        return None
    if (d.get("receipt_sent_at") or "").strip() or (d.get("receipt_skipped") or "").strip():
        return None
    return RECEIPT


def _claim(did: str, kind: str) -> bool:
    with webdb._conn() as c:
        return c.execute("INSERT OR IGNORE INTO giving_auto_receipts (donation_id, kind, claimed_at, "
                         "sent_to, sent_at) VALUES (?,?,?,'','')",
                         (did, kind, datetime.now(timezone.utc).isoformat())).rowcount == 1


def _release(did: str, kind: str) -> None:
    with webdb._conn() as c:
        c.execute("DELETE FROM giving_auto_receipts WHERE donation_id = ? AND kind = ? AND sent_at = ''",
                  (did, kind))


def _done(did: str, kind: str, to: str) -> None:
    with webdb._conn() as c:
        c.execute("UPDATE giving_auto_receipts SET sent_to = ?, sent_at = ? WHERE donation_id = ? AND kind = ?",
                  (to, webdb.now_iso(), did, kind))


def _business_days_after(iso: str, n: int) -> date:
    day = date.fromisoformat(iso[:10])
    while n:
        day += timedelta(days=1)
        n -= day.weekday() < 5
    return day


def provisional_email(d: dict) -> tuple[str, str, str]:
    """(to, subject, html) for a bank transfer that is still clearing."""
    import receipts
    import server
    import thank_you
    to = server._receipt_donor_email(d)
    name = server._receipt_donor_name(d, "tax")
    greeting = thank_you.greeting_name(name, server._receipt_contact(d))
    amount = float(d.get("amount") or 0)
    freq = (d.get("notes") or "")[len("giving page:"):].split("·")[0].strip()
    gift = {"monthly": "monthly gift", "annual": "annual gift"}.get(freq, "gift")
    by = _business_days_after(d.get("date") or webdb.now_iso(), 4)
    portal = server._portal_url(d.get("account_id") or "")
    e = html.escape
    rows = "".join(
        f'<tr><td style="padding:4px 14px 4px 0;color:#666">{k}</td><td style="padding:4px 0"><b>{e(v)}</b></td></tr>'
        for k, v in (("Donor", name), ("Amount", f"${amount:,.2f} (USD)"),
                     ("Date", receipts.fmt_date(d.get("date") or "")),
                     ("Paid by", "Bank transfer (ACH)"),
                     ("Status", f"Clearing. Usually in our account by {by.strftime('%B %-d, %Y')}"),
                     ("Reference", (d.get("donation_id") or "")[len("DON-STRIPE-"):])))
    body = (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:14px;color:#222;line-height:1.55">'
        f"<p>Dear {e(greeting or name)},</p>"
        f"<p>Thank you for your {gift} of <b>${amount:,.2f}</b> to {receipts.ORG_NAME}. Your support helps "
        "talented students from low-income families in India reach top engineering and medical colleges.</p>"
        "<p>You paid by bank transfer, which takes about four business days to reach us. This email "
        "confirms we have your gift:</p>"
        f'<table style="border-collapse:collapse;font-size:14px;margin:4px 0 12px">{rows}</table>'
        "<p><b>This is a provisional receipt, not your tax receipt.</b> Your official tax receipt will "
        "follow by email as soon as the transfer clears.</p>"
        + (f'<p>You can see all your giving here: <a href="{e(portal)}">your Avanti Fellows USA giving '
           "page</a>.</p>" if portal else "")
        + f"<p>With gratitude,<br>{receipts.SIGNER_NAME}<br>{receipts.SIGNER_TITLE}</p>"
        '<hr style="border:none;border-top:1px solid #eee;margin:18px 0">'
        '<p style="font-size:11px;color:#888">This provisional receipt was sent automatically from the '
        f"{receipts.ORG_NAME} CRM. Replies go to our team at {receipts.REPLY_TO}.</p>"
        f'<p style="font-size:11px;color:#888">{receipts.ORG_NAME} · {receipts.ORG_ADDR} · {receipts.ORG_SITE}</p></div>')
    return to, f"Provisional receipt: your gift of ${amount:,.2f} to {receipts.ORG_NAME}", body


def _send_provisional(d: dict) -> tuple[bool, str]:
    import email_common
    import receipts
    import server
    to, subject, body = provisional_email(d)
    if not to:
        raise ValueError(f"{d['donation_id']}: no email for the donor")
    res = email_common.send_gmail(receipts.SENDER_EMAIL, to=to, subject=subject, html_body=body,
                                  reply_to=receipts.REPLY_TO, from_name="Avanti Fellows USA",
                                  token_slug=server._token_slug(receipts.SENDER_EMAIL))
    if isinstance(res, dict) and res.get("skipped"):
        return False, to
    webdb.log("donations", d["donation_id"], "provisional-receipt-sent", f"→ {to}", "system")
    return True, to


def _send_receipt(d: dict) -> tuple[bool, str]:
    import receipt_queue
    res = receipt_queue.send(d["donation_id"], "primary", "system")
    return bool(res.get("sent")), res.get("to") or ""


def on_gifts(donation_ids) -> dict:
    """Send whatever each of these gifts is due, once. A failure is printed with its traceback
    and logged on the gift, and left for run() to retry; it never stops the others."""
    ensure_table()
    out = {PROVISIONAL: 0, RECEIPT: 0, "errors": 0}
    for did in dict.fromkeys(donation_ids):
        d = webdb.one("donations", "donation_id", did)
        kind = due(d)
        if not kind or not _claim(did, kind):
            continue
        try:
            sent, to = (_send_provisional if kind == PROVISIONAL else _send_receipt)(d)
        except Exception as e:  # noqa: BLE001 — loud, then left for run() to retry
            traceback.print_exc()
            webdb.log("donations", did, "auto-receipt-failed", f"{kind}: {type(e).__name__}: {e}", "system")
            _release(did, kind)
            out["errors"] += 1
            continue
        if sent:
            _done(did, kind, to)
            out[kind] += 1
        else:
            _release(did, kind)   # staging/test: nothing went, so nothing is recorded
    return out


def later(donation_ids) -> None:
    """From the Stripe webhook: send in a background thread, so Stripe gets its answer at once.
    Live on prod only."""
    import server
    ids = list(donation_ids)
    if ids and server._is_prod():
        threading.Thread(target=on_gifts, args=(ids,), name="giving-receipts", daemon=True).start()


def run(limit: int = 200) -> dict:
    """Money-chain step: send any provisional or tax receipt that should have gone and didn't."""
    import server
    if not server._is_prod():
        return {"skipped": "not prod"}
    ensure_table()
    stale = (datetime.now(timezone.utc) - STALE_CLAIM).isoformat()
    since = max(STARTED, (date.today() - timedelta(days=RETRY_DAYS)).isoformat())
    with webdb._conn() as c:
        c.execute("DELETE FROM giving_auto_receipts WHERE sent_at = '' AND claimed_at < ?", (stale,))
        ids = [r[0] for r in c.execute(
            "SELECT donation_id FROM donations WHERE donation_id LIKE 'DON-STRIPE-%' AND entity = 'AF USA' "
            "AND IFNULL(notes,'') LIKE 'giving page:%' AND date >= ? ORDER BY date LIMIT ?",
            (since, limit)).fetchall()]
    return {"checked": len(ids), **on_gifts(ids)}
