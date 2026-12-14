"""Fundraiser pages: a public page per fundraiser, with its own goal, an optional match, and
live "raised" and "matched" totals. Gifts are taken through the existing Razorpay (AF India, ₹)
and Stripe (AF USA, $) checkouts and land in `donations` exactly like /give and /give/india gifts.

  /give/start                 anyone signed in with Google proposes a page → status "pending" (give_home.py)
  /give/f/<id>                the public page: totals, story, supporters, the give form
  /give/f/<id>/checkout       POST (JSON) → Razorpay Checkout options (₹) or an embedded Stripe
                              Checkout Session (USD)
  /give/f/<id>/thanks         where both checkouts send the donor back

The team reviews, edits and approves pages on the CRM's Fundraisers page (RPCs below,
apps_script/modules/fundraisers.js). Nothing here is embedded on the main websites yet.

ONE PAGE, TWO CHARITIES. Every page takes rupees for Avanti Fellows (India) and dollars for
Avanti Fellows USA. The two are never added together: each currency has its own goal, its own
match terms and its own total. The ₹ form is for Indian citizens only (FCRA, see giving_india.py);
a donor who picks any other citizenship is switched to the $ form, in the browser and again here.

WHICH GIFTS COUNT. Only gifts made on the page. Each one is tied to its fundraiser in the
`fundraiser_gifts` table, keyed on the payment's own reference:
  - ₹: the Razorpay order carries `notes.fundraiser`; Razorpay copies order notes onto the payment,
    so the /give/india webhook and the money chain's razorpay_pull both see it (link_from_notes).
  - $: the Checkout Session carries `metadata.fundraiser`. Stripe does not copy that onto the
    charge, so checkout.session.completed records the PaymentIntent, and the charge (whichever
    event arrives first) fills in the donation id (on_stripe_session / on_stripe_charge).
A separate table rather than a column on `donations`, because the importers' upserts rewrite
donation rows and would have to learn to keep it. Refunds, failed bank transfers and transfers
still clearing do not count (constants.NON_DONATION_TAGS / PENDING_SOURCES).

THE MATCH is worked out, never stored: per currency,
    matched = min(Σ min(gift, per_gift_cap) × ratio, total_cap)
with a 0 cap meaning "no cap" and a 0 ratio meaning "no match". A refund lowers it by itself.
THE MATCHER'S OWN GIFTS PAY THE MATCH (14 Dec 2026). When `match_account_id` names the matching
donor's account and they give on the page in a currency that has a match, that gift is the match
being paid, not a gift to be matched: it is left out of "raised", of the gift count, of the
supporters list and of the match itself, and shown as `match_paid`. Before this a matcher's ₹ gift
was counted as raised and then matched 1:1 on top of the match it was paying, so the page showed
the same money twice (is_match_payment).

MONTHLY GIFTS (5 Dec 2026). A page can offer "Monthly" beside "Once" (`monthly`), with its own
amount buttons (`amounts`, `amounts_month`; blank = the charity's, from Page content). A monthly
gift is a Razorpay subscription (₹) or a Stripe subscription (USD). Each month's payment is its own
gift on the page, tied to it like a one-time gift, and `fundraiser_gifts.sub` names the
subscription so the organiser is emailed only for the first one, the supporters list shows the
giver once, and payments after the page's last day stop counting:
  - ₹: the subscription carries `notes.fundraiser`; the webhook merges the subscription's notes
    onto every payment, so link_from_notes sees each month's.
  - $: Stripe puts no metadata on a subscription's charges, so checkout.session.completed records
    the subscription's customer in `fundraiser_recurring` (Checkout makes a new customer per
    session), and on_stripe_charge ties that customer's later charges to the page.

PREVIEW. Every page has a `preview_key`; /give/f/<id>?preview=<key> draws a page that isn't live
yet as it will look, with a banner and the Give button off. The CRM shows the team that link.
"""
from __future__ import annotations

import base64
import binascii
import html
import io
import json
import re
import secrets
import traceback
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import giving
import giving_india
import webdb
from apierrors import Forbidden, UserError
from constants import NON_DONATION_TAGS, PENDING_SOURCES

STATUSES = ("pending", "live", "closed", "rejected")
CURRENCIES = {"INR": "india", "USD": "usa"}
DDL = (
    "CREATE TABLE IF NOT EXISTS fundraisers ("
    "fundraiser_id TEXT PRIMARY KEY, title TEXT, story TEXT, status TEXT, home TEXT, "
    "organiser_name TEXT, organiser_email TEXT, contact_id TEXT, "
    "goal_inr REAL, goal_usd REAL, ends_on TEXT, "
    "match_name TEXT, match_account_id TEXT, "
    "match_ratio_inr REAL, match_cap_inr REAL, match_per_gift_inr REAL, "
    "match_ratio_usd REAL, match_cap_usd REAL, match_per_gift_usd REAL, "
    "show_supporters TEXT, created_at TEXT, created_by TEXT, updated_at TEXT, "
    "reviewed_by TEXT, reviewed_at TEXT)",
    "CREATE TABLE IF NOT EXISTS fundraiser_gifts ("
    "ref TEXT PRIMARY KEY, fundraiser_id TEXT, donation_id TEXT, show_name TEXT, created_at TEXT)",
    "CREATE INDEX IF NOT EXISTS ix_fundraiser_gifts_fid ON fundraiser_gifts(fundraiser_id)",
    # one photo per page, re-encoded as a JPEG (EXIF, including any GPS position, dropped)
    "CREATE TABLE IF NOT EXISTS fundraiser_photos ("
    "fundraiser_id TEXT PRIMARY KEY, mime TEXT, data BLOB, updated_at TEXT)",
    # a monthly gift on a dollar page: the Stripe customer its later charges come from
    "CREATE TABLE IF NOT EXISTS fundraiser_recurring ("
    "sub TEXT PRIMARY KEY, fundraiser_id TEXT, customer TEXT, show_name TEXT, message TEXT, created_at TEXT)",
    "CREATE INDEX IF NOT EXISTS ix_fundraiser_recurring_cus ON fundraiser_recurring(customer)",
)
# Columns added after the first release, ALTERed in by ensure_tables().
LATER_COLUMNS = {"usd_follows_inr": "TEXT", "show_pitch": "TEXT", "message_for": "TEXT",
                 # 5 Dec 2026: the preview link, the page's own amount buttons, and "Monthly"
                 "preview_key": "TEXT", "amounts": "TEXT", "amounts_month": "TEXT", "monthly": "TEXT"}
GIFT_LATER_COLUMNS = {"message": "TEXT",     # the giver's message (28 Nov 2026)
                      "sub": "TEXT",         # the subscription, for a monthly gift (5 Dec 2026)
                      "gift_for": "TEXT"}   # whom a ₹ gift is for, e.g. the giver's child (14 Dec 2026)
AMOUNT_FIELDS = {"amounts": "once", "amounts_month": "month"}
FLAGS = ("show_supporters", "usd_follows_inr", "show_pitch", "monthly")
MAX_MESSAGE = 250
# The match ratios people can pick: amount matched per 1 given. A free-text box let "100" through
# (meant as 100%, read as 100:1: a ₹100 test gift showed ₹10,000 matched, 27 Nov 2026).
RATIOS = {0.0: "No match", 0.5: "1:2 (half of each gift)", 1.0: "1:1 (each gift doubled)",
          2.0: "2:1 (each gift tripled)", 3.0: "3:1 (each gift ×4)"}
# Only for pre-filling the dollar side from the rupee side ("same terms as rupees"). Editable.
INR_PER_USD = 88
MAX_GOAL = {"inr": 10_00_00_000, "usd": 1_000_000}
MAX_PHOTO_BYTES = 12 * 1024 * 1024
IST = ZoneInfo("Asia/Kolkata")
TEXT_FIELDS = {"title": 120, "story": 4000, "organiser_name": 100, "organiser_email": 120,
               "contact_id": 64, "ends_on": 10, "match_name": 120, "match_account_id": 64,
               "message_for": 60}   # whom givers' messages are for ("A message for Asha"); blank = organiser
NUM_FIELDS = ("goal_inr", "goal_usd", "match_ratio_inr", "match_cap_inr", "match_per_gift_inr",
              "match_ratio_usd", "match_cap_usd", "match_per_gift_usd")
EMAIL_RE = giving_india.EMAIL_RE
CITIZENSHIPS = ("India", "United States", "United Kingdom", "Canada", "Singapore",
                "United Arab Emirates", "Australia", "Other")


def ensure_tables() -> None:
    with webdb._conn() as c:
        for s in DDL:
            c.execute(s)
        have = {r[1] for r in c.execute("PRAGMA table_info(fundraisers)")}
        for col, typ in LATER_COLUMNS.items():
            if col not in have:
                c.execute(f"ALTER TABLE fundraisers ADD COLUMN {col} {typ}")
        have = {r[1] for r in c.execute("PRAGMA table_info(fundraiser_gifts)")}
        for col, typ in GIFT_LATER_COLUMNS.items():
            if col not in have:
                c.execute(f"ALTER TABLE fundraiser_gifts ADD COLUMN {col} {typ}")


def today() -> str:
    """Today in India: a page's last day to give runs to midnight IST."""
    return datetime.now(IST).date().isoformat()


def ended(f: dict) -> bool:
    return bool(f.get("ends_on")) and today() > f["ends_on"]


# ------------------------------------------------------------------ records
def _num(v) -> float:
    try:
        n = float(str(v if v is not None else "").replace(",", "").replace("₹", "").replace("$", "").strip() or 0)
    except ValueError:
        raise UserError(f"“{v}” isn't a number")
    if n < 0:
        raise UserError("Amounts can't be negative")
    return n


def _clean(values: dict) -> dict:
    """The editable fields of `values`, validated. Unknown keys are ignored."""
    out = {}
    for k, cap in TEXT_FIELDS.items():
        if k in values:
            out[k] = str(values[k] or "").strip()[:cap]
    for k in NUM_FIELDS:
        if k in values:
            out[k] = _num(values[k])
    if "home" in values:
        out["home"] = "usa" if values["home"] == "usa" else "india"
    for k in AMOUNT_FIELDS:
        if k in values:
            out[k] = str(values[k] or "").strip()[:80]
    for flag in FLAGS:
        if flag in values:
            out[flag] = "1" if values[flag] in (True, "1", 1, "true", "yes", "on") else ""
    if out.get("organiser_email") and not EMAIL_RE.match(out["organiser_email"]):
        raise UserError("The organiser's email doesn't look right")
    if out.get("ends_on"):
        try:
            datetime.strptime(out["ends_on"], "%Y-%m-%d")
        except ValueError:
            raise UserError("The last day to give must be a date")
    if out.get("match_account_id"):
        with webdb._conn() as c:
            if not c.execute("SELECT 1 FROM accounts WHERE account_id = ?", (out["match_account_id"],)).fetchone():
                raise UserError(f"No account {out['match_account_id']}: give the matching donor's account id (ACC-…)")
    return out


def _derive_usd(r: dict) -> dict:
    """“Same terms as rupees”: the dollar goal, caps and ratio follow the rupee side,
    converted at INR_PER_USD and rounded to whole dollars."""
    if r.get("usd_follows_inr") == "1":
        r["match_ratio_usd"] = float(r.get("match_ratio_inr") or 0)
        for k in ("goal", "match_cap", "match_per_gift"):
            r[f"{k}_usd"] = float(round(float(r.get(f"{k}_inr") or 0) / INR_PER_USD))
    return r


def _validate(r: dict, prev: dict | None = None) -> None:
    """The whole record, after edits are merged in. Messages are for the person editing."""
    if not (r.get("title") or "").strip():
        raise UserError("Give the fundraiser a title")
    home = "usa" if r.get("home") == "usa" else "india"
    sym = {"inr": "₹", "usd": "$"}
    if not float(r.get(f"goal_{'inr' if home == 'india' else 'usd'}") or 0):
        raise UserError(f"Set a goal in {'rupees' if home == 'india' else 'dollars'}")
    for c in ("inr",) if home == "india" else ("usd",):   # one charity, one currency per page
        goal, ratio = float(r.get(f"goal_{c}") or 0), float(r.get(f"match_ratio_{c}") or 0)
        cap, per = float(r.get(f"match_cap_{c}") or 0), float(r.get(f"match_per_gift_{c}") or 0)
        if goal > MAX_GOAL[c]:
            raise UserError(f"The {sym[c]} goal looks too large; check the number of zeros")
        if ratio not in RATIOS:
            raise UserError(f"Pick the {sym[c]} match ratio from the list (it is {ratio:g}:1 now)")
        if ratio and per and cap and per > cap:
            raise UserError(f"The {sym[c]} per-gift cap can't be more than the total match cap")
        if ratio and not (r.get("match_name") or "").strip():
            raise UserError("Name the matching donor: it is shown on the page")
    import fundraiser_page
    for k, freq in AMOUNT_FIELDS.items():   # blank = the charity's amounts (Page content)
        if (r.get(k) or "") != (prev or {}).get(k, None):
            r[k] = ", ".join(str(n) for n in fundraiser_page.parse_amounts(r.get(k), home, freq))
    if r.get("ends_on") and r["ends_on"] != (prev or {}).get("ends_on") and r["ends_on"] < today():
        raise UserError("The last day to give can't be in the past")


def _slug(title: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", re.sub(r"['’]", "", (title or "").lower())).strip("-")[:48].strip("-") or "fundraiser"
    with webdb._conn() as c:
        taken = {r[0] for r in c.execute(
            "SELECT fundraiser_id FROM fundraisers WHERE fundraiser_id = ? OR fundraiser_id LIKE ?",
            (base, base + "-%")).fetchall()}
    if base not in taken:
        return base
    n = 2
    while f"{base}-{n}" in taken:
        n += 1
    return f"{base}-{n}"


def get(fid: str) -> dict | None:
    ensure_tables()
    with webdb._conn() as c:
        r = c.execute("SELECT * FROM fundraisers WHERE fundraiser_id = ?", (str(fid or ""),)).fetchone()
    return dict(r) if r else None


def preview_key(f: dict) -> str:
    """The page's preview key, made on first use for pages from before previews (5 Dec 2026)."""
    if not f.get("preview_key"):
        key = secrets.token_urlsafe(12)
        with webdb._conn() as c:
            c.execute("UPDATE fundraisers SET preview_key = ? WHERE fundraiser_id = ? AND IFNULL(preview_key, '') = ''",
                      (key, f["fundraiser_id"]))
        f["preview_key"] = (get(f["fundraiser_id"]) or {}).get("preview_key") or key
    return f["preview_key"]


def previewing(f: dict, key: str) -> bool:
    """True when `key` opens this page's preview: a page waiting for review (or rejected). Once a
    page is live or closed, the page itself is what anyone sees."""
    return bool(key) and f.get("status") in ("pending", "rejected") and bool(f.get("preview_key")) \
        and secrets.compare_digest(str(key), f["preview_key"])


def create(values: dict, by: str, status: str = "pending") -> dict:
    """A new fundraiser. Title and a goal in the home currency are required."""
    ensure_tables()
    v = _clean(values)
    home = v.get("home") or "india"
    now = webdb.now_iso()
    row = {k: "" for k in TEXT_FIELDS} | {k: 0.0 for k in NUM_FIELDS} | {k: "" for k in AMOUNT_FIELDS} | {
        "show_supporters": "1", "show_pitch": "1", "monthly": "1", "home": home, **v, "usd_follows_inr": "",
        "preview_key": secrets.token_urlsafe(12),
        "status": status if status in STATUSES else "pending",
        "created_at": now, "created_by": by, "updated_at": now, "reviewed_by": "", "reviewed_at": ""}
    _validate(row)
    row["fundraiser_id"] = _slug(row["title"])
    cols = list(row)
    with webdb._conn() as c:
        c.execute(f"INSERT INTO fundraisers ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                  [row[k] for k in cols])
    webdb.log_change("fundraisers", row["fundraiser_id"], "create", by,
                     [{"field": "title", "old": "", "new": row["title"]}])
    return row


def update(fid: str, values: dict, by: str) -> dict:
    """Merge `values` into the fundraiser (only the fields sent change)."""
    prev = get(fid)
    if not prev:
        raise UserError("No such fundraiser")
    merged = _derive_usd({**prev, **_clean(values)})
    if (merged.get("home") or "india") != (prev.get("home") or "india") and _gift_rows([fid]).get(fid):
        raise UserError("This fundraiser already has gifts, so its charity (India or USA) can't change")
    _validate(merged, prev)
    v = {k: merged[k] for k in (*TEXT_FIELDS, *NUM_FIELDS, *AMOUNT_FIELDS, "home", *FLAGS)
         if k in merged and (k in NUM_FIELDS and float(prev.get(k) or 0) != float(merged[k] or 0)
                             or k not in NUM_FIELDS and str(prev.get(k) or "") != str(merged[k] or ""))}
    changes = [{"field": k, "old": str(prev.get(k) or ""), "new": str(x)} for k, x in v.items()]
    if not changes:
        return prev
    v["updated_at"] = webdb.now_iso()
    with webdb._conn() as c:
        c.execute(f"UPDATE fundraisers SET {', '.join(k + '=?' for k in v)} WHERE fundraiser_id = ?",
                  [*v.values(), fid])
    webdb.log_change("fundraisers", fid, "edit", by, changes)
    return get(fid)


def set_status(fid: str, status: str, by: str) -> dict:
    prev = get(fid)
    if not prev:
        raise UserError("No such fundraiser")
    if status not in STATUSES:
        raise UserError(f"Status must be one of {', '.join(STATUSES)}")
    with webdb._conn() as c:
        c.execute("UPDATE fundraisers SET status=?, reviewed_by=?, reviewed_at=?, updated_at=? "
                  "WHERE fundraiser_id=?", (status, by, webdb.now_iso(), webdb.now_iso(), fid))
    webdb.log_change("fundraisers", fid, "edit", by,
                     [{"field": "status", "old": prev.get("status") or "", "new": status}])
    return get(fid)


# ------------------------------------------------------------------ gifts → fundraisers
def link(ref: str, fid: str, donation_id: str = "", show_name: bool = False, message: str = "",
         sub: str = "", gift_for: str = "") -> bool:
    """Tie one payment (Razorpay payment id / Stripe PaymentIntent id) to a fundraiser, with the
    giver's message if they left one, `sub`, the subscription, for a monthly gift, and
    `gift_for`, whom the gift is for (a parent giving in a child's name; the page lists that name).
    Idempotent: a replay keeps an already-known donation id, message, subscription and gift_for."""
    if not ref or not fid or not get(fid):
        return False
    ensure_tables()
    message = " ".join(str(message or "").split())[:MAX_MESSAGE]
    gift_for = " ".join(str(gift_for or "").split())[:100]
    with webdb._conn() as c:
        c.execute("INSERT INTO fundraiser_gifts (ref, fundraiser_id, donation_id, show_name, message, sub, gift_for, "
                  "created_at) "
                  "VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(ref) DO UPDATE SET fundraiser_id=excluded.fundraiser_id, "
                  "show_name=excluded.show_name, donation_id=CASE WHEN excluded.donation_id != '' "
                  "THEN excluded.donation_id ELSE fundraiser_gifts.donation_id END, "
                  "message=CASE WHEN excluded.message != '' THEN excluded.message "
                  "ELSE IFNULL(fundraiser_gifts.message, '') END, "
                  "sub=CASE WHEN excluded.sub != '' THEN excluded.sub ELSE IFNULL(fundraiser_gifts.sub, '') END, "
                  "gift_for=CASE WHEN excluded.gift_for != '' THEN excluded.gift_for "
                  "ELSE IFNULL(fundraiser_gifts.gift_for, '') END",
                  (ref, fid, donation_id, "1" if show_name else "", message, sub or "", gift_for,
                   webdb.now_iso()))
    return True


def _yes(v) -> bool:
    return str(v or "").lower() in ("1", "yes", "true")


def link_from_notes(donation_id: str, payment_id: str, notes) -> bool:
    """A Razorpay payment whose notes name a fundraiser (set on the page's order)."""
    if not isinstance(notes, dict) or not notes.get("fundraiser"):
        return False
    return link(payment_id, str(notes["fundraiser"]), donation_id, _yes(notes.get("show_name")),
                notes.get("comments") or "", str(notes.get("subscription") or ""), notes.get("gift_for") or "")


def _pi_id(pi) -> str:
    return (pi.get("id") if isinstance(pi, dict) else pi) or ""


def on_stripe_charge(ch: dict) -> bool:
    """A Stripe charge: if its PaymentIntent came from a fundraiser page, record which donation
    it is. A retried payment (a failed charge, then a good one) ends on the good one. A charge
    from a monthly gift's customer (fundraiser_recurring) is tied to that page first."""
    pi = _pi_id(ch.get("payment_intent"))
    if not pi or not ch.get("id"):
        return False
    ensure_tables()
    good = ch.get("status") in ("succeeded", "pending")
    cus = _pi_id(ch.get("customer"))    # an id, or the expanded customer
    if cus:
        with webdb._conn() as c:
            known = c.execute("SELECT 1 FROM fundraiser_gifts WHERE ref = ?", (pi,)).fetchone()
            rec = None if known else c.execute("SELECT * FROM fundraiser_recurring WHERE customer = ?", (cus,)).fetchone()
        if rec:
            link(pi, rec["fundraiser_id"], "", rec["show_name"] == "1", rec["message"] or "", rec["sub"])
    with webdb._conn() as c:
        cur = c.execute("UPDATE fundraiser_gifts SET donation_id = ? WHERE ref = ? AND "
                        + ("1=1" if good else "donation_id = ''"), (f"DON-STRIPE-{ch['id']}", pi))
        return cur.rowcount > 0


def on_stripe_session(sess: dict, stripe_call) -> bool:
    """checkout.session.completed from a fundraiser page: record its PaymentIntent, then any
    charge Stripe has already made for it (the charge event may have come first). A monthly gift
    (a subscription session) records its customer instead, then ties that customer's charges."""
    meta = sess.get("metadata") or {}
    pi = _pi_id(sess.get("payment_intent"))
    sub, cus = _pi_id(sess.get("subscription")), _pi_id(sess.get("customer"))
    if meta.get("fundraiser") and sub and cus and get(meta["fundraiser"]):
        ensure_tables()
        with webdb._conn() as c:
            c.execute("INSERT OR IGNORE INTO fundraiser_recurring (sub, fundraiser_id, customer, show_name, message, "
                      "created_at) VALUES (?,?,?,?,?,?)",
                      (sub, meta["fundraiser"], cus, "1" if _yes(meta.get("show_name")) else "",
                       " ".join(str(meta.get("comments") or "").split())[:MAX_MESSAGE], webdb.now_iso()))
        for ch in sorted((stripe_call("GET", "/charges", params={"customer": cus}) or {}).get("data") or [],
                         key=lambda x: x.get("created") or 0):
            on_stripe_charge(ch)
        return True
    if not meta.get("fundraiser") or not pi:
        return False
    if not link(pi, meta["fundraiser"], "", _yes(meta.get("show_name")), meta.get("comments") or ""):
        return False
    for ch in sorted((stripe_call("GET", "/charges", params={"payment_intent": pi}) or {}).get("data") or [],
                     key=lambda x: x.get("created") or 0):
        on_stripe_charge(ch)
    return True


# ------------------------------------------------------------------ totals
def _counts(d: dict) -> bool:
    """A gift on the page counts once it is in the bank and not refunded / failed. (Unlike
    account_gifts.counts it does not wait for the donor to be put on an account.)"""
    return ((d.get("tag_type") or "") not in NON_DONATION_TAGS
            and not (d.get("source") or "").startswith(PENDING_SOURCES))


def is_match_payment(f: dict, r: dict) -> bool:
    """True when `r` is the matching donor's own gift in a currency the page matches: it pays the
    match rather than being matched (see THE MATCHER'S OWN GIFTS in the module docstring)."""
    acc = (f.get("match_account_id") or "").strip()
    if not acc or (r.get("account_id") or "") != acc:
        return False
    sfx = "usd" if (r.get("currency") or "").upper() == "USD" else "inr"
    return bool(float(f.get(f"match_ratio_{sfx}") or 0))


def matched(gifts: list[float], ratio: float, cap: float, per_gift: float) -> float:
    if not ratio:
        return 0.0
    eligible = sum(min(g, per_gift) if per_gift else g for g in gifts)
    m = eligible * ratio
    return round(min(m, cap) if cap else m, 2)


def _gift_rows(fids: list[str] | None = None) -> dict:
    """fundraiser_id → [donation rows on that page, each with show_name]."""
    ensure_tables()
    q = ("SELECT g.fundraiser_id, g.show_name, IFNULL(g.message, '') AS message, IFNULL(g.sub, '') AS sub, "
         "IFNULL(g.gift_for, '') AS gift_for, "
         "d.donation_id, d.date, "
         "d.amount, d.currency, d.donor_name, d.tag_type, d.source, IFNULL(d.account_id, '') AS account_id "
         "FROM fundraiser_gifts g "
         "JOIN donations d ON d.donation_id = g.donation_id")
    args: list = []
    if fids is not None:
        if not fids:
            return {}
        q += f" WHERE g.fundraiser_id IN ({','.join('?' * len(fids))})"
        args = fids
    out: dict = {}
    with webdb._conn() as c:
        for r in c.execute(q + " ORDER BY d.date DESC, d.donation_id DESC", args).fetchall():
            out.setdefault(r["fundraiser_id"], []).append(dict(r))
    return out


def _in_time(f: dict, r: dict) -> bool:
    """A monthly gift's payments count on the page up to its last day; later months still reach the
    charity, they just stop adding to this page (and to its match)."""
    return not (r.get("sub") and f.get("ends_on") and str(r.get("date") or "")[:10] > f["ends_on"])


def totals(f: dict, rows: list[dict]) -> dict:
    """Per currency: raised, matched, total, donors, goal, the match terms and what is left, and
    match_paid (what the matching donor has given on the page towards the match)."""
    out = {}
    rows = [r for r in rows if _in_time(f, r)]
    for cur, sfx in (("INR", "inr"), ("USD", "usd")):
        mine = [r for r in rows if (r.get("currency") or "").upper() == cur and _counts(r)]
        gifts = [float(r["amount"] or 0) for r in mine if not is_match_payment(f, r)]
        paid = round(sum(float(r["amount"] or 0) for r in mine if is_match_payment(f, r)), 2)
        ratio, cap, per = (float(f.get(f"match_{k}_{sfx}") or 0) for k in ("ratio", "cap", "per_gift"))
        m = matched(gifts, ratio, cap, per)
        raised = round(sum(gifts), 2)
        out[cur] = {"raised": raised, "matched": m, "total": round(raised + m, 2), "donors": len(gifts),
                    "goal": float(f.get(f"goal_{sfx}") or 0), "ratio": ratio, "cap": cap, "per_gift": per,
                    "match_left": round(max(0.0, cap - m), 2) if (ratio and cap) else None,
                    "match_paid": paid}
    return out


def supporters(rows: list[dict], n: int = 12, f: dict | None = None) -> list[dict]:
    """Donors who ticked "show my first name": first name, amount, currency, date, message.
    A gift made for someone else (gift_for, e.g. a parent giving for their child) shows that
    person's first name instead. With `f`, the matching donor's own gifts are left out: the
    match line names them."""
    out, subs = [], set()
    for r in rows:
        if f and is_match_payment(f, r):
            continue
        if r.get("show_name") == "1" and _counts(r) and not (r.get("sub") and r["sub"] in subs):
            subs.add(r.get("sub") or None)
            first = ((r.get("gift_for") or "").strip() or (r.get("donor_name") or "").strip()).split(" ")[0]
            out.append({"name": first or "A supporter", "amount": float(r["amount"] or 0),
                        "currency": (r.get("currency") or "").upper(), "date": r.get("date") or "",
                        "message": r.get("message") or "", "monthly": bool(r.get("sub"))})
        if len(out) >= n:
            break
    return out


# ------------------------------------------------------------------ CRM RPCs
def can_approve(user: str) -> bool:
    """Admins and Fundraising-team editors: the same rule as the Lists page
    (list_admin.can_edit). Anyone may propose a page; only they put it live, change its
    status, or edit a page once it has been approved."""
    import list_admin
    import server  # late: server imports this module
    return list_admin.can_edit(server._is_admin(user), server._is_active_member(user))


def _require_approver(user: str, what: str) -> None:
    if not can_approve(user):
        raise Forbidden(f"Only admins and the fundraising team can {what}")


def listFundraisers(user):
    """Every fundraiser with its totals, newest first."""
    ensure_tables()
    with webdb._conn() as c:
        fs = [dict(r) for r in c.execute("SELECT * FROM fundraisers ORDER BY created_at DESC").fetchall()]
    by = _gift_rows([f["fundraiser_id"] for f in fs])
    for f in fs:
        f["totals"] = totals(f, by.get(f["fundraiser_id"], []))
    return {"rows": fs, "can_approve": can_approve(user), "ratios": RATIOS, "inr_per_usd": INR_PER_USD,
            "today": today()}


def getFundraiser(user, fundraiser_id):
    f = get(fundraiser_id)
    if not f:
        raise UserError("No such fundraiser")
    rows = _gift_rows([f["fundraiser_id"]]).get(f["fundraiser_id"], [])
    import server  # late: server imports this module
    import fundraiser_page
    home = "usa" if f.get("home") == "usa" else "india"
    pitch = fundraiser_page.pitch(home)
    url = f"{server.WEB_BASE_URL}/give/f/{f['fundraiser_id']}"
    return {"fundraiser": f, "totals": totals(f, rows), "gifts": rows,
            "url": url, "preview_url": f"{url}?preview={preview_key(f)}" if f.get("status") in ("pending", "rejected") else "",
            "default_amounts": {"amounts": pitch["amounts_once"], "amounts_month": pitch["amounts_month"]
                                or fundraiser_page.DEFAULTS[home]["amounts_month"]},
            "can_approve": can_approve(user),
            "photo": photo_data_url(f["fundraiser_id"]), "ratios": RATIOS, "inr_per_usd": INR_PER_USD,
            "today": today()}


def saveFundraiser(user, fundraiser_id, values):
    """Create (fundraiser_id blank → status pending) or edit; only the fields sent change."""
    values = values or {}
    if not fundraiser_id:
        return {"fundraiser": create(values, user, status="pending")}
    f = get(fundraiser_id)
    if f and f.get("status") != "pending":
        _require_approver(user, "edit a fundraiser that has been approved")
    return {"fundraiser": update(fundraiser_id, values, user)}


def setFundraiserStatus(user, fundraiser_id, status):
    """Approve (live), close, reject, or send back to pending. Admins + fundraising team.
    Approving a page emails its organiser the link, from the approver's own mailbox."""
    _require_approver(user, "approve, close or reject a fundraiser")
    prev = get(fundraiser_id) or {}
    f = set_status(fundraiser_id, status, user)
    out = {"fundraiser": f}
    if status == "live" and prev.get("status") == "pending" and f.get("organiser_email"):
        out.update(_email_organiser(user, f))
    return out


def _email_organiser(user: str, f: dict) -> dict:
    """“Your page is live”, sent as the approver (their Gmail token, like receipts). Never fails
    the approval: if the mailbox can't send, the result says so and the team sends the link."""
    import email_common
    import server
    url = f"{server.WEB_BASE_URL}/give/f/{f['fundraiser_id']}"
    first = (f.get("organiser_name") or "").split(" ")[0] or "there"
    body = (f"<p>Hi {html.escape(first)},</p><p>Your fundraiser <b>{html.escape(f.get('title') or '')}</b> "
            f"for Avanti Fellows is live:</p><p><a href=\"{url}\">{url}</a></p><p>Share the link with "
            "friends and family. Every gift goes straight to Avanti Fellows, and the page shows what you "
            "have raised as gifts come in.</p><p>You'll get an email each time someone gives, and a summary "
            "on evenings with new gifts.</p><p>Thank you for doing this.</p>")
    try:
        res = email_common.send_gmail(user, to=f["organiser_email"], subject="Your fundraiser page is live",
                                      html_body=body, reply_to=user, from_name="Avanti Fellows",
                                      token_slug=server._token_slug(user))
    except Exception as e:  # noqa: BLE001 — the approval stands either way
        print(f"[fundraisers] organiser email failed: {e}")
        return {"emailed": False, "email_error": "Couldn't send from your mailbox; send the link by hand"}
    if isinstance(res, dict) and res.get("skipped"):
        return {"emailed": False, "email_error": "Email is off on this server"}
    webdb.log("fundraisers", f["fundraiser_id"], "edit", f"emailed the organiser {f['organiser_email']}", user)
    return {"emailed": True}


def setFundraiserPhoto(user, fundraiser_id, data_url):
    """Set (a data: URL of an image) or remove ("") the page's photo. Same rule as editing."""
    f = get(fundraiser_id)
    if not f:
        raise UserError("No such fundraiser")
    if f.get("status") != "pending":
        _require_approver(user, "change the photo of a fundraiser that has been approved")
    save_photo(fundraiser_id, data_url or "")
    webdb.log("fundraisers", fundraiser_id, "edit", "photo " + ("set" if data_url else "removed"), user)
    return {"photo": photo_data_url(fundraiser_id)}


# ------------------------------------------------------------------ photos
def save_photo(fid: str, data_url: str) -> None:
    """A data: URL from the browser → a JPEG at most 1600px on its long side, EXIF dropped."""
    ensure_tables()
    if not data_url:
        with webdb._conn() as c:
            c.execute("DELETE FROM fundraiser_photos WHERE fundraiser_id = ?", (fid,))
        return
    jpeg = _jpeg(data_url)
    with webdb._conn() as c:
        c.execute("INSERT INTO fundraiser_photos (fundraiser_id, mime, data, updated_at) VALUES (?,?,?,?) "
                  "ON CONFLICT(fundraiser_id) DO UPDATE SET mime=excluded.mime, data=excluded.data, "
                  "updated_at=excluded.updated_at", (fid, "image/jpeg", jpeg, webdb.now_iso()))


def _jpeg(data_url: str) -> bytes:
    m = re.match(r"^data:image/[\w.+-]+;base64,(.*)$", data_url, re.S)
    if not m:
        raise UserError("That file isn't an image")
    try:
        raw = base64.b64decode(m.group(1), validate=False)
    except (binascii.Error, ValueError):
        raise UserError("That image couldn't be read")
    if len(raw) > MAX_PHOTO_BYTES:
        raise UserError("That photo is too large (12 MB at most)")
    from PIL import Image, ImageOps, UnidentifiedImageError
    try:
        im = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
        im = im.convert("RGB")
        im.thumbnail((1600, 1600))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise UserError("That image couldn't be read; try a JPEG or PNG")
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=82, optimize=True)
    return buf.getvalue()


def photo(fid: str) -> dict | None:
    ensure_tables()
    with webdb._conn() as c:
        r = c.execute("SELECT mime, data, updated_at FROM fundraiser_photos WHERE fundraiser_id = ?",
                      (fid,)).fetchone()
    return dict(r) if r else None


def photo_data_url(fid: str) -> str:
    p = photo(fid)
    return f"data:{p['mime']};base64,{base64.b64encode(p['data']).decode()}" if p else ""


# ------------------------------------------------------------------ public pages
def _money(cur: str, n: float) -> str:
    if cur == "INR":
        return giving_india._inr(round(n))
    return f"${round(n):,}"


def _date(d: str) -> str:
    try:
        return datetime.strptime(d, "%Y-%m-%d").strftime("%-d %B %Y")
    except ValueError:
        return d


def _ratio(r: float) -> str:
    return {1.0: "1:1", 2.0: "2:1", 0.5: "50%"}.get(r, f"{r:g}:1")


def _brand(f: dict) -> dict:
    return giving_india._brand() if (f.get("home") or "india") == "india" else giving.USA_BRAND


_CSS = """<style>
  .tot {{ display:grid; grid-template-columns:repeat(3,1fr); gap:10px; }}
  .tot .k {{ font-size:12px; color:{MUTED}; font-weight:600; }}
  .tot .v {{ font-size:22px; font-weight:800; font-variant-numeric:tabular-nums; }}
  .frbar {{ display:flex; height:14px; border-radius:99px; background:{LINE}; overflow:hidden; margin:14px 0 6px; }}
  .frbar i {{ display:block; height:100%; }} .frbar .r {{ background:{AMBER}; }}
  .frbar .m {{ background:#F6B61C; }}
  .meta {{ display:flex; justify-content:space-between; gap:8px; flex-wrap:wrap; font-size:13px; color:{MUTED}; }}
  .story {{ white-space:pre-line; margin:14px 0 6px; }}
  .ent {{ display:grid; grid-template-columns:1fr 1fr; gap:8px; }}
  .info {{ background:#EAF2FC; color:#1D4E80; border-radius:8px; padding:10px 12px; font-size:14px; margin:0 0 12px; }}
  .sup {{ list-style:none; padding:0; margin:0; }}
  .sup li {{ display:flex; justify-content:space-between; padding:8px 0; border-bottom:1px solid {LINE}; font-size:14px; }}
  select {{ display:block; width:100%; margin-top:4px; font:inherit; font-size:16px; color:{INK};
    border:1px solid {LINE}; border-radius:8px; background:#fff; padding:10px 12px; }}
  h2 {{ font-size:18px; margin:26px 0 8px; }}
  .hero {{ display:block; width:100%; max-height:360px; object-fit:cover; border-radius:12px; margin-top:20px; }}
</style>""".format(MUTED=giving.MUTED, LINE=giving.LINE, AMBER=giving.AMBER, INK=giving.INK)


def page_html(f: dict, rows: list[dict], preview: str = "") -> str:
    """The public page (fundraiser_page.py draws it), or a holding page before approval. With the
    page's preview key, a page not yet live is drawn as it will look (previewing)."""
    import fundraiser_page
    status = f.get("status")
    if previewing(f, preview):
        ph = photo(f["fundraiser_id"])
        return fundraiser_page.page_html(f, rows, totals(f, rows), [], ph["updated_at"] or "x" if ph else None,
                                         False, "", preview=preview)
    if status not in ("live", "closed"):
        return giving._page("Fundraiser", """<h1>This fundraiser isn't open yet.</h1>
  <p class="lede">The Avanti Fellows team reviews each new fundraiser page before it goes live,
    usually within a day. Please check back soon.</p>""", _brand(f))
    ph = photo(f["fundraiser_id"])
    closed = status != "live" or ended(f)
    ends = f"Gifts close at the end of {_date(f['ends_on'])} (India time)." if f.get("ends_on") and not closed else ""
    sup = supporters(rows, f=f) if f.get("show_supporters") == "1" else []
    return fundraiser_page.page_html(f, rows, totals(f, rows), sup, ph["updated_at"] or "x" if ph else None,
                                     closed, ends)


def checkout(f: dict, form: dict, base_url: str) -> tuple[dict, int]:
    """(JSON, status) for the page's give form: Razorpay Checkout options for ₹, an embedded
    Stripe Checkout Session for $. The general donate pages (give_home.py) pass a stand-in `f`
    with no fundraiser_id, its own `_base` (where Stripe returns) and `_desc`: the gift is then
    an ordinary gift to the charity, tied to no page."""
    if f.get("status") != "live" or ended(f):
        return {"error": "This fundraiser isn't taking gifts."}, 400
    fid, show = f["fundraiser_id"], _yes(form.get("show_name")) and f.get("show_supporters") == "1"
    desc = (f.get("_desc") or f"Gift via fundraiser: {f.get('title') or fid}")[:200]
    import fundraiser_page
    home = "usa" if f.get("home") == "usa" else "india"
    freq = "month" if form.get("frequency") == "month" else "once"
    if freq == "month" and not fundraiser_page.gift_amounts(f, home)["month"]:
        return {"error": "This page takes one-time gifts only."}, 400
    if home == "india":
        if form.get("citizen") != "yes":
            import fundraiser_page
            return {"error": "This page can only accept gifts from Indian citizens. You may wish to give to "
                             "Avanti Fellows USA, a separate US nonprofit, instead.",
                    "redirect": fundraiser_page.AF_USA_DONATE}, 400
        d, error, field = giving_india.check({**form, "citizen": "yes"})
        paise = giving_india.parse_amount(form.get("amount") or "", freq)
        if not error and paise is None:
            error, field = f"Please choose an amount between {fundraiser_page._range(home, freq)}.", "amount"
        if error:   # `field` lets the form show the message beside that input
            return giving_india.error_json(error, field), 400
        notes = {**giving_india._notes(d, freq), **({"fundraiser": fid, "show_name": "1" if show else ""} if fid else {})}
        if freq == "month":   # a Razorpay subscription; its notes reach every month's payment
            sub = giving_india._subscription(freq, paise, d, notes)
            return {"key": giving_india._keys()[0], "name": giving_india.ORG, "description": f"Monthly: {desc}"[:200],
                    "subscription_id": sub["id"], "notes": notes,
                    "prefill": {k: v for k, v in (("name", d["name"]), ("email", d["email"]),
                                                  ("contact", d["phone"])) if v},
                    "theme": {"color": giving.AMBER}}, 200
        order = giving_india._rzp("POST", "/orders", {"amount": paise, "currency": "INR",
                                                      "receipt": f"fr-{secrets.token_hex(8)}", "notes": notes})
        return {"key": giving_india._keys()[0], "name": giving_india.ORG, "description": desc,
                "order_id": order["id"], "amount": paise, "currency": "INR", "notes": notes,
                "prefill": {k: v for k, v in (("name", d["name"]), ("email", d["email"]),
                                              ("contact", d["phone"])) if v},
                "theme": {"color": giving.AMBER}}, 200
    cents = giving.parse_amount(form.get("amount") or "")
    if cents is None:
        return giving_india.error_json(f"Please choose an amount between ${giving.MIN_USD} and "
                                       f"${giving.MAX_USD:,}.", "amount"), 400
    p = giving.checkout_params(freq, cents, base_url, embedded=True)
    p.update({"return_url": f"{base_url}{f.get('_base') or '/give/f/' + fid}/thanks?session_id={{CHECKOUT_SESSION_ID}}",
              "metadata[fundraiser]": fid, "metadata[show_name]": "1" if show else "",
              "metadata[comments]": " ".join(str(form.get("comments") or "").split())[:MAX_MESSAGE]})
    if freq == "once":
        p.update({"payment_intent_data[metadata][fundraiser]": fid, "payment_intent_data[description]": desc})
    else:         # a subscription: its charges carry no metadata, so the session ties its customer (on_stripe_session)
        p.update({"subscription_data[metadata][fundraiser]": fid, "subscription_data[description]": f"Monthly: {desc}"[:200]})
    email = str(form.get("email") or "").strip()
    if EMAIL_RE.match(email):
        p["customer_email"] = email
    sess = giving._stripe("POST", "/checkout/sessions", data=p)
    import stripe_fc
    return {"client_secret": sess["client_secret"], "publishable_key": stripe_fc.publishable_key()}, 200


def start_html(error: str = "", done: dict | None = None, who: dict | None = None) -> str:
    if done:
        body = f"""<h1>Thank you. Your page is with our team.</h1>
  <div class="card"><b>{html.escape(done['title'])}</b><br>
    <span class="note">Its address will be {html.escape('/give/f/' + done['fundraiser_id'])}</span></div>
  <p class="lede">We review each page before it goes live, usually within a day, and email you
    when it does.</p>"""
        return giving._page("Fundraiser submitted", body, giving_india._brand())
    who = who or {}
    opts = "".join(f"<option>{c}</option>" for c in CITIZENSHIPS)
    err = f'<div class="err" role="alert">{html.escape(error)}</div>' if error else ""
    body = f"""{_CSS}<h1>Start a fundraiser</h1>
  <p class="lede">Raise money for Avanti Fellows with your own page: a birthday, a run, an office
    drive. Gifts go straight to Avanti Fellows, never to you. The team reviews each page before it goes live.</p>
  {err}
  <form method="post" action="/give/start">
    <label class="field">Your name<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><input name="organiser_name" required maxlength="100" value="{html.escape(who.get('name') or '')}"></label>
    <p class="note" style="margin-top:0">Signed in as <b>{html.escape(who.get('email') or '')}</b>: we email you there about
      your page. <a href="/give/signout">Not you?</a></p>
    <label class="field">Your citizenship<select name="citizenship">{opts}</select></label>
    <p class="note" style="margin-top:0">If you are an Indian citizen, your page raises rupees for Avanti Fellows (India)
      and can take gifts only from Indian citizens. Otherwise it raises dollars for Avanti Fellows USA, a separate US
      nonprofit.</p>
    <label class="field">Page title<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><input name="title" required maxlength="120" placeholder="My 30th birthday for Avanti"></label>
    <label class="field">Your goal (₹ if you chose India, else $)<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><input name="goal" type="number" min="1" step="1"
      max="100000000" inputmode="numeric" required placeholder="50000"></label>
    <label class="field">Why you're raising<textarea name="story" rows="6" maxlength="4000"></textarea></label>
    <label class="field">A photo for the page (optional)<input type="file" id="photo-file" accept="image/*"></label>
    <img id="photo-preview" class="hero" alt="" hidden>
    <input type="hidden" name="photo" id="photo">
    <label class="field">Last day to give (optional)<input name="ends_on" type="date" min="{today()}"></label>
    <label class="check"><input type="checkbox" name="agree" value="yes" required><span>Donations go to
      Avanti Fellows, not to me, and the team may contact me about this page.</span></label>
    <button type="submit">Submit for review</button>
  </form>
<script>
  // Shrink the photo in the browser (long side 1600px) so the form stays small; the server
  // re-encodes it anyway and drops the photo's location data.
  document.getElementById("photo-file").addEventListener("change", e => {{
    const file = e.target.files[0]; if (!file) return;
    const img = new Image(), url = URL.createObjectURL(file);
    img.onload = () => {{
      const k = Math.min(1, 1600 / Math.max(img.width, img.height)), c = document.createElement("canvas");
      c.width = Math.round(img.width * k); c.height = Math.round(img.height * k);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      const data = c.toDataURL("image/jpeg", 0.85);
      document.getElementById("photo").value = data;
      const p = document.getElementById("photo-preview"); p.src = data; p.hidden = false;
      URL.revokeObjectURL(url);
    }};
    img.src = url;
  }});
</script>"""
    return giving._page("Start a fundraiser", body, giving_india._brand())


def submit_start(form: dict) -> tuple[dict | None, str]:
    """The /give/start form → a pending fundraiser, or an error to show."""
    if form.get("agree") != "yes":
        return None, "Please tick the box to confirm donations go to Avanti Fellows."
    if not (form.get("organiser_name") or "").strip():
        return None, "Please enter your name."
    if not EMAIL_RE.match((form.get("organiser_email") or "").strip()):
        return None, "Please enter a valid email address."
    home = "india" if form.get("citizenship") == "India" else "usa"
    try:
        goal = _num(form.get("goal"))
        vals = {k: form.get(k, "") for k in ("organiser_name", "organiser_email", "title", "story", "ends_on")}
        vals.update(home=home, **{("goal_inr" if home == "india" else "goal_usd"): goal})
        if form.get("photo"):
            _jpeg(form["photo"])                    # a bad image is refused before the page exists
        f = create(vals, by=f"public:{(form.get('organiser_email') or '').strip().lower()}")
        if form.get("photo"):
            save_photo(f["fundraiser_id"], form["photo"])
        return f, ""
    except UserError as e:
        return None, str(e)


def thanks_html(f: dict, paid=None, session: dict | None = None) -> str:
    fid = html.escape(f["fundraiser_id"])
    back = f'<p class="note"><a href="/give/f/{fid}">Back to the fundraiser</a></p>'
    if paid is False:
        body = f"<h1>We couldn't confirm your payment here.</h1><p class=\"lede\">If money left your account, your gift has reached us and a receipt will follow by email.</p>{back}"
    elif session and session.get("payment_status") == "unpaid":
        body = f"<h1>Thank you.</h1><p class=\"lede\">Your bank transfer is processing. It usually clears in about four business days, and it shows on the page once it does.</p>{back}"
    else:
        body = f"<h1>Thank you.</h1><div class=\"card\">Your gift to <b>{html.escape(f.get('title') or '')}</b> has been received.</div><p class=\"lede\">Your receipt will follow by email. The page's total updates within a few minutes.</p>{back}"
    return giving._page("Thank you", body, _brand(f))


# ------------------------------------------------------------------ routes
def _router():
    from urllib.parse import parse_qs

    from fastapi.responses import HTMLResponse, JSONResponse
    r = APIRouter()
    nostore = {"Cache-Control": "no-store"}

    def _missing():
        return HTMLResponse(giving._page("Not found", "<h1>We couldn't find that fundraiser.</h1>",
                                         giving_india._brand()), status_code=404, headers=nostore)

    import give_home

    @r.get("/give/start", response_class=HTMLResponse)
    def give_start(req: Request):
        who = give_home.signed_in(req)
        if not who:
            return HTMLResponse(give_home.signin_html(), headers=nostore)
        return HTMLResponse(start_html(who=who), headers=nostore)

    @r.post("/give/start")
    async def give_start_post(req: Request):
        import server
        if not server._donor_rate_ok(req, limit=10):
            return HTMLResponse("Too many requests — try again shortly.", status_code=429)
        who = give_home.signed_in(req)
        if not who:
            return HTMLResponse(give_home.signin_html(), status_code=401, headers=nostore)
        form = {k: v[0] for k, v in parse_qs((await req.body()).decode("utf-8", "replace")).items()}
        form["organiser_email"] = who["email"]        # the address Google verified, never a typed one
        done, error = submit_start(form)
        if error:
            return HTMLResponse(start_html(error, who=who), status_code=400, headers=nostore)
        return HTMLResponse(start_html(done=done), headers=nostore)

    @r.get("/give/f/{fid}", response_class=HTMLResponse)
    def give_fundraiser(fid: str, preview: str = ""):
        f = get(fid)
        if not f or f.get("status") == "rejected" and not previewing(f, preview):
            return _missing()
        h = dict(nostore, **({"X-Robots-Tag": "noindex"} if preview else {}))
        return HTMLResponse(page_html(f, _gift_rows([fid]).get(fid, []), preview), headers=h)

    import fundraiser_page
    fundraiser_page.install_routes(r)
    give_home.install_routes(r)

    @r.get("/give/f/{fid}/photo")
    def give_fundraiser_photo(fid: str, preview: str = ""):
        from fastapi.responses import Response
        f, p = get(fid), photo(fid)
        if not f or not p or f.get("status") not in ("live", "closed") and not previewing(f, preview):   # unreviewed photos stay private
            return Response(status_code=404)
        return Response(p["data"], media_type=p["mime"],
                        headers={"Cache-Control": "private, no-store" if preview else "public, max-age=300"})

    @r.get("/give/f/{fid}/share.jpg")
    def give_fundraiser_share(fid: str):
        """The page's photo as a 1200×630 link-preview image (fundraiser_page.share_jpeg)."""
        from fastapi.responses import Response
        import fundraiser_page as fp
        f, p = get(fid), photo(fid)
        if not f or not p or f.get("status") not in ("live", "closed"):
            return Response(status_code=404)
        return Response(fp.share_jpeg(p["data"]), media_type="image/jpeg",
                        headers={"Cache-Control": "public, max-age=86400"})

    @r.post("/give/f/{fid}/checkout")
    async def give_fundraiser_checkout(fid: str, req: Request):
        import server
        if not server._donor_rate_ok(req, limit=20):
            return JSONResponse({"error": "Too many requests — try again shortly."}, status_code=429)
        f = get(fid)
        if not f:
            return JSONResponse({"error": "No such fundraiser."}, status_code=404)
        try:
            form = await req.json()
        except ValueError:
            form = {}
        try:
            out, code = checkout(f, form if isinstance(form, dict) else {}, server.WEB_BASE_URL)
        except Exception as e:  # noqa: BLE001
            print(f"[give/f] checkout failed: {e}")
            traceback.print_exc()
            return JSONResponse({"error": "We couldn't open the payment window just now. "
                                          "Please try again in a minute."}, status_code=502)
        return JSONResponse(out, status_code=code, headers=nostore)

    @r.get("/give/f/{fid}/thanks", response_class=HTMLResponse)
    def give_fundraiser_thanks(fid: str, paid: str = "", session_id: str = ""):
        f = get(fid)
        if not f:
            return _missing()
        sess = None
        if session_id.startswith("cs_"):
            try:
                sess = giving._stripe("GET", f"/checkout/sessions/{session_id}")
            except Exception:  # noqa: BLE001 — a thank-you never fails over a lookup
                traceback.print_exc()
        return HTMLResponse(thanks_html(f, {"1": True, "0": False}.get(paid), sess), headers=nostore)

    return r


router = _router()
