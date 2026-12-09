"""The general donate pages, and Google sign-in for people starting a fundraiser (28 Nov 2026).

  /give/home/india, /give/home/usa   a donate page in the fundraiser pages' design: the give form,
                                     the Avanti story the team edits (fundraiser_page.pitch_html),
                                     and a "Start a fundraiser" button. No totals and no match: a
                                     gift here is an ordinary gift to the charity, tied to no page.
                                     They sit beside the older /give and /give/india pages, which
                                     stay (those also take monthly gifts).
  /give/home/<home>/checkout         the same checkout as a fundraiser (fundraisers.checkout)
  /give/home/<home>/thanks           where Razorpay and Stripe send the donor back
  /give/signin?next=/give/start      "Continue with Google": any Google account

Starting a fundraiser (/give/start) needs a Google sign-in, so the organiser's email is one Google
has verified: it is where the "your page is live" and per-gift emails go (fundraiser_notify.py).
The sign-in asks only for the name and email address, and is stored in the session as `give_user`,
apart from the CRM's own `user`, so it never opens the CRM. Google returns to /oauth/callback (the
one redirect address registered for the app), which hands back to finish_signin() when the state
is ours.
"""
from __future__ import annotations

import html
import traceback

from fastapi import Request   # module level: route annotations are strings here

GIVE_SCOPES = ["openid", "https://www.googleapis.com/auth/userinfo.email",
               "https://www.googleapis.com/auth/userinfo.profile"]
HOMES = ("india", "usa")
TITLE = {"india": "Give to Avanti Fellows", "usa": "Give to Avanti Fellows USA"}   # order descriptions
# The page's own words (title, intro, the start-a-fundraiser box) are home_* fields of the pitch, so the
# team edits them on Fundraisers › Page content with the story every page shares.


def _stand_in(home: str) -> dict:
    """A fundraiser-shaped record for the give form and checkout: live, no match, no page."""
    return {"fundraiser_id": "", "status": "live", "home": home, "title": TITLE[home],
            "show_supporters": "", "organiser_email": "", "_base": f"/give/home/{home}",
            "_desc": "Gift via the Avanti Fellows giving page"}


def page_html(home: str) -> str:
    import fundraiser_page as fp
    import fundraisers as F
    f = _stand_in(home)
    p = fp.pitch(home)
    e = lambda k: html.escape((p.get(k) or "").strip())   # noqa: E731
    start = ""
    if e("home_start_button"):   # a cleared button hides the box
        start = (f'<div class="startbox"><div><b>{e("home_start_heading")}</b><span>{e("home_start_text")}</span></div>'
                 f'<a class="btn2" href="/give/start">{e("home_start_button")} ›</a></div>')
    title = e("home_title") or html.escape(TITLE[home])
    body = f"""<section class="ask"><h1>{title}</h1>
{f'<p class="by">{e("home_intro")}</p>' if e("home_intro") else ""}
<div class="hometop">{fp.gift_top(home, p)}</div>
{fp._give(f, F.totals(f, []), home, base=f["_base"])}
{start}</section>
{fp.pitch_html(home, p, with_top=False)}"""
    title = p.get("home_title") or TITLE[home]
    return fp.shell(home, title, body, fp.share_tags(title, p.get("gift_text") or p.get("home_intro") or "",
                                                     fp.pitch_share_url(home), f"/give/home/{home}"))


def thanks_html(home: str, paid=None, session: dict | None = None) -> str:
    import fundraiser_page as fp
    back = (f'<p class="lede"><a href="/give/home/{home}">Back to the giving page</a> · '
            '<a href="/give/start">Start your own fundraiser</a></p>')
    if paid is False:
        msg = ("<h1>We couldn't confirm your payment here.</h1><p class=\"lede\">If money left your account, "
               "your gift has reached us and a receipt will follow by email.</p>")
    elif session and session.get("payment_status") == "unpaid":
        msg = ("<h1>Thank you.</h1><p class=\"lede\">Your bank transfer is processing. It usually clears in "
               "about four business days, and your receipt follows by email.</p>")
    else:
        msg = "<h1>Thank you.</h1><p class=\"lede\">Your gift has been received. Your receipt will follow by email.</p>"
    return fp.shell(home, "Thank you", f'<section class="ask">{msg}{back}</section>')


# ------------------------------------------------------------------ Google sign-in
def signed_in(req) -> dict | None:
    """{email, name} of whoever may start a fundraiser: a public Google sign-in, or a CRM user."""
    g = req.session.get("give_user")
    if isinstance(g, dict) and g.get("email"):
        return g
    if req.session.get("user"):
        return {"email": req.session["user"], "name": ""}
    return None


def _safe_next(nxt: str) -> str:
    return nxt if nxt.startswith("/give/") and not nxt.startswith("//") else "/give/start"


def start_signin(req, nxt: str):
    from fastapi.responses import RedirectResponse
    import server
    if not server._CLIENT_CONFIG:
        return RedirectResponse(_safe_next(nxt))
    flow = server._flow(GIVE_SCOPES, "/oauth/callback")
    url, state = flow.authorization_url(prompt="select_account")
    req.session.update({"st_give": state, "cv_give": flow.code_verifier, "next_give": _safe_next(nxt)})
    return RedirectResponse(url)


def is_mine(req) -> bool:
    """Is this /oauth/callback the end of a give sign-in (not a CRM login)?"""
    st = req.session.get("st_give")
    return bool(st) and req.query_params.get("state") == st


def finish_signin(req):
    from fastapi.responses import RedirectResponse
    import server
    nxt = req.session.pop("next_give", "/give/start")
    state, cv = req.session.pop("st_give", None), req.session.pop("cv_give", None)
    if req.query_params.get("error"):
        return RedirectResponse(nxt)
    try:
        from google.auth.transport import requests as g_requests
        from google.oauth2 import id_token
        flow = server._flow(GIVE_SCOPES, "/oauth/callback", state=state)
        flow.code_verifier = cv
        flow.fetch_token(authorization_response=server._authorization_response(req))
        info = id_token.verify_oauth2_token(flow.credentials.id_token, g_requests.Request(),
                                            server._CLIENT_CONFIG["web"]["client_id"])
    except Exception:  # noqa: BLE001 — a failed sign-in sends them back to try again
        traceback.print_exc()
        return RedirectResponse(nxt)
    if info.get("email") and info.get("email_verified", True):
        req.session["give_user"] = {"email": info["email"].lower(), "name": (info.get("name") or "")[:100]}
    return RedirectResponse(nxt)


def signin_html() -> str:
    import giving
    import giving_india
    body = """<h1>Start a fundraiser</h1>
  <p class="lede">Raise money for Avanti Fellows with your own page: a birthday, a run, an office drive.
    Gifts go straight to Avanti Fellows, never to you, and the team reviews each page before it goes live.</p>
  <p class="lede">Sign in with Google so we can reach you about your page. We only see your name and email
    address.</p>
  <p><a class="gbtn" href="/give/signin?next=/give/start">Continue with Google</a></p>
  <style>.gbtn{display:inline-block;background:#1a73e8;color:#fff;padding:13px 24px;border-radius:10px;
    text-decoration:none;font-weight:600}.gbtn:hover{background:#1558b8}</style>"""
    return giving._page("Start a fundraiser", body, giving_india._brand())


# ------------------------------------------------------------------ routes
def install_routes(r) -> None:
    from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
    import fundraisers as F
    import giving
    nostore = {"Cache-Control": "no-store"}

    @r.get("/give/home", response_class=HTMLResponse)
    def give_home_root():
        return RedirectResponse("/give/home/india")

    @r.get("/give/home/{home}", response_class=HTMLResponse)
    def give_home_page(home: str):
        if home not in HOMES:
            return RedirectResponse("/give/home/india")
        return HTMLResponse(page_html(home), headers=nostore)

    @r.post("/give/home/{home}/checkout")
    async def give_home_checkout(home: str, req: Request):
        import server
        if home not in HOMES:
            return JSONResponse({"error": "No such page."}, status_code=404)
        if not server._donor_rate_ok(req, limit=20):
            return JSONResponse({"error": "Too many requests — try again shortly."}, status_code=429)
        try:
            form = await req.json()
        except ValueError:
            form = {}
        try:
            out, code = F.checkout(_stand_in(home), form if isinstance(form, dict) else {}, server.WEB_BASE_URL)
        except Exception as e:  # noqa: BLE001
            print(f"[give/home] checkout failed: {e}")
            traceback.print_exc()
            return JSONResponse({"error": "We couldn't open the payment window just now. "
                                          "Please try again in a minute."}, status_code=502)
        return JSONResponse(out, status_code=code, headers=nostore)

    @r.get("/give/home/{home}/thanks", response_class=HTMLResponse)
    def give_home_thanks(home: str, paid: str = "", session_id: str = ""):
        if home not in HOMES:
            return RedirectResponse("/give/home/india")
        sess = None
        if session_id.startswith("cs_"):
            try:
                sess = giving._stripe("GET", f"/checkout/sessions/{session_id}")
            except Exception:  # noqa: BLE001 — a thank-you never fails over a lookup
                traceback.print_exc()
        return HTMLResponse(thanks_html(home, {"1": True, "0": False}.get(paid), sess), headers=nostore)

    @r.get("/give/signin")
    def give_signin(req: Request, next: str = "/give/start"):  # noqa: A002 — the query parameter's name
        return start_signin(req, next)

    @r.get("/give/signout")
    def give_signout(req: Request):
        req.session.pop("give_user", None)
        return RedirectResponse("/give/start")
