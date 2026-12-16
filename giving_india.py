"""Public giving page for AF India — Razorpay, straight into the CRM. The rupee twin of
giving.py (the AF USA / Stripe page), sharing its page shell.

  /give/india            the page: one-time, monthly or annual, in INR
  /give/india/checkout/session  POST (JSON) → a Razorpay Order (one-time) or Subscription
                         (monthly / annual); the page opens Razorpay Checkout over itself,
                         so the donor never leaves it
  /give/india/verify     POST (JSON) → checks Checkout's payment signature
  /give/india/checkout   POST → a Payment Link or Subscription → 303 to Razorpay's hosted
                         page (the no-JavaScript fallback)
  /give/india/thanks     where a one-time payment link sends the donor back
  /give/india/webhook    Razorpay → CRM: each paid gift becomes a donations row; a replayed
                         delivery is a no-op (webhook_replay.py)

Razorpay hosts the payment page (UPI, cards, netbanking) and runs the recurring debits
(UPI Autopay, card and bank mandates). A subscription needs a Razorpay plan per amount and
period; those are made on first use and remembered in app_config.

Indian citizens only. Avanti Fellows is FCRA-registered, and foreign contributions may
only be received in the FCRA-designated account; Razorpay settles to the domestic one. So
the donor must confirm they are an Indian citizen, and anyone else is sent to the AF USA
page. Turning off international payments in the Razorpay dashboard backs this up.

Into the CRM: the webhook re-fetches the payment and writes it through
razorpay_api_import (`_to_row` + `upsert`), the same path as the money chain's
razorpay_pull, so a gift is DON-RAZORPAY-<payment> whichever route sees it first. The
donor's name and how often the gift repeats travel in Razorpay `notes`, set on the link
or subscription and merged onto the payment here. PAN and address are required: the
80G receipt and Form 10BD need them for every donor. They are stored in the admin-only
donation_pan table (donation_pan.py), never in donations.notes.
"""
from __future__ import annotations

import base64
import functools
import hashlib
import hmac
import html
import io
import json
import os
import re
import secrets
import traceback

import requests
from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import giving
import donation_pan
import razorpay_api_import
import receipts
import webdb

RAZORPAY_API = "https://api.razorpay.com/v1"
FREQS = giving.FREQS
# Monthly and annual gifts run on Razorpay Subscriptions, which is not switched on for our
# Razorpay account (Dec 2026: the test key gets 401 on /plans and /subscriptions; the live
# dashboard shows no Subscriptions product). Until Razorpay enables it, every ₹ form offers
# one-time gifts only and the checkouts refuse the rest. Flip to True once it is on.
RECURRING = False
ONE_TIME_ONLY = "Monthly and annual gifts aren't available just now. Please make a one-time gift."


def offered() -> dict:
    """The frequencies a ₹ form offers now: {key: label}."""
    return FREQS if RECURRING else {"once": FREQS["once"]}

MIN_INR = 100
MAX_INR = {"once": 500_000, "month": 100_000, "year": 100_000}
PRESETS = {"once": [1000, 2500, 5000, 10000], "month": [500, 1000, 2500, 5000],
           "year": [5000, 10000, 25000, 50000]}
DEFAULT_PICK = {"once": 2500, "month": 1000, "year": 10000}
PERIOD = {"month": "monthly", "year": "yearly"}
TOTAL_COUNT = {"month": 120, "year": 10}   # Razorpay needs an end: ten years either way
PAN_RE = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ORG = "Avanti Fellows"
ORG_EMAIL = "contact@avantifellows.org"
ORG_PAN = "AACTA7882Q"


@functools.lru_cache(maxsize=1)
def _mark_uri() -> str:
    """The sunburst alone, cropped from the AF USA logo (whose wordmark says "USA")."""
    from PIL import Image
    im = Image.open(io.BytesIO(base64.b64decode(receipts._LOGO_PNG_B64))).crop((0, 0, 140, 140))
    buf = io.BytesIO()
    im.save(buf, format="PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def _brand() -> dict:
    return {"name": ORG,
            "logo": f'<img class="mark" src="{_mark_uri()}" alt="{ORG}">',
            "foot": (f"{ORG} is a charitable trust registered in India (PAN {ORG_PAN}). Gifts are "
                     "eligible for a tax deduction under section 80G of the Income Tax Act. "
                     "Payments are processed securely by Razorpay.<br>Questions? "
                     f'<a href="mailto:{ORG_EMAIL}">{ORG_EMAIL}</a> · '
                     '<a href="/privacy/india">Privacy</a> · <a href="/terms/india">Terms</a>')}


# ------------------------------------------------------------------ Razorpay calls
def _keys() -> tuple[str, str]:
    """(key_id, key_secret). Off prod only TEST keys are accepted, so staging can't open
    a live payment page."""
    kid, ksec = razorpay_api_import._load_keys()
    import server  # late: server imports this module
    prod = server._is_prod()
    if not prod and not kid.startswith("rzp_test_"):
        raise RuntimeError("India giving needs a Razorpay TEST key outside production")
    return kid, ksec


def _rzp(method: str, path: str, body: dict | None = None) -> dict:
    r = requests.request(method, f"{RAZORPAY_API}{path}", auth=_keys(), json=body, timeout=20)
    if not r.ok:
        raise RuntimeError(f"Razorpay {path} {r.status_code}: {r.text[:300]}")
    return r.json()


def parse_amount(raw, freq: str) -> int | None:
    """Rupees from the form → paise, or None if outside MIN_INR..MAX_INR[freq]."""
    try:
        inr = round(float(str(raw).replace(",", "").replace("₹", "").strip()), 2)
    except ValueError:
        return None
    return int(round(inr * 100)) if MIN_INR <= inr <= MAX_INR[freq] else None


# Shown after a missing name, PAN or address, so the donor knows why we ask (s.337 of the
# Income-tax Act, 2025, ex s.115BBC: a gift with no donor name and address on record is an
# "anonymous donation"; the PAN goes in the donations statement that makes 80G claimable).
WHY_WE_ASK = (" Why we ask: Indian tax law requires us to keep a record of every donor's name and address, "
              "and your PAN lets us report your gift to the Income Tax Department, which is what allows you "
              "to claim the 80G tax deduction. We keep these details private and use them only for your "
              "receipt and that report.")


def check(form: dict) -> tuple[dict, str, str]:
    """The donor fields → (clean, error, field): `field` names the form input the error is about
    ("" when there is no error), so a form can show the message beside it. Name, email and address
    are always required: a gift whose donor's name and address aren't on record is an "anonymous
    donation", taxed under s.115BBC. PAN is required too (28 Nov 2026): every gift gets an
    80G receipt and goes in Form 10BD. Mobile and comments are optional; email is how we reach the
    donor. The error here is the short one; WHY_FIELDS take WHY_WE_ASK after it (validate)."""
    d = {"name": (form.get("name") or "").strip()[:100],
         "email": (form.get("email") or "").strip()[:120],
         "phone": re.sub(r"[^\d+]", "", form.get("phone") or "")[:15],
         "pan": (form.get("pan") or "").strip().upper(),
         "address": " ".join((form.get("address") or "").split())[:250],
         "comments": " ".join((form.get("comments") or "").split())[:250],
         # whom the gift is for, when a parent gives in a child's name (14 Dec 2026): the receipt
         # names the PAN holder, this keeps the child's name with the gift
         "gift_for": " ".join((form.get("gift_for") or "").split())[:100],
         "citizen": form.get("citizen") == "yes"}
    if not d["citizen"]:
        return d, ("This page is for Indian citizens only. If you are not one, please give "
                   "through Avanti Fellows USA instead (link below)."), "citizen"
    if not d["name"]:
        return d, "Please enter your full name.", "name"
    if not EMAIL_RE.match(d["email"]):
        return d, "Please enter a valid email address.", "email"
    if not PAN_RE.match(d["pan"]):
        return d, "Please enter your PAN, like ABCDE1234F.", "pan"
    if len(d["address"]) < 10:
        return d, "Please enter your full address, with PIN code.", "address"
    return d, "", ""


WHY_FIELDS = ("name", "pan", "address")


def validate(form: dict) -> tuple[dict, str]:
    """check() with the reason we ask appended to a missing name, PAN or address: the one-line
    error the no-JavaScript page shows."""
    d, error, field = check(form)
    return d, error + (WHY_WE_ASK if field in WHY_FIELDS else "")


def error_json(error: str, field: str = "") -> dict:
    """An in-page form's error: the message, the input it is about, and (for name, PAN and
    address) why we ask, which the form shows on its own line under the message."""
    return {"error": error, "field": field, "why": WHY_WE_ASK.strip() if field in WHY_FIELDS else ""}


def _notes(d: dict, freq: str) -> dict:
    return {"source": "crm-give", "giving_frequency": freq, "name": d["name"],
            "indian_citizen": "yes", "pan": d["pan"], "address": d["address"],
            **({"comments": d["comments"]} if d.get("comments") else {}),
            **({"gift_for": d["gift_for"]} if d.get("gift_for") else {})}


def _plan_id(freq: str, paise: int) -> str:
    """One Razorpay plan per (period, amount), made on first use and remembered."""
    # keyed by mode too: staging's DB is refreshed from prod, and a live plan id
    # doesn't exist under a test key (or the other way round)
    mode = "test" if _keys()[0].startswith("rzp_test_") else "live"
    key = f"razorpay_give_plan_{mode}_{freq}_{paise}"
    pid = webdb.config_get(key)
    if pid:
        return pid
    label = FREQS[freq]
    plan = _rzp("POST", "/plans", {
        "period": PERIOD[freq], "interval": 1,
        "item": {"name": f"{label} gift to {ORG}", "amount": paise, "currency": "INR"},
        "notes": {"source": "crm-give"}})
    webdb.config_set(key, plan["id"], "system")
    return plan["id"]


def start_checkout(freq: str, paise: int, d: dict, base_url: str) -> str:
    """Create the Razorpay object for this gift; return the hosted URL to send the donor to."""
    notes = _notes(d, freq)
    if freq == "once":
        link = _rzp("POST", "/payment_links", {
            "amount": paise, "currency": "INR", "accept_partial": False,
            "reference_id": f"give-{secrets.token_hex(8)}",
            "description": f"Gift to {ORG}",
            "customer": {k: v for k, v in (("name", d["name"]), ("email", d["email"]),
                                           ("contact", d["phone"])) if v},
            "notify": {"sms": False, "email": False}, "reminder_enable": False,
            "notes": notes,
            "callback_url": f"{base_url}/give/india/thanks", "callback_method": "get",
            "options": {"checkout": {"name": ORG, "method": {
                "upi": "1", "card": "1", "netbanking": "1", "wallet": "0"}}}})
        return link["short_url"]
    return _subscription(freq, paise, d)["short_url"]


def _subscription(freq: str, paise: int, d: dict, notes: dict | None = None) -> dict:
    """`notes`: in place of the donor's own (a fundraiser page adds which page it is)."""
    return _rzp("POST", "/subscriptions", {
        "plan_id": _plan_id(freq, paise), "total_count": TOTAL_COUNT[freq], "quantity": 1,
        "customer_notify": 1, "notes": notes or _notes(d, freq),
        "notify_info": {k: v for k, v in (("notify_email", d["email"]),
                                          ("notify_phone", d["phone"])) if v}})


def start_inline(freq: str, paise: int, d: dict) -> dict:
    """Options for Razorpay Checkout (checkout.js) opened over our page: an Order for a
    one-time gift, a Subscription for monthly / annual. The browser adds the handlers."""
    opts = {"key": _keys()[0], "name": ORG, "description": f"{FREQS[freq]} gift to {ORG}",
            "prefill": {k: v for k, v in (("name", d["name"]), ("email", d["email"]),
                                          ("contact", d["phone"])) if v},
            "notes": _notes(d, freq), "theme": {"color": giving.AMBER}}
    if freq == "once":
        order = _rzp("POST", "/orders", {"amount": paise, "currency": "INR",
                                         "receipt": f"give-{secrets.token_hex(8)}",
                                         "notes": _notes(d, freq)})
        opts.update(order_id=order["id"], amount=paise, currency="INR")
    else:
        opts["subscription_id"] = _subscription(freq, paise, d)["id"]
    return opts


def verify_payment(resp: dict, key_secret: str) -> bool:
    """Checkout's success signature: HMAC of order_id|payment_id (one-time) or
    payment_id|subscription_id (recurring) under the API key secret."""
    pid = resp.get("razorpay_payment_id") or ""
    if resp.get("razorpay_order_id"):
        msg = f"{resp['razorpay_order_id']}|{pid}"
    elif resp.get("razorpay_subscription_id"):
        msg = f"{pid}|{resp['razorpay_subscription_id']}"
    else:
        return False
    want = hmac.new(key_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()
    sig = resp.get("razorpay_signature") or ""
    return bool(pid and sig) and hmac.compare_digest(want, sig)


def verify_webhook(payload: bytes, signature: str, secret: str) -> bool:
    want = hmac.new(secret.encode(), payload, hashlib.sha256).hexdigest()
    return bool(signature) and hmac.compare_digest(want, signature)


def verify_callback(q: dict, key_secret: str) -> bool:
    """The payment-link redirect's signature: HMAC of
    link_id|reference_id|status|payment_id under the API key secret."""
    msg = "|".join(q.get(k, "") for k in (
        "razorpay_payment_link_id", "razorpay_payment_link_reference_id",
        "razorpay_payment_link_status", "razorpay_payment_id"))
    want = hmac.new(key_secret.encode(), msg.encode(), hashlib.sha256).hexdigest()
    return bool(q.get("razorpay_signature")) and hmac.compare_digest(want, q["razorpay_signature"])


HANDLED = ("order.paid", "payment_link.paid", "subscription.charged",
           "refund.processed", "refund.failed")


def handle_event(event: dict) -> dict:
    """One verified Razorpay event → CRM. The payment is re-fetched (fees, final status) and
    the parent link's or subscription's notes merged onto it, because a subscription's
    later debits don't carry the donor's name. Idempotent, like the Stripe twin. A refund event
    (processed, or failed) only moves the gift's tag and receipt: no one is emailed about it."""
    typ, pl = event.get("event", ""), event.get("payload") or {}
    is_refund = typ.startswith("refund.")
    pid = (((pl.get("payment") or {}).get("entity") or {}).get("id")
           or ((pl.get("refund") or {}).get("entity") or {}).get("payment_id"))
    if typ not in HANDLED or not pid:
        return {"ignored": typ}
    # A payment_link.paid payload also carries the link's internal order, so look at the
    # link and the subscription first: they hold the notes we set.
    parent = ((pl.get("payment_link") or pl.get("subscription") or pl.get("order")
               or {}).get("entity")) or {}
    p = _rzp("GET", f"/payments/{pid}")
    try:
        p = razorpay_api_import.with_refunds(p, lambda path: _rzp("GET", path))
    except Exception:  # noqa: BLE001 — record what the payment itself says; the 6-hourly pull recounts
        traceback.print_exc()
    own = p.get("notes") if isinstance(p.get("notes"), dict) else {}
    pnotes = parent.get("notes") if isinstance(parent.get("notes"), dict) else {}
    notes = {**pnotes, **{k: v for k, v in own.items() if v}}
    if parent.get("entity") == "subscription":
        notes["subscription"] = parent.get("id", "")
    p["notes"] = notes
    row = razorpay_api_import._to_row(p)
    if not row:
        return {"skipped": p.get("status")}
    want_notes = row["notes"]        # upsert overwrites row's fields with a tagged row's old ones
    stats = razorpay_api_import.upsert([row])
    if notes.get("subscription"):
        # upsert keeps a tagged row's old notes; an earlier write (order.paid, the backstop
        # pull) may lack the subscription id the donor page needs to offer Cancel. Only our
        # own "giving page: …" notes are replaced, never a person's.
        with webdb._conn() as c:
            c.execute("UPDATE donations SET notes = ? WHERE donation_id = ? AND notes != ? "
                      "AND notes LIKE 'giving page:%'",
                      (want_notes, row["donation_id"], want_notes))
    donation_pan.record(row["donation_id"], notes)
    import india_provisional_receipt
    if not is_refund:
        india_provisional_receipt.on_payment(p)   # donor's provisional receipt, accountants copied (never raises)
    import fundraisers
    if fundraisers.link_from_notes(row["donation_id"], p["id"], notes) and not is_refund:   # a fundraiser page's gift
        import fundraiser_notify
        fundraiser_notify.on_gift(row["donation_id"])   # the organiser's copy (never raises)
    stats["individual_accounts"] = webdb.ensure_individual_accounts()
    stats["contacts_linked"] = webdb.backfill_contact_ids(donation_ids=[row["donation_id"]])
    stats["revived"] = __import__("donor_revive").revive([row["donation_id"]])["revived"]   # archived donor gives again
    __import__("receipt_void").later([row["donation_id"]])   # a refund voids its 80G receipt; a failed one restores it
    webdb.log("donations", "razorpay-give", "webhook",
              f"{typ} {row['donation_id']} inserted={stats['inserted']}", "system")
    return stats


# ------------------------------------------------------------------ pages
def _inr(n: float) -> str:
    """Indian digit grouping: 100000 → 1,00,000."""
    whole, frac = f"{n:.2f}".split(".")
    head, tail = whole[:-3], whole[-3:]
    if head:
        whole = re.sub(r"(\d)(?=(\d\d)+$)", r"\1,", head) + "," + tail
    return f"₹{whole}" + ("" if frac == "00" else f".{frac}")


RECURRING_NOTE = (" Monthly and annual gifts are set up as an autopay mandate (UPI Autopay, card or bank)."
                  " You can stop one any time from your donor page, linked in your receipt email.")


def give_html(freq: str = "once", error: str = "", d: dict | None = None,
              markup_only: bool = False) -> str:
    """The AF India give page. markup_only: just the form's HTML (see giving.give_html)."""
    freq = freq if freq in offered() else "once"
    d = d or {}
    v = lambda k: html.escape(str(d.get(k) or ""))   # noqa: E731
    seg = "".join(
        f'<label class="opt"><input type="radio" name="frequency" value="{k}"'
        f'{" checked" if k == freq else ""}><span>{lbl}</span></label>' for k, lbl in offered().items())
    how_often = (f'<fieldset><legend>How often</legend><div class="seg">{seg}</div></fieldset>'
                 if len(offered()) > 1 else '<input type="hidden" name="frequency" value="once">')
    chips = "".join(
        f'<label class="opt"><input type="radio" name="preset" value="{a}"'
        f'{" checked" if a == DEFAULT_PICK[freq] else ""}><span>{_inr(a)}</span></label>'
        for a in PRESETS[freq])
    err = f'<div class="err" id="err" role="alert"{"" if error else " hidden"}>{html.escape(error)}</div>'
    form = f"""
  {err}
  <form method="post" action="/give/india/checkout" id="give" novalidate>
    {how_often}
    <fieldset><legend>Amount (INR)</legend><div class="chips" id="chips">{chips}</div>
      <label class="other"><span aria-hidden="true">₹</span>
        <input name="amount" id="amount" inputmode="decimal" autocomplete="off" value="{v('amount')}"
          placeholder="Other amount" aria-label="Other amount in rupees"></label></fieldset>
    <fieldset><legend>Your details</legend>
      <label class="field">Your full name, as on your PAN<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><input name="name" required autocomplete="name" value="{v('name')}"></label>
      <label class="field">Email<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><input name="email" type="email" required autocomplete="email" value="{v('email')}"></label>
      <label class="field">Mobile (optional)<input name="phone" type="tel" autocomplete="tel" value="{v('phone')}"></label>
      <label class="field">PAN<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><input name="pan" required autocomplete="off" maxlength="10"
        pattern="[A-Za-z]{{5}}[0-9]{{4}}[A-Za-z]" style="text-transform:uppercase"
        placeholder="ABCDE1234F" value="{v('pan')}"></label>
      <label class="field">Address, with PIN code<span class="req" aria-hidden="true" style="color:#CD4638"> *</span><textarea name="address" rows="2" required
        autocomplete="street-address">{v('address')}</textarea></label>
      <label class="field">Giving for someone, such as your child? Their name (optional)<input name="gift_for" maxlength="100" value="{v('gift_for')}"></label>
      <label class="field">Comments (optional)<input name="comments" maxlength="250" value="{v('comments')}"></label>
      <p class="note" style="margin-top:0">Indian tax rules require your PAN and address for the
        80G receipt and for our report of donations to the Income Tax Department.</p>
      <label class="check"><input type="checkbox" name="citizen" value="yes" required
        {"checked" if d.get("citizen") else ""}><span>I am an Indian citizen, and this gift is
        from my own Indian funds.</span></label></fieldset>
    <button type="submit" id="go">Continue to payment</button>
  </form>
  <p class="note">Payments are handled securely by Razorpay, by UPI, card or netbanking, in a
    window over this page.{RECURRING_NOTE if RECURRING else ""}</p>
  <p class="note">Not an Indian citizen, or giving from outside India? Please give through
    <a href="{giving.DONATE_PAGES['usa']}" target="_top">Avanti Fellows USA</a>. For a large gift by bank transfer, email
    <a href="mailto:{ORG_EMAIL}">{ORG_EMAIL}</a>.</p>
<script>
  const PRESETS = {json.dumps(PRESETS)}, PICK = {json.dumps(DEFAULT_PICK)},
        WORD = {{once: "", month: " a month", year: " a year"}};
  const form = document.getElementById("give"), chips = document.getElementById("chips"),
        other = document.getElementById("amount"), go = document.getElementById("go");
  const inr = n => "₹" + n.toLocaleString("en-IN");
  const freq = () => form.frequency.value;
  function label() {{
    const p = form.preset && form.preset.value, val = other.value.trim() || p;
    const n = parseFloat(String(val || "").replace(/[₹,]/g, ""));
    go.textContent = n > 0 ? "Give " + inr(n) + WORD[freq()] : "Continue to payment";
  }}
  function drawChips() {{
    const f = freq();
    chips.innerHTML = PRESETS[f].map(a =>
      '<label class="opt"><input type="radio" name="preset" value="' + a + '"' +
      (a === PICK[f] && !other.value ? " checked" : "") + "><span>" + inr(a) +
      "</span></label>").join("");
    label();
  }}
  form.addEventListener("change", e => {{
    if (e.target.name === "frequency") drawChips();
    if (e.target.name === "preset") other.value = "";
    label();
  }});
  other.addEventListener("input", () => {{
    if (other.value) form.querySelectorAll("input[name=preset]").forEach(r => r.checked = false);
    label();
  }});
  label();

  // Razorpay Checkout opens over this page. If anything fails before it opens, the plain form
  // post takes the donor to Razorpay's hosted page instead.
  // An error shows beside the input it is about (the server names it), else just above the
  // button, so it is on screen where the donor tapped. Plain window.scrollTo: phones ignored
  // scrollIntoView's options and the message sat off-screen, so the button looked dead (Dec 2026).
  const err = document.getElementById("err");
  const clearErr = () => {{ err.hidden = true; form.querySelectorAll(".ferr").forEach(x => x.remove());
    form.querySelectorAll("[aria-invalid]").forEach(x => x.removeAttribute("aria-invalid")); }};
  const fail = (msg, field, why) => {{
    clearErr(); go.disabled = false;
    const box = document.createElement("div"); box.className = "err ferr"; box.setAttribute("role", "alert");
    box.textContent = msg || "Something went wrong. Please try again.";
    if (why) {{ const w = document.createElement("span"); w.className = "why"; w.textContent = why; box.appendChild(w); }}
    const el = field && field !== "citizen" ? form.elements[field] : null;
    const host = field === "citizen" ? form.querySelector(".check")
               : (el && el.offsetParent !== null ? el.closest("label") : null);
    const bring = () => window.scrollTo(0, Math.max(0, box.getBoundingClientRect().top + window.pageYOffset - window.innerHeight / 3));
    if (!host) {{ go.after(box); bring(); return; }}   // no field to point at: under the button
    host.after(box);
    if (el) {{ el.setAttribute("aria-invalid", "true"); try {{ el.focus({{preventScroll: true}}); }} catch (x) {{}} }}
    // …and a line under the button, where the donor tapped, in case the page didn't move for them.
    const note = document.createElement("div"); note.className = "err ferr"; note.setAttribute("aria-hidden", "true");
    note.textContent = box.firstChild.textContent + " ";
    const back = document.createElement("a"); back.href = "#"; back.textContent = "Show me ↑";
    back.addEventListener("click", ev => {{ ev.preventDefault(); bring(); if (el) try {{ el.focus(); }} catch (x) {{}} }});
    note.appendChild(back); go.after(note);
    bring();
  }};
  form.addEventListener("input", e => {{ if (e.target.getAttribute("aria-invalid") === "true") clearErr(); }});
  const loadScript = src => new Promise((ok, bad) => {{
    if (window.Razorpay) return ok();
    const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad;
    document.head.appendChild(s);
  }});
  form.addEventListener("submit", async e => {{
    if (!window.fetch || !window.Promise) return;
    e.preventDefault(); go.disabled = true; clearErr();
    const data = Object.fromEntries(new FormData(form).entries());
    let opts;
    try {{
      const r = await fetch("/give/india/checkout/session", {{method: "POST",
        headers: {{"Content-Type": "application/json"}}, body: JSON.stringify(data)}});
      opts = await r.json();
      if (!r.ok) return fail(opts.error, opts.field, opts.why);
      await loadScript("https://checkout.razorpay.com/v1/checkout.js");
    }} catch (x) {{ return form.submit(); }}
    opts.handler = async resp => {{
      const v = await fetch("/give/india/verify", {{method: "POST",
        headers: {{"Content-Type": "application/json"}}, body: JSON.stringify(resp)}});
      location.href = "/give/india/thanks?paid=" + (v.ok ? "1" : "0");
    }};
    opts.modal = {{ondismiss: () => {{ go.disabled = false; }}}};
    const rzp = new Razorpay(opts);
    rzp.on("payment.failed", () => fail("That payment didn't go through, and nothing was charged. " +
                                        "Please try again, or use another method."));
    rzp.open();
  }});
</script>"""
    if markup_only:
        return form.split("<script>")[0]
    return giving._page("Give", f"""<h1>Make a gift</h1>
  <p class="lede">Your gift helps talented students from low-income families reach top engineering
    and medical colleges.</p>{form}""", _brand())


def thanks_html(paid) -> str:
    """paid: True (paid + signature good), False (payment link not paid / bad signature),
    "unconfirmed" (Checkout reported success but its signature didn't check out: the money
    may have moved, so never say it didn't), None (no callback params, e.g. a bookmark)."""
    if paid == "unconfirmed":
        body = f"""<h1>We couldn't confirm your payment here.</h1><p class="lede">If money left your
          account, your gift has reached us and your 80G receipt will follow by email. If you're
          unsure, email <a href="mailto:{ORG_EMAIL}">{ORG_EMAIL}</a> before trying again.</p>"""
    elif paid is False:
        body = f"""<h1>Your payment didn't go through.</h1><p class="lede">Nothing was charged.
          <a href="/give/india">Try again</a>, or email <a href="mailto:{ORG_EMAIL}">{ORG_EMAIL}</a>
          if it keeps happening.</p>"""
    else:
        body = """<h1>Thank you.</h1><div class="card">Your gift to Avanti Fellows has been
          received.</div><p class="lede">Your 80G receipt will follow by email.</p><p class="note"><a href="/give/india">Make another gift</a></p>"""
    return giving._page("Thank you", body, _brand())


# ------------------------------------------------------------------ routes
def _router():
    from urllib.parse import parse_qs

    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
    r = APIRouter()
    nostore = {"Cache-Control": "no-store"}

    @r.get("/give/india", response_class=HTMLResponse)
    def give_india(f: str = "once"):
        return HTMLResponse(give_html(f), headers=nostore)

    @r.post("/give/india/checkout")
    async def give_india_checkout(req: Request):
        import server
        if not server._donor_rate_ok(req, limit=20):
            return HTMLResponse("Too many requests — try again shortly.", status_code=429)
        # urlencoded form, parsed by hand: req.form() needs python-multipart (not in the lock)
        form = {k: v[0] for k, v in parse_qs((await req.body()).decode("utf-8", "replace")).items()}
        freq = form.get("frequency") or "once"
        if freq not in offered():   # a page cached from before monthly was switched off
            return HTMLResponse(give_html("once", ONE_TIME_ONLY), status_code=400, headers=nostore)
        d, error = validate(form)
        d["amount"] = form.get("amount", "")
        paise = parse_amount(form.get("amount") or form.get("preset") or "", freq)
        if not error and paise is None:
            error = f"Please choose an amount between {_inr(MIN_INR)} and {_inr(MAX_INR[freq])}."
        if error:
            return HTMLResponse(give_html(freq, error, d), status_code=400, headers=nostore)
        try:
            url = start_checkout(freq, paise, d, server.WEB_BASE_URL)
        except Exception as e:  # noqa: BLE001
            print(f"[give/india] checkout failed: {e}")
            traceback.print_exc()
            return HTMLResponse(give_html(freq, "We couldn't open the payment page just now. "
                                                "Please try again in a minute.", d),
                                status_code=502, headers=nostore)
        return RedirectResponse(url, status_code=303)

    @r.post("/give/india/checkout/session")
    async def give_india_checkout_session(req: Request):
        """JSON for the in-page form: validated donor + amount → Razorpay Checkout options."""
        import server
        if not server._donor_rate_ok(req, limit=20):
            return JSONResponse({"error": "Too many requests — try again shortly."}, status_code=429)
        try:
            form = await req.json()
        except ValueError:
            form = {}
        freq = form.get("frequency") or "once"
        if freq not in offered():
            return JSONResponse({"error": ONE_TIME_ONLY}, status_code=400)
        d, error, field = check(form)
        paise = parse_amount(form.get("amount") or form.get("preset") or "", freq)
        if not error and paise is None:
            error, field = f"Please choose an amount between {_inr(MIN_INR)} and {_inr(MAX_INR[freq])}.", "amount"
        if error:
            return JSONResponse(error_json(error, field), status_code=400)
        try:
            opts = start_inline(freq, paise, d)
        except Exception as e:  # noqa: BLE001
            print(f"[give/india] inline checkout failed: {e}")
            traceback.print_exc()
            return JSONResponse({"error": "We couldn't open the payment window just now. "
                                          "Please try again in a minute."}, status_code=502)
        return JSONResponse(opts, headers=nostore)

    @r.post("/give/india/verify")
    async def give_india_verify(req: Request):
        """Checkout's success callback. Only decides which thank-you the donor sees: the
        webhook (and the money chain's pull) is what records the gift."""
        try:
            resp = await req.json()
            ok = verify_payment(resp, _keys()[1])
        except Exception:  # noqa: BLE001 — the donor still gets a page; the log says why
            traceback.print_exc()
            ok = False
        return JSONResponse({"ok": ok}, status_code=200 if ok else 400)

    @r.get("/give/india/thanks", response_class=HTMLResponse)
    def give_india_thanks(req: Request):
        q = dict(req.query_params)
        paid = {"1": True, "0": "unconfirmed"}.get(q.get("paid", ""))
        if q.get("razorpay_payment_link_id"):
            try:
                ok = verify_callback(q, _keys()[1])
            except Exception:  # noqa: BLE001 — a thank-you never fails over a key lookup
                traceback.print_exc()
                ok = False
            paid = ok and q.get("razorpay_payment_link_status") == "paid"
        return HTMLResponse(thanks_html(paid), headers=nostore)

    @r.post("/give/india/webhook")
    async def give_india_webhook(req: Request):
        secret = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
        if not secret:   # not wired yet: the money chain's razorpay_pull still brings gifts in
            return JSONResponse({"error": "webhook not configured"}, status_code=503)
        payload = await req.body()
        if not verify_webhook(payload, req.headers.get("x-razorpay-signature", ""), secret):
            print("[give/india] webhook refused: bad signature", flush=True)
            return JSONResponse({"error": "bad signature"}, status_code=400)
        try:
            event = json.loads(payload)
            if not isinstance(event, dict):
                raise ValueError("not a JSON object")
        except ValueError as e:
            print(f"[give/india] webhook refused: signed body is not a JSON event ({e})", flush=True)
            return JSONResponse({"error": "bad payload"}, status_code=400)
        # Replays (webhook_replay.py): a 2xx no-op for an event already processed or too old to
        # be a Razorpay retry, so Razorpay stops; a non-2xx while another delivery of it runs.
        import asyncio
        import webhook_replay
        typ, event_id = str(event.get("event") or ""), req.headers.get("x-razorpay-event-id", "")
        if webhook_replay.too_old(event.get("created_at")):
            print(f"[give/india] webhook ignored: {typ} {event_id} created_at={event.get('created_at')} "
                  f"is past the {webhook_replay.MAX_AGE // 3600} h retry window (replay?)", flush=True)
            return JSONResponse({"ok": True, "ignored": "stale"})
        state, key = await asyncio.to_thread(webhook_replay.claim, "razorpay", event_id, payload, typ)
        if state == "done":
            print(f"[give/india] webhook replay ignored: {typ} {key} was already processed", flush=True)
            return JSONResponse({"ok": True, "replay": True})
        if state == "busy":
            return JSONResponse({"error": "this event is being processed; retry later"}, status_code=409)
        try:
            res = await asyncio.to_thread(handle_event, event)
        except Exception as e:  # noqa: BLE001 — a 5xx makes Razorpay retry
            print(f"[give/india] webhook failed: {e}")
            traceback.print_exc()
            await asyncio.to_thread(webhook_replay.release, key)
            return JSONResponse({"error": "failed"}, status_code=500)
        await asyncio.to_thread(webhook_replay.done, key)
        return JSONResponse({"ok": True, **{k: v for k, v in res.items() if k != "individual_accounts"}})

    return r


router = _router()
