"""Public giving page — AF USA donations through Stripe, straight into the CRM.

  /give            the page: one-time, monthly or annual; preset amounts or the donor's own
  /give/checkout/session  POST (JSON) → an EMBEDDED Checkout Session; the page mounts
                   Stripe's payment form in place, so the donor never leaves the page
  /give/checkout   POST → a hosted Checkout Session → 303 to Stripe (the no-JavaScript fallback)
  /give/thanks     where Stripe sends the donor back
  /give/webhook    Stripe → CRM: each settled gift becomes a donations row within seconds

Donors normally give on the main sites' donate pages, which embed this form
(giving_embed.py); /give and /give/india are the fallback and the link for campaign emails.
Recurring gifts are cancelled from the donor's existing /donor/<token> page
(giving_recurring.py).

Stripe hosts the payment form (card details never touch us) and runs the recurring
billing. Payment Links can't do a donor-chosen amount AND a recurring interval, so the
page makes a Checkout Session per gift with an inline price. US bank account (ACH) is
offered first: 0.8% capped at $5, against ~2.2% + 30¢ for a card.

Into the CRM: the webhook re-fetches the charge from Stripe and writes it through
stripe_api_import (`_to_row` + `upsert`), the same path as the nightly pull and the
import button, so a gift lands as DON-STRIPE-<charge> whichever route sees it first.
Webhooks can be missed, so the money chain's stripe_pull task is the backstop.
How often a gift repeats is put on the Stripe customer's metadata
(giving_frequency, subscription) when checkout completes; _to_row copies it into
donations.notes.
"""
from __future__ import annotations

import hashlib
import hmac
import html
import json
import os
import time
import traceback

import requests
from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import receipts
import stripe_api_import
import webdb

STRIPE_API = "https://api.stripe.com/v1"
MIN_USD, MAX_USD = 5, 25_000      # above the max: wire/ACH to Chase, no fee (see the page)
FREQS = {"once": "One-time", "month": "Monthly", "year": "Annual"}
PRESETS = {"once": [100, 250, 500, 1000], "month": [25, 50, 100, 250],
           "year": [250, 500, 1000, 2500]}
DEFAULT_PICK = {"once": 250, "month": 50, "year": 500}
# Same palette as the receipts and the donor portal, so all three read as one brand.
CREAM, INK, AMBER, TERRA, LINE, MUTED, CARD = (
    "#FDFAF1", "#141413", "#B5610A", "#CD4638", "#E7E0CF", "#6F6858", "#FBF4E6")


# ------------------------------------------------------------------ where donors give
# The main sites' donate pages, which embed this form (giving_embed.py). Each fallback page
# links to the other entity's. The US page's wire card is #afd-wire: the form's large-gift note
# links there, so on the donate page itself it scrolls to the card rather than reloading the page.
DONATE_PAGES = {"usa": "https://avantifellowsusa.org/donate",
                "india": "https://www.avantifellows.org/donate"}


def install(app) -> None:
    """Mount both giving pages and the portal's recurring-gift routes (server.py)."""
    import fundraisers
    import giving_embed
    import giving_india
    import giving_recurring
    for r in (router, giving_india.router, giving_recurring.router, giving_embed.router,
              fundraisers.router):
        app.include_router(r)
    app.add_middleware(giving_embed.EmbedCORS)   # inside the login gate: these paths are public


# ------------------------------------------------------------------ Stripe calls
def _key() -> str:
    """The Stripe secret key. Off prod (staging, local, tests) only a TEST key is accepted,
    so a staging click can never open a live checkout."""
    key = stripe_api_import._load_key()
    import server  # late: server imports this module
    prod = server._is_prod()
    if not prod and not key.startswith(("sk_test_", "rk_test_")):
        raise RuntimeError("giving checkout needs a Stripe TEST key outside production")
    return key


def _stripe(method: str, path: str, data=None, params=None) -> dict:
    r = requests.request(method, f"{STRIPE_API}{path}", auth=(_key(), ""), data=data,
                         params=params, timeout=20)
    if not r.ok:
        raise RuntimeError(f"Stripe {path} {r.status_code}: {r.text[:300]}")
    return r.json()


def parse_amount(raw) -> int | None:
    """Whole-or-cents dollars from the form → cents, or None if outside MIN..MAX."""
    try:
        usd = round(float(str(raw).replace(",", "").replace("$", "").strip()), 2)
    except ValueError:
        return None
    return int(round(usd * 100)) if MIN_USD <= usd <= MAX_USD else None


def checkout_params(freq: str, cents: int, base_url: str, embedded: bool = False) -> dict:
    """Form fields for POST /v1/checkout/sessions. A pure function so tests can pin it.
    embedded=True: Stripe's form mounts inside our page (ui_mode=embedded, one return_url);
    otherwise Stripe's hosted page with success and cancel URLs."""
    label = FREQS[freq]
    p = {
        "mode": "payment" if freq == "once" else "subscription",
        "payment_method_types[0]": "us_bank_account",   # listed first: the cheaper rail
        "payment_method_types[1]": "card",
        "line_items[0][quantity]": 1,
        "line_items[0][price_data][currency]": "usd",
        "line_items[0][price_data][unit_amount]": cents,
        "line_items[0][price_data][product_data][name]":
            f"{label} gift to {receipts.ORG_NAME}",
        "billing_address_collection": "required",
        # Always charge in dollars. Left on, Stripe's Adaptive Pricing offers a visitor from India
        # rupees (pre-selected, plus a 4% conversion fee) — found in the Dec 2026 sandbox run.
        "adaptive_pricing[enabled]": "false",
        "metadata[source]": "crm-give",
        "metadata[giving_frequency]": freq,
    }
    thanks = f"{base_url}/give/thanks?session_id={{CHECKOUT_SESSION_ID}}"
    if embedded:
        p.update({"ui_mode": "embedded", "return_url": thanks})
    else:
        p.update({"success_url": thanks, "cancel_url": f"{base_url}/give?f={freq}"})
    if freq == "once":
        p.update({"submit_type": "donate", "customer_creation": "always",
                  "payment_intent_data[description]": f"One-time gift to {receipts.ORG_NAME}"})
    else:
        p.update({"line_items[0][price_data][recurring][interval]": freq,
                  "subscription_data[description]": f"{label} gift to {receipts.ORG_NAME}"})
    return p


def verify_signature(payload: bytes, header: str, secret: str, tolerance: int = 300) -> bool:
    """Stripe's webhook signature: HMAC-SHA256 of "<t>.<raw body>" under the endpoint
    secret, sent as `Stripe-Signature: t=…,v1=…`. Rejects stale timestamps (replays)."""
    parts = {}
    for kv in (header or "").split(","):
        k, _, v = kv.strip().partition("=")
        parts.setdefault(k, []).append(v)
    try:
        ts = int(parts.get("t", [""])[0])
    except ValueError:
        return False
    if abs(time.time() - ts) > tolerance:
        return False
    want = hmac.new(secret.encode(), f"{ts}.".encode() + payload, hashlib.sha256).hexdigest()
    return any(hmac.compare_digest(want, sig) for sig in parts.get("v1", []))


_EXPAND = {"expand[]": ["customer", "balance_transaction"]}


def _record(charges: list[dict]) -> dict:
    """Write Stripe charges to donations via the importer's own row + upsert path, then
    attach donors to Individual accounts (dedup by email, then name) like every import."""
    rows = [r for r in (stripe_api_import._to_row(ch) for ch in charges) if r]
    if not rows:
        return {"rows": 0}
    stats = stripe_api_import.upsert(rows)
    stats["individual_accounts"] = webdb.ensure_individual_accounts()
    stats["contacts_linked"] = webdb.backfill_contact_ids(
        donation_ids=[r["donation_id"] for r in rows])
    webdb.log("donations", "stripe-give", "webhook",
              f"rows={len(rows)} inserted={stats['inserted']} updated={stats['updated']}",
              "system")
    import donor_revive, giving_receipts
    stats["revived"] = donor_revive.revive([r["donation_id"] for r in rows])["revived"]   # giving page works
    giving_receipts.later(r["donation_id"] for r in rows)   # receipts by email, in the background
    __import__("receipt_void").later(r["donation_id"] for r in rows)   # a refund voids its receipt; a failed one restores it
    return stats


def handle_event(event: dict) -> dict:
    """One verified Stripe event → CRM. Idempotent: replays and out-of-order delivery
    re-upsert the same DON-STRIPE-<charge> rows. A bank transfer (ACH) arrives as
    charge.pending (an "on its way" row), then charge.succeeded or charge.failed, the
    same lifecycle stripe_api_import gives it on the 6-hourly pull. refund.failed / refund.updated
    (a refund cancelled or sent back by the bank) re-read the charge the refund was for: Stripe has
    put its amount_refunded back, so upsert gives the gift its tag back."""
    typ, obj = event.get("type", ""), (event.get("data") or {}).get("object") or {}
    import fundraisers
    if typ in ("charge.pending", "charge.succeeded", "charge.failed", "charge.refunded",
               "refund.failed", "refund.updated"):
        cid = obj.get("charge") if typ.startswith("refund.") else obj["id"]
        if not cid:
            return {"skipped": "refund has no charge"}
        ch = _stripe("GET", f"/charges/{cid}", params=_EXPAND)
        stats = _record([ch])
        if fundraisers.on_stripe_charge(ch) and typ == "charge.succeeded":   # a fundraiser page's gift
            import fundraiser_notify
            fundraiser_notify.on_gift(f"DON-STRIPE-{ch['id']}")   # the organiser's copy (never raises)
        return stats
    if typ == "checkout.session.completed" and (obj.get("metadata") or {}).get("source") == "crm-give":
        fundraisers.on_stripe_session(obj, _stripe)
        cus = obj.get("customer")
        if not cus:
            return {"skipped": "no customer"}
        meta = {"metadata[giving_frequency]": obj["metadata"].get("giving_frequency", "")}
        if obj.get("subscription"):
            meta["metadata[subscription]"] = obj["subscription"]
        _stripe("POST", f"/customers/{cus}", data=meta)
        # A card charge usually succeeds BEFORE this event, i.e. before the customer had its
        # frequency — so re-record the customer's charges now that it does.
        got = _stripe("GET", "/charges", params={"customer": cus, "limit": 10, **{
            "expand[]": ["data.customer", "data.balance_transaction"]}})
        return _record(got.get("data") or [])
    return {"ignored": typ}


# ------------------------------------------------------------------ pages
USA_BRAND = {
    "name": receipts.ORG_NAME,
    "logo": f'<img src="data:image/png;base64,{receipts._LOGO_PNG_B64}" alt="{receipts.ORG_NAME}">',
    "foot": (f"{receipts.ORG_NAME} is a 501(c)(3) nonprofit, EIN {receipts.ORG_EIN}. Gifts are "
             "tax-deductible to the extent allowed by law. Payments are processed securely by "
             f'Stripe.<br>Questions? <a href="mailto:{receipts.ORG_EMAIL}">{receipts.ORG_EMAIL}</a>'
             f' · <a href="/privacy/usa">Privacy</a> · <a href="/terms/usa">Terms</a>'),
}


def _page(title: str, body: str, brand: dict = USA_BRAND) -> str:
    """The page shell every giving page shares (giving_india.py passes its own brand);
    giving_embed.py reuses its stylesheet for the embedded form."""
    width = 560
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title)} — {brand["name"]}</title>
<style>
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:{CREAM}; color:{INK}; line-height:1.5;
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; }}
  .wrap {{ max-width:{width}px; margin:0 auto; padding:28px 16px 56px; }}
  .bar {{ max-width:{width}px; margin:0 auto; padding:16px 16px 0; }}
  .top {{ display:flex; align-items:center; gap:12px; padding-bottom:16px; }}
  .bar + .wrap .top, .wrap > .top {{ border-bottom:1px solid {LINE}; }}
  .top img {{ height:40px; }}
  .top .mark {{ height:40px; width:40px; }}
  .org {{ font-weight:700; font-size:15px; }}
  .sub {{ color:{MUTED}; font-size:12px; }}
  h1 {{ font-size:26px; margin:24px 0 6px; }}
  .lede {{ color:{MUTED}; margin:0 0 22px; }}
  fieldset {{ border:0; padding:0; margin:0 0 18px; }}
  legend {{ font-size:12px; font-weight:600; color:{MUTED}; text-transform:uppercase;
    letter-spacing:.04em; margin-bottom:8px; }}
  .seg, .chips {{ display:grid; gap:8px; }}
  .seg {{ grid-template-columns:repeat(3,1fr); }}
  .chips {{ grid-template-columns:repeat(4,1fr); }}
  .opt input {{ position:absolute; opacity:0; pointer-events:none; }}
  .opt span {{ display:block; text-align:center; padding:11px 6px; border:1px solid {LINE};
    border-radius:8px; background:#fff; cursor:pointer; font-weight:600; font-size:15px; }}
  .opt input:checked + span {{ border-color:{AMBER}; background:{CARD}; color:{AMBER};
    box-shadow:inset 0 0 0 1px {AMBER}; }}
  .opt input:focus-visible + span {{ outline:2px solid {AMBER}; outline-offset:2px; }}
  .other {{ display:flex; align-items:center; gap:6px; margin-top:8px; border:1px solid {LINE};
    border-radius:8px; background:#fff; padding:0 12px; }}
  .other input {{ border:0; outline:0; font-size:16px; padding:11px 0; width:100%; background:transparent; }}
  .other:focus-within {{ border-color:{AMBER}; }}
  button {{ width:100%; margin-top:6px; padding:14px; border:0; border-radius:8px; background:{AMBER};
    color:#fff; font-size:17px; font-weight:700; cursor:pointer; }}
  button:hover {{ background:#9a5208; }}
  .field {{ display:block; margin-bottom:10px; font-size:13px; color:{MUTED}; }}
  .field input, .field textarea {{ display:block; width:100%; margin-top:4px; font:inherit; font-size:16px;
    color:{INK}; border:1px solid {LINE}; border-radius:8px; background:#fff; padding:10px 12px; }}
  .field input:focus, .field textarea:focus {{ outline:0; border-color:{AMBER}; }}
  .check {{ display:flex; gap:10px; align-items:flex-start; font-size:14px; margin:6px 0 12px; }}
  .check input {{ width:18px; height:18px; margin-top:2px; accent-color:{AMBER}; flex:none; }}
  [hidden] {{ display:none !important; }}
  .back {{ width:auto; margin:0 0 12px; padding:0; background:none; color:{TERRA}; font-size:14px;
    font-weight:600; }}
  .back:hover {{ background:none; text-decoration:underline; }}
  #checkout {{ min-height:420px; }}
  .err {{ background:#FBE9E6; color:{TERRA}; border-radius:8px; padding:10px 12px; margin-bottom:16px; }}
  .err .why {{ display:block; margin-top:4px; font-size:13px; color:{MUTED}; }}
  .ferr {{ margin:8px 0 0; }}
  form [aria-invalid="true"] {{ border-color:{TERRA}; }}
  .note {{ color:{MUTED}; font-size:13px; margin-top:14px; }}
  .big {{ margin:14px 0 0; padding:12px 14px; background:{CARD}; border:1px solid {LINE};
    border-left:4px solid {AMBER}; border-radius:8px; font-size:15px; line-height:1.5; color:{INK}; }}
  .big a {{ font-weight:700; white-space:nowrap; }}
  .card {{ background:{CARD}; border:1px solid {LINE}; border-radius:10px; padding:16px 18px; margin:18px 0; }}
  .foot {{ margin-top:30px; color:{MUTED}; font-size:12px; border-top:1px solid {LINE}; padding-top:14px; }}
  a {{ color:{TERRA}; }}
</style></head><body>
  <div class="bar"><div class="top">{brand["logo"]}
    <div><div class="org">{brand["name"]}</div><div class="sub">Support talented students in India</div></div></div></div>
  <div class="wrap">
  {body}
  <div class="foot">{brand["foot"]}</div>
</div></body></html>"""


def give_html(freq: str = "once", error: str = "", markup_only: bool = False) -> str:
    """The AF USA give page. markup_only: just the form's HTML, without its page script —
    what /give/embed serves for embed.js to wire up on another site."""
    freq = freq if freq in FREQS else "once"
    seg = "".join(
        f'<label class="opt"><input type="radio" name="frequency" value="{k}"'
        f'{" checked" if k == freq else ""}><span>{v}</span></label>' for k, v in FREQS.items())
    chips = "".join(
        f'<label class="opt"><input type="radio" name="preset" value="{a}"'
        f'{" checked" if a == DEFAULT_PICK[freq] else ""}><span>${a:,}</span></label>'
        for a in PRESETS[freq])
    err = f'<div class="err" id="err" role="alert"{"" if error else " hidden"}>{html.escape(error)}</div>'
    form = f"""
  {err}
  <form method="post" action="/give/checkout" id="give">
    <fieldset><legend>How often</legend><div class="seg">{seg}</div></fieldset>
    <fieldset><legend>Amount (USD)</legend><div class="chips" id="chips">{chips}</div>
      <label class="other"><span aria-hidden="true">$</span>
        <input name="amount" id="amount" inputmode="decimal" autocomplete="off"
          placeholder="Other amount" aria-label="Other amount in US dollars"></label></fieldset>
    <button type="submit" id="go">Continue to payment</button>
    <p class="big"><b>Giving more than ${MAX_USD:,}?</b> Send a wire transfer instead: it carries no fee
      at all, so every dollar reaches the students.
      <a href="{DONATE_PAGES['usa']}#afd-wire" target="_top">See our wire transfer details&nbsp;›</a></p>
  </form>
  <div id="pay" hidden><button type="button" class="back" id="back">← Change amount</button>
    <div id="checkout"></div></div>
  <p class="note">Payments are handled securely by Stripe. Paying from a <b>US bank account</b> keeps
    the most for the students: its fee is 0.8%, capped at $5, against about 2.2% + 30¢ for a card.
    Monthly and annual gifts repeat automatically. You can stop one any time from your donor page,
    linked in every receipt email.</p>
<script>
  const PRESETS = {json.dumps(PRESETS)}, PICK = {json.dumps(DEFAULT_PICK)},
        WORD = {{once: "", month: " a month", year: " a year"}};
  const form = document.getElementById("give"), chips = document.getElementById("chips"),
        other = document.getElementById("amount"), go = document.getElementById("go");
  const freq = () => form.frequency.value;
  function label() {{
    const p = form.preset && form.preset.value, v = other.value.trim() || p;
    const n = parseFloat(String(v || "").replace(/[$,]/g, ""));
    go.textContent = n > 0 ? "Give $" + n.toLocaleString("en-US") + WORD[freq()] : "Continue to payment";
  }}
  function drawChips() {{
    const f = freq();
    chips.innerHTML = PRESETS[f].map(a =>
      '<label class="opt"><input type="radio" name="preset" value="' + a + '"' +
      (a === PICK[f] && !other.value ? " checked" : "") + '><span>$' +
      a.toLocaleString("en-US") + "</span></label>").join("");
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

  // Stripe's payment form, mounted in the page. Any failure falls back to the plain form
  // post, which sends the donor to Stripe's hosted page instead.
  const pay = document.getElementById("pay"), err = document.getElementById("err");
  let checkout = null;
  const loadScript = src => new Promise((ok, bad) => {{
    if (window.Stripe) return ok();
    const s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad;
    document.head.appendChild(s);
  }});
  form.addEventListener("submit", async e => {{
    if (!window.fetch || !window.Promise) return;
    e.preventDefault(); go.disabled = true; err.hidden = true;
    try {{
      const r = await fetch("/give/checkout/session", {{method: "POST",
        headers: {{"Content-Type": "application/json"}},
        body: JSON.stringify({{frequency: freq(),
                               amount: other.value.trim() || (form.preset && form.preset.value) || ""}})}});
      const j = await r.json();
      if (!r.ok) {{ err.textContent = j.error; err.hidden = false; go.disabled = false; return; }}
      await loadScript("https://js.stripe.com/v3/");
      checkout = await Stripe(j.publishable_key).initEmbeddedCheckout(
        {{fetchClientSecret: () => Promise.resolve(j.client_secret)}});
      form.hidden = true; pay.hidden = false;
      checkout.mount("#checkout");
      pay.scrollIntoView({{behavior: "smooth", block: "start"}});
    }} catch (x) {{ form.submit(); }}
  }});
  document.getElementById("back").addEventListener("click", () => {{
    if (checkout) checkout.destroy();
    checkout = null; pay.hidden = true; form.hidden = false; go.disabled = false;
  }});
</script>"""
    if markup_only:
        return form.split("<script>")[0]
    return _page("Give", f"""<h1>Make a gift</h1>
  <p class="lede">Your gift helps talented students from low-income families in India reach top
    engineering and medical colleges.</p>{form}
  <p class="note">Giving from India, in rupees? Please use the
    <a href="{DONATE_PAGES['india']}">Avanti Fellows India donate page</a>.</p>""")


def thanks_html(session: dict | None) -> str:
    if not session:
        body = """<h1>Thank you.</h1><p class="lede">Your gift is on its way to us. A receipt will
          follow by email.</p>"""
        return _thanks_page(body)
    name = ((session.get("customer_details") or {}).get("name") or "").strip()
    amt = (session.get("amount_total") or 0) / 100
    freq = (session.get("metadata") or {}).get("giving_frequency", "once")
    every = {"month": " every month", "year": " every year"}.get(freq, "")
    pending = session.get("payment_status") == "unpaid"   # ACH: debits over ~4 business days
    status = ("Your bank transfer is processing. It usually clears in about four business days, "
              "and we'll email your receipt once it does." if pending else
              "Your tax receipt will follow by email.")
    cancel = (f"<p class=\"note\">You can stop your {FREQS.get(freq, '').lower()} gift at any time "
              "from your donor page. The link is in your receipt email.</p>" if every else "")
    body = f"""<h1>Thank you{', ' + html.escape(name.split()[0]) if name else ''}.</h1>
  <div class="card"><b>${amt:,.2f}{every}</b> to {receipts.ORG_NAME}</div>
  <p class="lede">{status}</p>{cancel}
  <p class="note"><a href="/give">Make another gift</a></p>"""
    return _thanks_page(body)


def _thanks_page(body: str) -> str:
    return _page("Thank you", body)


# ------------------------------------------------------------------ routes
def _router():
    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
    r = APIRouter()
    nostore = {"Cache-Control": "no-store"}

    @r.get("/give", response_class=HTMLResponse)
    def give_page(f: str = "once"):
        return HTMLResponse(give_html(f), headers=nostore)

    @r.post("/give/checkout")
    async def give_checkout(req: Request):
        import server
        if not server._donor_rate_ok(req, limit=20):
            return HTMLResponse("Too many requests — try again shortly.", status_code=429)
        # A plain urlencoded form; parsed here because req.form() needs python-multipart,
        # which is not in requirements.lock.
        from urllib.parse import parse_qs
        form = {k: v[0] for k, v in parse_qs((await req.body()).decode("utf-8", "replace")).items()}
        freq = form.get("frequency") if form.get("frequency") in FREQS else "once"
        cents = parse_amount(form.get("amount") or form.get("preset") or "")
        if cents is None:
            return HTMLResponse(give_html(freq, f"Please choose an amount between ${MIN_USD} and "
                                                f"${MAX_USD:,}."), status_code=400, headers=nostore)
        try:
            sess = _stripe("POST", "/checkout/sessions",
                           data=checkout_params(freq, cents, server.WEB_BASE_URL))
        except Exception as e:  # noqa: BLE001
            print(f"[give] checkout failed: {e}")
            traceback.print_exc()
            return HTMLResponse(give_html(freq, "We couldn't open the payment page just now. "
                                                "Please try again in a minute."),
                                status_code=502, headers=nostore)
        return RedirectResponse(sess["url"], status_code=303)

    @r.post("/give/checkout/session")
    async def give_checkout_session(req: Request):
        """JSON for the in-page form: an embedded Checkout Session's client secret."""
        import server
        import stripe_fc
        if not server._donor_rate_ok(req, limit=20):
            return JSONResponse({"error": "Too many requests — try again shortly."}, status_code=429)
        try:
            body = await req.json()
        except ValueError:
            body = {}
        freq = body.get("frequency") if body.get("frequency") in FREQS else "once"
        cents = parse_amount(body.get("amount") or "")
        if cents is None:
            return JSONResponse({"error": f"Please choose an amount between ${MIN_USD} and "
                                          f"${MAX_USD:,}."}, status_code=400)
        try:
            sess = _stripe("POST", "/checkout/sessions",
                           data=checkout_params(freq, cents, server.WEB_BASE_URL, embedded=True))
        except Exception as e:  # noqa: BLE001
            print(f"[give] embedded checkout failed: {e}")
            traceback.print_exc()
            return JSONResponse({"error": "We couldn't open the payment form just now. "
                                          "Please try again in a minute."}, status_code=502)
        return JSONResponse({"client_secret": sess["client_secret"],
                             "publishable_key": stripe_fc.publishable_key()}, headers=nostore)

    @r.get("/give/thanks", response_class=HTMLResponse)
    def give_thanks(session_id: str = ""):
        sess = None
        if session_id.startswith("cs_"):
            try:
                sess = _stripe("GET", f"/checkout/sessions/{session_id}")
            except Exception:  # noqa: BLE001 — a thank-you never fails over a lookup
                traceback.print_exc()
                sess = None
        return HTMLResponse(thanks_html(sess), headers=nostore)

    @r.post("/give/webhook")
    async def give_webhook(req: Request):
        secret = os.environ.get("STRIPE_WEBHOOK_SECRET", "")
        if not secret:   # not wired yet: the nightly stripe_pull still brings gifts in
            return JSONResponse({"error": "webhook not configured"}, status_code=503)
        payload = await req.body()
        if not verify_signature(payload, req.headers.get("stripe-signature", ""), secret):
            return JSONResponse({"error": "bad signature"}, status_code=400)
        import asyncio
        try:
            res = await asyncio.to_thread(handle_event, json.loads(payload))
        except Exception as e:  # noqa: BLE001 — a 500 makes Stripe retry, which is what we want
            print(f"[give] webhook failed: {e}")
            traceback.print_exc()
            return JSONResponse({"error": "failed"}, status_code=500)
        return JSONResponse({"ok": True, **{k: v for k, v in res.items() if k != "individual_accounts"}})

    return r


router = _router()
