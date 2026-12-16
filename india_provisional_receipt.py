"""A provisional receipt for each AF India gift made on the CRM's giving pages (28 Nov 2026).

The 80G receipt itself is issued by hand by the accountants (equant), signed with a DSC. So the
moment a gift lands, the donor gets a provisional receipt by email, and the accountants are copied
with every detail they need to issue the 80G one: donor name, PAN, address, email, mobile, amount
(in figures and words), date, payment mode and Razorpay payment id, purpose, and the fundraiser if
the gift came from one. It is laid out like the 80G receipt but says plainly that it is not one.

Which gifts: Razorpay payments whose notes carry source "crm-give" (the /give/india page, the
/give/home/india page and every rupee fundraiser page). Not the old Razorpay Payment Page, which
sends its own.

Sent from org config `india_provisional_sender`, copying `india_provisional_cc`. on_payment() is called by the Razorpay webhook; run() is a money-chain step that sends
any that did not go (no token yet, a Gmail hiccup) for gifts from the last RETRY_DAYS, fetching the
payment again from Razorpay for its notes. Each send is a row in india_provisional_receipts, so a
webhook replay or a re-run never sends twice. The PAN is in the email only, never logged.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

import webdb

# Sender mailbox, CC list and the office phone are Avanti's private config (org_config.py):
# `india_provisional_sender` (a connected mailbox; partnerships@ once it is connected at /auth),
# `india_provisional_cc` (comma-separated) and `india_org_phone`.
def _sender() -> str:
    import org_config
    return org_config.get("india_provisional_sender", "")


def _cc() -> str:
    import org_config
    return org_config.get("india_provisional_cc", "partnerships@avantifellows.org")


def _org_phone() -> str:
    import org_config
    return org_config.get("india_org_phone", "")


RETRY_DAYS = 7
STARTED = "2026-11-28"          # gifts before this never get one (the ₹100 test gift on 27 Nov, the old pages)
IST = timezone(timedelta(hours=5, minutes=30))
ORG = {"name": "AVANTI FELLOWS", "office": "A-2/73, Second Floor, Safdarjung Enclave, New Delhi – 110029",
       "email": "info@avantifellows.org", "pan": "AACTA7882Q",
       "approval": "Provisional Approval no. AACTA7882Q25DL02 dated 07-01-2026. Valid from A.Y 2027-28 to AY 2031-32."}
MODES = {"upi": "UPI", "card": "Card", "netbanking": "Net banking", "wallet": "Wallet", "emandate": "e-mandate",
         "nach": "NACH", "bank_transfer": "Bank transfer"}

DDL = ("CREATE TABLE IF NOT EXISTS india_provisional_receipts ("
       "donation_id TEXT PRIMARY KEY, payment_id TEXT, sent_to TEXT, sent_at TEXT)")


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


# ------------------------------------------------------------------ amounts in words (Indian system)
_ONES = ("", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven", "Twelve",
         "Thirteen", "Fourteen", "Fifteen", "Sixteen", "Seventeen", "Eighteen", "Nineteen")
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _two(n: int) -> str:
    return _ONES[n] if n < 20 else (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else ""))


def _three(n: int) -> str:
    h, r = divmod(n, 100)
    return " ".join(x for x in ((_ONES[h] + " Hundred") if h else "", _two(r) if r else "") if x)


def in_words(rupees: float) -> str:
    """₹2,60,00,000 → "Rupees Two Crore Sixty Lakh Only" (paise added when there are any)."""
    n, paise = int(rupees), round((rupees - int(rupees)) * 100)
    if n == 0 and not paise:
        return "Rupees Zero Only"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1000)
    if crore:
        parts.append((in_words(crore)[7:-5] if crore > 99 else _two(crore)) + " Crore")
    if lakh:
        parts.append(_two(lakh) + " Lakh")
    if thousand:
        parts.append(_two(thousand) + " Thousand")
    if n:
        parts.append(_three(n))
    out = "Rupees " + " ".join(parts) if parts else "Rupees"
    return out + (f" and {_two(paise)} Paise" if paise else "") + " Only"


def _inr(n: float) -> str:
    import giving_india
    return giving_india._inr(n)


# ------------------------------------------------------------------ the email
def details(p: dict) -> dict | None:
    """What the receipt shows, from a Razorpay payment with its notes merged. None when the gift
    isn't from our pages, isn't paid, or was refunded in full."""
    notes = p.get("notes") if isinstance(p.get("notes"), dict) else {}
    if notes.get("source") != "crm-give" or p.get("status") not in ("captured", "authorized") \
            or (p.get("currency") or "INR") != "INR" \
            or (p.get("amount_refunded") or 0) >= (p.get("amount") or 0) > 0:
        return None
    when = datetime.fromtimestamp(int(p.get("created_at") or 0), IST) if p.get("created_at") else datetime.now(IST)
    if when.strftime("%Y-%m-%d") < STARTED:
        return None
    purpose = "Donation to Avanti Fellows, for free test preparation for students from low-income families"
    fr_title = ""
    if notes.get("fundraiser"):
        import fundraisers
        f = fundraisers.get(notes["fundraiser"]) or {}
        fr_title = f.get("title") or notes["fundraiser"]
    return {"name": (notes.get("name") or "").strip(), "email": (p.get("email") or "").strip(),
            "phone": (p.get("contact") or "").strip(), "pan": (notes.get("pan") or "").strip().upper(),
            "address": (notes.get("address") or "").strip(), "comments": (notes.get("comments") or "").strip(),
            "gift_for": (notes.get("gift_for") or "").strip(),
            "amount": round(float(p.get("amount") or 0) / 100, 2), "date": when.strftime("%d.%m.%Y"),
            "mode": MODES.get(p.get("method") or "", (p.get("method") or "Online").title()),
            "payment_id": p.get("id") or "", "monthly": notes.get("giving_frequency") == "monthly",
            "fundraiser": fr_title, "purpose": purpose}


def email(d: dict) -> tuple[str, str]:
    """(subject, html)."""
    e = lambda k: html.escape(str(d.get(k) or ""))   # noqa: E731
    row = lambda k, v: (f'<tr><td style="padding:6px 12px 6px 0;color:#555;vertical-align:top;white-space:nowrap">{k}</td>'  # noqa: E731
                        f'<td style="padding:6px 0;color:#141413">{v}</td></tr>')
    rows = "".join([
        row("Provisional receipt", f"{e('payment_id')} &nbsp;·&nbsp; {e('date')}"),
        row("Received with thanks from", f"<b>{e('name')}</b>"),
        row("Address", e("address")),
        row("Amount", f"<b>Rs. {html.escape(_inr(d['amount']).lstrip('₹'))}/-</b><br>"
                      f"<span style='color:#555'>(in words) {html.escape(in_words(d['amount']))}</span>"),
        row("PAN of the donor", e("pan")),
        row("Email", e("email")),
        row("Mobile", e("phone") or "—"),
        row("Paid by", f"{e('mode')} (Razorpay payment {e('payment_id')}), {e('date')}"
                       + (" · monthly gift" if d.get("monthly") else "")),
        row("Purpose of donation", e("purpose")),
    ] + ([row("Fundraiser", e("fundraiser"))] if d.get("fundraiser") else [])
      + ([row("Given for", e("gift_for"))] if d.get("gift_for") else [])
      + ([row("Donor's comments", e("comments"))] if d.get("comments") else []))
    first = html.escape((d.get("name") or "").split(" ")[0] or "there")
    body = f"""<div style="font-family:Georgia,serif;max-width:640px;color:#141413">
<p style="font-family:-apple-system,Segoe UI,Arial,sans-serif">Dear {first},</p>
<p style="font-family:-apple-system,Segoe UI,Arial,sans-serif">Thank you for your gift to Avanti Fellows. This is a
<b>provisional receipt</b>. Your 80G receipt, signed by Avanti Fellows, will follow by email from our accounts team.</p>
<div style="border:1px solid #ccc;padding:18px 20px;margin:18px 0">
<div style="font-size:20px;font-weight:bold">{ORG['name']}</div>
<div style="font-size:13px;color:#444;line-height:1.5">Regd Office: {html.escape(ORG['office'])}<br>
Phone: {_org_phone()} · Email: {ORG['email']}<br>PAN: {ORG['pan']} · Non Profit Organisation u/s 80G (5)(vi) of the
Income Tax Act, 1961</div>
<div style="text-align:center;color:#b30000;font-weight:bold;margin:14px 0 2px;letter-spacing:.04em">PROVISIONAL DONATION RECEIPT</div>
<div style="text-align:center;font-size:12px;color:#777;margin-bottom:10px">Not an 80G receipt. The 80G receipt follows from our accounts team.</div>
<table style="border-collapse:collapse;font-size:14px;font-family:-apple-system,Segoe UI,Arial,sans-serif">{rows}</table>
<p style="font-size:12px;color:#555;margin:14px 0 0">Donations to Avanti Fellows are eligible for deduction under
section 80G of the Income Tax Act, 1961. {html.escape(ORG['approval'])}</p></div>
<p style="font-family:-apple-system,Segoe UI,Arial,sans-serif;font-size:13px;color:#555">If any detail above is
wrong, reply to this email before your 80G receipt is issued. Our accounts team is copied.</p></div>"""
    return f"Provisional receipt: your gift of {_inr(d['amount'])} to Avanti Fellows", body


def _sent(donation_id: str) -> bool:
    with webdb._conn() as c:
        return c.execute("SELECT 1 FROM india_provisional_receipts WHERE donation_id = ?",
                         (donation_id,)).fetchone() is not None


def on_payment(p: dict) -> bool:
    """Send the provisional receipt for one Razorpay payment (notes merged), once. Never raises."""
    try:
        ensure_table()
        did = f"DON-RAZORPAY-{p.get('id')}"
        d = details(p)
        if not d or not d["email"] or _sent(did):
            return False
        import email_common
        import server
        subject, body = email(d)
        sender = _sender()
        if not sender:
            raise RuntimeError("org config india_provisional_sender is not set")
        res = email_common.send_gmail(sender, to=d["email"], subject=subject, html_body=body, cc=_cc(),
                                      reply_to=sender, from_name="Avanti Fellows",
                                      token_slug=server._token_slug(sender))
        if isinstance(res, dict) and res.get("skipped"):
            return False
        with webdb._conn() as c:
            c.execute("INSERT OR IGNORE INTO india_provisional_receipts (donation_id, payment_id, sent_to, sent_at) "
                      "VALUES (?,?,?,?)", (did, p.get("id"), d["email"], webdb.now_iso()))
        webdb.log("donations", did, "edit", f"provisional receipt emailed to {d['email']}", "system")
        return True
    except Exception as e:  # noqa: BLE001 — a gift is never lost over an email; run() retries
        print(f"[india_provisional_receipt] {p.get('id')}: {e}")
        return False


def run(limit: int = 50) -> dict:
    """Money-chain step: send any provisional receipt that didn't go, for recent gifts."""
    import giving_india
    ensure_table()
    since = max(STARTED, (datetime.now(IST) - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d"))
    with webdb._conn() as c:
        ids = [r[0] for r in c.execute(
            "SELECT donation_id FROM donations WHERE donation_id LIKE 'DON-RAZORPAY-pay_%' AND date >= ? "
            "AND donation_id NOT IN (SELECT donation_id FROM india_provisional_receipts) "
            "AND IFNULL(notes,'') LIKE 'giving page:%' ORDER BY date DESC LIMIT ?", (since, limit)).fetchall()]
    sent = 0
    for did in ids:
        try:
            sent += on_payment(giving_india._rzp("GET", f"/payments/{did[len('DON-RAZORPAY-'):]}"))
        except Exception as e:  # noqa: BLE001
            print(f"[india_provisional_receipt] retry {did}: {e}")
    return {"checked": len(ids), "sent": sent}
