"""Emails to a fundraiser's organiser as gifts come in (28 Nov 2026).

  * One email per gift, sent when the gift lands (the Razorpay / Stripe webhooks call on_gift):
    who gave, how much, what the match adds, and the page's running total. It is the organiser's
    copy of the gift. AF India's 80G receipts are issued later by the accountants and carry the
    donor's PAN and address, so organisers are never copied on those.
  * One summary each evening (money chain, the 13:00 UTC run = 18:30 IST) for every page that
    had gifts since its last summary: the day's gifts and where the page stands.

Only a page with an organiser email gets either. The team is copied as on receipts (team_cc). The organiser sees each donor's full name and
amount (the give form says so); never their email, phone, PAN or address. The emails go from the
mailbox of the person who approved the page (fundraisers.reviewed_by), with replies to them, the
same way the "your page is live" email does. A send that fails is retried by the evening run.

Sent emails are recorded in fundraiser_notices (one row per gift email, one per summary), so a
webhook replay or a re-run never sends twice.
"""
from __future__ import annotations

import html
from datetime import datetime, timedelta, timezone

import org_config
import webdb

IST = timezone(timedelta(hours=5, minutes=30))
DIGEST_FROM_HOUR = 18          # IST: the evening run sends the day's summary
RETRY_DAYS = 3                 # a gift email still unsent after this is dropped, not sent late

DDL = ("CREATE TABLE IF NOT EXISTS fundraiser_notices ("
       "key TEXT PRIMARY KEY, fundraiser_id TEXT, kind TEXT, sent_to TEXT, sent_at TEXT)")


def ensure_tables() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


def _sent(key: str) -> bool:
    with webdb._conn() as c:
        return c.execute("SELECT 1 FROM fundraiser_notices WHERE key = ?", (key,)).fetchone() is not None


def _mark(key: str, fid: str, kind: str, to: str) -> None:
    with webdb._conn() as c:
        c.execute("INSERT OR IGNORE INTO fundraiser_notices (key, fundraiser_id, kind, sent_to, sent_at) "
                  "VALUES (?,?,?,?,?)", (key, fid, kind, to, webdb.now_iso()))


def team_cc(f: dict, sender: str = "") -> str:
    """The team copied on an organiser's emails, as on receipts: AF USA pages copy the standard
    AF USA receipt list (receipts.CC_EMAIL); AF India pages copy org config `india_cc` (who AF India
    receipts and organiser emails copy, comma-separated). The sender is left off."""
    import receipts
    cc = receipts.CC_EMAIL if f.get("home") == "usa" else org_config.get("india_cc", "partnerships@avantifellows.org")
    everyone = [a.strip() for a in cc.split(",") if a.strip()]
    return ", ".join(a for a in everyone if a.lower() != (sender or "").lower())


def _send(f: dict, subject: str, body: str) -> bool:
    """Send as the page's approver, copying the team. True only when the email actually went."""
    import email_common
    import server
    sender = (f.get("reviewed_by") or "").strip()
    if not sender or "@" not in sender or sender.startswith("public:"):
        print(f"[fundraiser_notify] {f['fundraiser_id']}: no approver mailbox to send from")
        return False
    try:
        res = email_common.send_gmail(sender, to=f["organiser_email"], subject=subject, html_body=body,
                                      cc=team_cc(f, sender) or None, reply_to=sender, from_name="Avanti Fellows",
                                      token_slug=server._token_slug(sender))
    except Exception as e:  # noqa: BLE001 — a gift is never lost over an email; the evening run retries
        print(f"[fundraiser_notify] {f['fundraiser_id']}: send failed: {e}")
        return False
    return not (isinstance(res, dict) and res.get("skipped"))


def _url(fid: str) -> str:
    import server
    return f"{server.WEB_BASE_URL}/give/f/{fid}"


def _standing(f: dict, rows: list[dict]) -> tuple[str, str]:
    """(currency, one line on where the page stands)."""
    import fundraisers as F
    home = "usa" if f.get("home") == "usa" else "india"
    cur = "USD" if home == "usa" else "INR"
    x = F.totals(f, rows)[cur]
    line = f"Raised {F._money(cur, x['raised'])}"
    if x["ratio"]:
        line += f", matched {F._money(cur, x['matched'])}, total {F._money(cur, x['total'])}"
    if x["goal"]:
        line += f" of the {F._money(cur, x['goal'])} goal"
    return cur, line + f", from {x['donors']} gift{'s' if x['donors'] != 1 else ''}."


def _first(name: str) -> str:
    return (name or "").split(" ")[0] or "there"


def gift_email(f: dict, rows: list[dict], gift: dict) -> tuple[str, str]:
    """(subject, html) for one gift. `rows` are the page's gifts, `gift` among them."""
    import fundraisers as F
    cur, standing = _standing(f, rows)
    amount = F._money(cur, float(gift["amount"] or 0)) + (" a month" if gift.get("sub") else "")
    before = F.totals(f, [r for r in rows if r["donation_id"] != gift["donation_id"]])[cur]["matched"]
    adds = round(F.totals(f, rows)[cur]["matched"] - before, 2)
    who = html.escape((gift.get("donor_name") or "").strip() or "Someone") + (
        f" (for {html.escape(gift['gift_for'])})" if gift.get("gift_for") else "")
    match = (f"<p>With {html.escape(f.get('match_name') or 'the match')}'s match, that adds another "
             f"{F._money(cur, adds)}.</p>" if adds > 0 else "")
    note = ((f'<p style="border-left:3px solid #E2750F;padding-left:12px;font-style:italic">'
             f"“{html.escape(gift['message'])}”</p>") if gift.get("message") else "")
    body = (f"<p>Hi {html.escape(_first(f.get('organiser_name')))},</p>"
            f"<p><b>{who}</b> gave <b>{amount}</b> to {html.escape(f.get('title') or '')}.</p>{note}{match}"
            f"<p>{standing}</p><p><a href=\"{_url(f['fundraiser_id'])}\">See your page</a></p>"
            "<p>The donor gets their own receipt from Avanti Fellows.</p>")
    return f"New gift to {f.get('title') or 'your fundraiser'}: {amount}", body


def digest_email(f: dict, rows: list[dict], new: list[dict]) -> tuple[str, str]:
    import fundraisers as F
    cur, standing = _standing(f, rows)
    total = F._money(cur, sum(float(r["amount"] or 0) for r in new))
    items = "".join(f"<li>{html.escape((r.get('donor_name') or '').strip() or 'Someone')}"
                    + (f" (for {html.escape(r['gift_for'])})" if r.get("gift_for") else "") + ": "
                    f"{F._money(cur, float(r['amount'] or 0))}"
                    + (f" <i>“{html.escape(r['message'])}”</i>" if r.get("message") else "") + "</li>" for r in new)
    n = len(new)
    body = (f"<p>Hi {html.escape(_first(f.get('organiser_name')))},</p>"
            f"<p>{html.escape(f.get('title') or 'Your fundraiser')} received {n} gift{'s' if n != 1 else ''} "
            f"today, {total} in all:</p><ul>{items}</ul><p>{standing}</p>"
            f"<p><a href=\"{_url(f['fundraiser_id'])}\">See your page</a></p>")
    return f"Today on {f.get('title') or 'your fundraiser'}: {n} gift{'s' if n != 1 else ''}, {total}", body


def _page(fid: str) -> tuple[dict | None, list[dict]]:
    import fundraisers as F
    f = F.get(fid)
    if not f or not (f.get("organiser_email") or "").strip():
        return None, []
    rows = [r for r in F._gift_rows([fid]).get(fid, []) if F._counts(r) and F._in_time(f, r)]
    return f, rows


def on_gift(donation_id: str) -> bool:
    """A webhook just recorded `donation_id`. If it is a counted gift on a page with an
    organiser email, email them once. Never raises."""
    try:
        ensure_tables()
        with webdb._conn() as c:
            r = c.execute("SELECT fundraiser_id FROM fundraiser_gifts WHERE donation_id = ?",
                          (donation_id or "",)).fetchone()
        if not r or _sent(f"gift:{donation_id}"):
            return False
        f, rows = _page(r["fundraiser_id"])
        gift = next((g for g in rows if g["donation_id"] == donation_id), None)
        if not f or not gift:
            return False
        if gift.get("sub") and any(g.get("sub") == gift["sub"] and (g["date"], g["donation_id"]) <
                                   (gift["date"], gift["donation_id"]) for g in rows):
            return False   # a later month of a monthly gift: the organiser heard about its first
        subject, body = gift_email(f, rows, gift)
        if _send(f, subject, body):
            _mark(f"gift:{donation_id}", f["fundraiser_id"], "gift", f["organiser_email"])
            return True
    except Exception as e:  # noqa: BLE001 — the webhook must still answer 200
        print(f"[fundraiser_notify] on_gift {donation_id}: {e}")
    return False


def run(now: datetime | None = None) -> dict:
    """The money-chain step: retry gift emails that didn't go, then (from 18:00 IST) send each
    page its evening summary of the gifts since its last one."""
    import fundraisers as F
    ensure_tables()
    now = (now or datetime.now(timezone.utc)).astimezone(IST)
    out = {"gift_emails": 0, "summaries": 0}
    utc = now.astimezone(timezone.utc)                 # stored times are UTC (webdb.now_iso)
    cutoff = (utc - timedelta(days=RETRY_DAYS)).strftime("%Y-%m-%d %H:%M")
    with webdb._conn() as c:
        fids = [r[0] for r in c.execute(
            "SELECT fundraiser_id FROM fundraisers WHERE status IN ('live','closed') "
            "AND IFNULL(organiser_email,'') != ''").fetchall()]
        linked = {r["donation_id"]: r["created_at"] or "" for r in c.execute(
            "SELECT donation_id, created_at FROM fundraiser_gifts WHERE donation_id != ''").fetchall()}
    for fid in fids:
        f, rows = _page(fid)
        if not f:
            continue
        for g in rows:
            if linked.get(g["donation_id"], "") >= cutoff and not _sent(f"gift:{g['donation_id']}"):
                out["gift_emails"] += on_gift(g["donation_id"])
        day = now.strftime("%Y-%m-%d")
        if now.hour < DIGEST_FROM_HOUR or _sent(f"digest:{fid}:{day}"):
            continue
        with webdb._conn() as c:
            last = c.execute("SELECT MAX(sent_at) FROM fundraiser_notices WHERE fundraiser_id = ? "
                             "AND kind = 'digest'", (fid,)).fetchone()[0] or (utc - timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
        new = [g for g in rows if linked.get(g["donation_id"], "") > last]
        if not new:
            continue
        subject, body = digest_email(f, rows, new)
        if _send(f, subject, body):
            _mark(f"digest:{fid}:{day}", fid, "digest", f["organiser_email"])
            out["summaries"] += 1
    return out
