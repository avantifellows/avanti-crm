"""Our giving form, embedded in another site's page — for the donate pages on
avantifellowsusa.org (WordPress) and avantifellows.org (Webflow).

The host page adds one tag where the form should go:

    <script src="https://crm.avantifellows.org/give/embed.js" data-entity="usa" async></script>
    <script src="https://crm.avantifellows.org/give/embed.js" data-entity="india" async></script>

or, where a page can only take scripts in its head/footer (Webflow page settings), put an empty
element where the form goes and point at it: data-target="#af-give".

embed.js loads the form's markup and styles from /give/embed/<entity> into a shadow root
(so neither the site's theme nor our CSS can disturb the other) and runs the same flow as
our own pages: Stripe's payment form mounts on the host page right under ours; Razorpay
Checkout opens over it. After paying, the donor lands on our thank-you page.

The browser on the host site calls our JSON endpoints (/give/checkout/session,
/give/india/checkout/session, /give/india/verify) cross-origin, so EmbedCORS answers those
calls for the sites in ORIGINS only (AVANTI_GIVE_EMBED_ORIGINS overrides).
"""
from __future__ import annotations

import json
import os
import re

from fastapi import APIRouter

ORIGINS = {o.strip().rstrip("/") for o in os.environ.get(
    "AVANTI_GIVE_EMBED_ORIGINS",
    "https://avantifellowsusa.org,https://www.avantifellowsusa.org,"
    "https://avantifellows.org,https://www.avantifellows.org,https://avantifellows.webflow.io"
).split(",") if o.strip()}
CORS_PATHS = ("/give/checkout/session", "/give/india/checkout/session", "/give/india/verify")


class EmbedCORS:
    """ASGI middleware: lets the two donate sites call the giving JSON endpoints."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] not in CORS_PATHS:
            return await self.app(scope, receive, send)
        origin = next((v.decode() for k, v in scope.get("headers") or [] if k == b"origin"), "")
        if origin not in ORIGINS:
            return await self.app(scope, receive, send)
        cors = [(b"access-control-allow-origin", origin.encode()), (b"vary", b"Origin")]
        if scope["method"] == "OPTIONS":
            from starlette.responses import Response
            await Response(status_code=204, headers={
                "access-control-allow-origin": origin, "vary": "Origin",
                "access-control-allow-methods": "POST", "access-control-allow-headers": "content-type",
                "access-control-max-age": "86400"})(scope, receive, send)
            return

        async def send_cors(msg):
            if msg["type"] == "http.response.start":
                msg = dict(msg, headers=list(msg.get("headers") or []) + cors)
            await send(msg)
        await self.app(scope, receive, send_cors)


def _css(entity: str) -> str:
    """The giving pages' own stylesheet (giving._page), reused inside the shadow root."""
    import giving
    import giving_india
    brand = giving.USA_BRAND if entity == "usa" else giving_india._brand()
    css = re.search(r"<style>(.*?)</style>", giving._page("", "", brand), re.S).group(1)
    return css + (f":host {{ display:block; color:{giving.INK}; line-height:1.5; text-align:left; "
                  "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Helvetica,Arial,sans-serif; }"
                  " .err[hidden] { display:none; }")


def fragment(entity: str) -> str:
    """What embed.js puts in its shadow root: styles, the form, and its settings."""
    import giving
    import giving_india
    if entity == "india":
        markup = giving_india.give_html("once", markup_only=True)
        cfg = {"entity": "india", "presets": giving_india.PRESETS, "pick": giving_india.DEFAULT_PICK,
               "symbol": "₹", "locale": "en-IN", "session": "/give/india/checkout/session",
               "verify": "/give/india/verify", "thanks": "/give/india/thanks"}
    else:
        markup = giving.give_html("once", markup_only=True)
        cfg = {"entity": "usa", "presets": giving.PRESETS, "pick": giving.DEFAULT_PICK,
               "symbol": "$", "locale": "en-US", "session": "/give/checkout/session"}
    return (f"<style>{_css(entity)}</style>{markup}"
            f'<script type="application/json" id="cfg">{json.dumps(cfg)}</script>')


EMBED_JS = r"""(function () {
  var me = document.currentScript;
  if (!me || !me.parentNode || !document.documentElement.attachShadow) return;
  var base = new URL(me.src).origin, ent = me.getAttribute("data-entity") === "india" ? "india" : "usa";
  var host = document.createElement("div"), pay = document.createElement("div");
  var slot = me.getAttribute("data-target") && document.querySelector(me.getAttribute("data-target"));
  if (slot) { slot.appendChild(host); slot.appendChild(pay); }
  else { me.parentNode.insertBefore(host, me); me.parentNode.insertBefore(pay, me); }
  var root = host.attachShadow({mode: "open"});
  fetch(base + "/give/embed/" + ent).then(function (r) { if (!r.ok) throw r; return r.text(); })
    .then(function (h) { root.innerHTML = h; start(JSON.parse(root.getElementById("cfg").textContent)); })
    .catch(function (x) {
      console.error("Avanti giving form failed to load", x);
      root.innerHTML = '<p>Our donation form couldn\'t load. <a href="' + base +
        (ent === "india" ? "/give/india" : "/give") + '">Give here instead</a>.</p>';
    });

  function load(src, ready) {
    return new Promise(function (ok, bad) {
      if (ready()) return ok();
      var s = document.createElement("script"); s.src = src; s.onload = ok; s.onerror = bad;
      document.head.appendChild(s);
    });
  }

  function start(c) {
    var $ = function (id) { return root.getElementById(id); };
    var form = $("give"), chips = $("chips"), other = $("amount"), go = $("go"), err = $("err");
    var WORD = {once: "", month: " a month", year: " a year"};
    form.action = base + form.getAttribute("action"); form.target = "_top";   // no-JS-style fallback
    // form.elements.frequency is the radio group (its .value = the checked one) or, when a side
    // offers one-time gifts only (AF India while RECURRING is off), a single hidden input.
    var freq = function () { return form.elements.frequency.value || "once"; };
    var money = function (n) { return c.symbol + n.toLocaleString(c.locale); };
    function label() {
      var p = form.querySelector("input[name=preset]:checked"), v = other.value.trim() || (p && p.value);
      var n = parseFloat(String(v || "").replace(/[$₹,]/g, ""));
      go.textContent = n > 0 ? "Give " + money(n) + WORD[freq()] : "Continue to payment";
    }
    function drawChips() {
      var f = freq();
      chips.innerHTML = c.presets[f].map(function (a) {
        return '<label class="opt"><input type="radio" name="preset" value="' + a + '"' +
          (a === c.pick[f] && !other.value ? " checked" : "") + "><span>" + money(a) + "</span></label>";
      }).join("");
    }
    function fail(msg) { err.textContent = msg; err.hidden = false; go.disabled = false; }
    form.addEventListener("change", function (e) {
      if (e.target.name === "frequency") drawChips();
      if (e.target.name === "preset") other.value = "";
      label();
    });
    other.addEventListener("input", function () {
      if (other.value) form.querySelectorAll("input[name=preset]").forEach(function (r) { r.checked = false; });
      label();
    });
    label();

    form.addEventListener("submit", async function (e) {
      e.preventDefault(); go.disabled = true; err.hidden = true;
      var data = Object.fromEntries(new FormData(form).entries());
      if (!data.amount) data.amount = data.preset || "";
      var j;
      try {
        var r = await fetch(base + c.session, {method: "POST", headers: {"Content-Type": "application/json"},
                                                body: JSON.stringify(data)});
        j = await r.json();
        if (!r.ok) return fail(j.error);
      } catch (x) { return form.submit(); }
      if (c.entity === "usa") return stripe(j);
      return razorpay(j);
    });

    async function stripe(j) {
      try {
        await load("https://js.stripe.com/v3/", function () { return window.Stripe; });
        var co = await Stripe(j.publishable_key).initEmbeddedCheckout(
          {fetchClientSecret: function () { return Promise.resolve(j.client_secret); }});
      } catch (x) { return form.submit(); }
      var back = document.createElement("button");
      back.type = "button"; back.textContent = "← Change amount";
      back.style.cssText = "background:none;border:0;color:#CD4638;font-weight:600;cursor:pointer;margin:0 0 12px;padding:0;font-size:15px";
      var box = document.createElement("div");
      pay.innerHTML = ""; pay.appendChild(back); pay.appendChild(box);
      host.style.display = "none"; co.mount(box);
      pay.scrollIntoView({behavior: "smooth", block: "start"});
      back.onclick = function () { co.destroy(); pay.innerHTML = ""; host.style.display = ""; go.disabled = false; };
    }

    async function razorpay(opts) {
      try {
        await load("https://checkout.razorpay.com/v1/checkout.js", function () { return window.Razorpay; });
      } catch (x) { return form.submit(); }
      opts.handler = async function (resp) {
        var v = await fetch(base + c.verify, {method: "POST", headers: {"Content-Type": "application/json"},
                                              body: JSON.stringify(resp)});
        window.top.location.href = base + c.thanks + "?paid=" + (v.ok ? "1" : "0");
      };
      opts.modal = {ondismiss: function () { go.disabled = false; }};
      var rzp = new Razorpay(opts);
      rzp.on("payment.failed", function () {
        fail("That payment didn't go through, and nothing was charged. Please try again, or use another method.");
      });
      rzp.open();
    }
  }
})();
"""


def _router():
    from fastapi.responses import HTMLResponse, Response
    r = APIRouter()

    @r.get("/give/embed.js")
    def embed_js():
        return Response(EMBED_JS, media_type="text/javascript",
                        headers={"Cache-Control": "public, max-age=300"})

    @r.get("/give/embed/{entity}", response_class=HTMLResponse)
    def embed_fragment(entity: str):
        if entity not in ("usa", "india"):
            return HTMLResponse("not found", status_code=404)
        # read cross-origin by embed.js on the donate sites; it is public markup
        return HTMLResponse(fragment(entity), headers={"Access-Control-Allow-Origin": "*",
                                                       "Cache-Control": "public, max-age=300"})

    return r


router = _router()
