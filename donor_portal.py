"""Public donor portal — a branded, read-only per-account Giving page showing a donor's RECEIVED
gifts + links to download their receipts. Served at /donor/<token> (token = random, revocable,
stored on accounts.public_token; never account_id). No login.

Both entities: AF USA gifts (US receipts) and AF India gifts (80G receipts,
india_80g_receipts.py). A donor who gave to both sees two sections, each with its own total in
its own currency — never one number across currencies. The page carries the branding and
registration line of whichever organisation(s) the donor gave to.

Receipts stream through the app (token-scoped, gift_receipts.py), so the shared-drive PDFs stay
private. This module owns the routes, the data and the HTML.
"""
import html
import traceback

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import account_gifts
import gift_receipts
import receipts

# Reuse the receipt brand palette + logo so the page matches the PDFs the donor downloads.
CREAM, INK, AMBER, TERRA, LINE, MUTED, CARD = (
    "#FDFAF1", "#141413", "#B5610A", "#CD4638", "#E7E0CF", "#8C8472", "#FBF4E6")

# One entry per organisation the page can show. The registration lines match the legal pages
# (legal_pages.ENTITIES) and the receipts each organisation issues.
ORGS = {
    "AF USA": {"name": "Avanti Fellows USA", "currency": "USD",
               "reg": f"501(c)(3), EIN {receipts.ORG_EIN}",
               "site": receipts.ORG_SITE, "email": receipts.ORG_EMAIL},
    "AF India": {"name": "Avanti Fellows (India)", "currency": "INR",
                 "reg": "registered under Sections 12A and 80G of the Income-tax Act, 1961",
                 "site": "avantifellows.org", "email": "contact@avantifellows.org"},
}


def _logo_img(entities: list, alt: str) -> str:
    """AF USA's full logo on a USA-only page. Its wordmark says "USA", so an India or a
    both-organisations page shows the sunburst alone — the mark the India /give page uses."""
    if entities == ["AF USA"]:
        return f'<img src="data:image/png;base64,{receipts._LOGO_PNG_B64}" alt="{html.escape(alt)}">'
    import giving_india
    return f'<img class="mark" src="{giving_india._mark_uri()}" alt="{html.escape(alt)}">'


def _recurring_html(recurring: list, token: str, notice: str) -> str:
    """The donor's running monthly / annual gifts, each with a Cancel button
    (giving_recurring.py). Empty when there are none and nothing to report."""
    msg = {"cancelled": "Your recurring gift has been cancelled. No further payments will be taken.",
           "error": "We couldn't cancel that just now. Please try again, or email us and we'll do it."
           }.get(notice, "")
    if not recurring and not msg:
        return ""
    rows = "".join(
        f'<tr><td>{html.escape(g["amount_str"])} {html.escape(g["frequency"])}</td>'
        f'<td class="mth">{ORGS["AF India" if g["entity"] == "AF India" else "AF USA"]["name"]}</td>'
        f'<td class="rc"><form method="post" action="/donor/{html.escape(token)}/recurring/cancel" '
        f'onsubmit="return confirm(\'Stop this {html.escape(g["frequency"])} gift? No further payments will be taken.\')">'
        f'<input type="hidden" name="platform" value="{html.escape(g["platform"])}">'
        f'<input type="hidden" name="sub" value="{html.escape(g["sub_id"])}">'
        f'<button class="cx" type="submit">Cancel</button></form></td></tr>'
        for g in recurring)
    note = f'<p class="notice">{html.escape(msg)}</p>' if msg else ""
    table = (f'<table class="rec"><thead><tr><th>Gift</th><th class="mth">To</th><th class="rc"></th>'
             f'</tr></thead><tbody>{rows}</tbody></table>') if recurring else ""
    return f'<h2>Recurring gifts</h2>{note}{table}'




# ------------------------------------------------------------------ data

def _inr(n: float) -> str:
    """₹ with Indian digit grouping (₹1,00,000), which is how an Indian donor reads an amount."""
    s = f"{abs(round(n)):d}"
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ("-" if n < 0 else "") + "₹" + ",".join(parts + [tail])


def _money(amount, currency: str) -> str:
    import server
    return _inr(float(amount or 0)) if currency == "INR" else server._fmt_money(amount, currency)


def _totals(by_cur: dict, currency: str) -> str:
    """{currency: amount} → "$2,500" (or "₹50,000 + $100" if an entity ever took two)."""
    return " + ".join(_money(v, c) for c, v in by_cur.items() if v) or _money(0, currency)


# AF India platforms whose name means nothing to a donor (the rest read fine: "NEFT",
# "Razorpay (upi)", "Benevity").
_INDIA_HOW = {"Audited-Financials": "Year total, from our audited accounts",
              "Bank-Wire": "Bank transfer"}


def _method(d: dict) -> str:
    if (d.get("entity") or "") == "AF India":   # receipts.derived_method is the US receipt's line
        plat = d.get("platform") or ""
        how = (_INDIA_HOW.get(plat) or d.get("payment_method") or plat).strip()
        no = (d.get("receipt_no") or "").strip()
        return " · ".join(x for x in (how, f"80G receipt {no}" if no else "") if x)
    return receipts.derived_method(d)


def section(account_id: str, entity: str, donations: list | None = None) -> dict:
    """One organisation's part of the page — account_gifts, the same rule as the account page:
    gifts [{date, amount_str, method, receipt_did, matches: [same, + company]}] newest first
    (receipt_did='' when there is no PDF to download, e.g. platform-issued), pending [same] =
    on its way, total_str / matched_str in that entity's currency."""
    import webdb
    g = account_gifts.for_account(account_id, webdb.rows("donations") if donations is None else donations,
                                  entity=entity)
    cur = ORGS[entity]["currency"]

    def line(d):
        return {"date": receipts.fmt_date(d.get("date") or ""),
                "amount_str": _money(float(d.get("amount") or 0), d.get("currency") or cur),
                "method": _method(d),
                "company": d.get("company") or d.get("legal_entity") or "",
                "receipt_did": d["donation_id"] if gift_receipts.has_receipt(d) else ""}
    return {"entity": entity, "org": ORGS[entity]["name"], "has_rows": bool(g["rows"]),
            "gifts": [dict(line(d), matches=[line(m) for m in d["matches"]]) for d in g["gifts"]],
            "pending": [dict(line(d), receipt_did="") for d in g["pending"]],
            "total_str": _totals(g["received"], cur),
            "matched_str": " + ".join(_money(v, c) for c, v in g["matched"].items() if v)}


def _home_entity(acct: dict) -> str:
    """Which organisation an account with no gifts yet belongs to: its grants', read the way the
    account page does (a grant with no entity is AF India's)."""
    import server
    name = acct.get("account_name") or ""
    grants = [g for g in server._rows("grants")
              if name and g.get("account") == name and not server._is_archived(g.get("archived"))]
    return "AF India" if any((g.get("entity") or "AF India") != "AF USA" for g in grants) else "AF USA"


def sections(acct: dict) -> list[dict]:
    """The page's sections: AF USA then AF India, each only if the donor has gifts there; an
    account with none gets its home organisation's empty section."""
    import webdb
    donations = webdb.rows("donations", "account_id = ?", (acct["account_id"],))
    out = [s for s in (section(acct["account_id"], e, donations) for e in gift_receipts.ENTITIES)
           if s["has_rows"]]
    return out or [section(acct["account_id"], _home_entity(acct), donations)]


# ------------------------------------------------------------------ HTML

def _row(g: dict, token: str, cls: str = "", date: str = None, note: str = "") -> str:
    rc = (f'<a class="dl" href="/donor/{html.escape(token)}/receipt/{html.escape(g["receipt_did"])}">Download</a>'
          if g.get("receipt_did") else f'<span class="muted">{html.escape(note or "—")}</span>')
    return (f'<tr class="{cls}"><td class="dt">{html.escape(g["date"] if date is None else date)}</td>'
            f'<td class="amt">{html.escape(g["amount_str"])}</td>'
            f'<td class="mth">{html.escape(g.get("method") or "")}</td><td class="rc">{rc}</td></tr>')


def _section_html(s: dict, token: str, titled: bool, between: str = "") -> str:
    """One organisation's total card + gift table. `between` (the recurring gifts, on a
    one-organisation page) sits between the two, where it always has."""
    gifts, pending = s.get("gifts") or [], s.get("pending") or []
    body_rows = "".join(_row(g, token, "pend", note="Processing") for g in pending)
    for g in gifts:
        body_rows += _row(g, token)
        for m in g.get("matches") or []:
            body_rows += _row(dict(m, method=f"Matched by {m.get('company') or 'your employer'}"),
                              token, "match", date="↳")
    if not body_rows:
        body_rows = '<tr><td colspan="4" class="muted" style="padding:24px;text-align:center">No recorded gifts yet.</td></tr>'
    matched = s.get("matched_str") or ""
    total_sub = (f'<div class="sub">including {html.escape(matched)} matched by your employer</div>'
                 if matched else "")
    pend_note = ('<p class="muted" style="font-size:13px;margin:-10px 0 18px">A gift marked '
                 '<b>Processing</b> is on its way to us; it joins your total, with its receipt, '
                 'once it reaches our bank.</p>') if pending else ""
    rc_head = "80G receipt" if s.get("entity") == "AF India" else "Receipt"
    title = f'<h2 class="org">{html.escape(s.get("org") or "")}</h2>' if titled else ""
    return f"""{title}
  <div class="total"><span class="lbl">Total received</span><div><div class="val">{html.escape(s.get("total_str") or "")}</div>{total_sub}</div></div>
  {pend_note}
  {between}
  <table><thead><tr><th class="dt">Date</th><th class="amt">Amount</th><th class="mth">Method</th>
    <th class="rc">{rc_head}</th></tr></thead><tbody>{body_rows}</tbody></table>"""


def portal_html(donor_name: str, secs: list, token: str,
                recurring: list | None = None, notice: str = "") -> str:
    """secs = sections(acct): one per organisation the donor gave to (see section()).
    recurring: giving_recurring.for_account; notice: the outcome of a Cancel click."""
    secs = secs or [section_placeholder()]
    both = len(secs) > 1
    rec = _recurring_html(recurring or [], token, notice)
    if both:
        brand, sub = "Avanti Fellows", "USA and India · Your giving summary"
        body = (rec + '<p class="muted" style="font-size:13px">You have given to both Avanti Fellows '
                'USA and Avanti Fellows in India. Each keeps its own record and issues its own '
                'receipts, in its own currency, so they are shown separately.</p>'
                + "".join(_section_html(s, token, True) for s in secs))
    else:
        brand, sub = secs[0]["org"], "Your giving summary"
        body = _section_html(secs[0], token, False, rec)
    foot = "<br>".join(
        f'{html.escape(o["name"])} · {html.escape(o["reg"])} · {html.escape(o["site"])}'
        for o in (ORGS[s["entity"]] for s in secs))
    emails = " or ".join(dict.fromkeys(html.escape(ORGS[s["entity"]]["email"]) for s in secs))
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Your giving — {html.escape(brand)}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ margin:0; background:{CREAM}; color:{INK};
    font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif; line-height:1.5; }}
  .wrap {{ max-width:760px; margin:0 auto; padding:32px 20px 64px; }}
  .top {{ display:flex; align-items:center; gap:14px; border-bottom:1px solid {LINE}; padding-bottom:18px; }}
  .top img {{ height:44px; }}
  .top img.mark {{ width:44px; }}
  .top .org {{ font-weight:700; font-size:15px; }}
  .top .sub {{ color:{MUTED}; font-size:12px; }}
  h1 {{ font-size:26px; margin:26px 0 4px; font-weight:700; }}
  .lede {{ color:{MUTED}; margin:0 0 22px; }}
  .total {{ background:{CARD}; border:1px solid {LINE}; border-radius:10px; padding:16px 18px; margin-bottom:22px;
    display:flex; justify-content:space-between; align-items:baseline; }}
  .total .lbl {{ color:{MUTED}; font-size:13px; text-transform:uppercase; letter-spacing:.04em; }}
  .total .val {{ font-size:24px; font-weight:700; color:{AMBER}; }}
  table {{ width:100%; border-collapse:collapse; font-size:14px; }}
  th {{ text-align:left; color:{MUTED}; font-weight:600; font-size:12px; text-transform:uppercase;
    letter-spacing:.03em; border-bottom:1px solid {LINE}; padding:10px 10px; }}
  td {{ padding:12px 10px; border-bottom:1px solid {LINE}; vertical-align:top; }}
  td.amt {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
  th.amt {{ text-align:right; }}
  td.mth {{ color:{MUTED}; }}
  .dl {{ color:{TERRA}; text-decoration:none; font-weight:600; }}
  .dl:hover {{ text-decoration:underline; }}
  .muted {{ color:{MUTED}; }}
  tr.match td {{ color:{MUTED}; font-size:13px; padding-top:4px; }}
  tr.pend td.amt {{ color:{MUTED}; }}
  .total .sub {{ color:{MUTED}; font-size:12px; text-align:right; }}
  h2 {{ font-size:18px; margin:26px 0 10px; }}
  h2.org {{ margin-top:34px; }}
  table.rec {{ margin-bottom:26px; }}
  .cx {{ background:none; border:1px solid {LINE}; border-radius:6px; padding:5px 12px; color:{TERRA};
    font-weight:600; cursor:pointer; font-size:13px; }}
  .cx:hover {{ border-color:{TERRA}; }}
  .notice {{ background:{CARD}; border:1px solid {LINE}; border-radius:8px; padding:10px 12px; }}
  .foot {{ margin-top:28px; color:{MUTED}; font-size:12px; border-top:1px solid {LINE}; padding-top:16px; }}
</style></head><body><div class="wrap">
  <div class="top">{_logo_img([x["entity"] for x in secs], brand)}
    <div><div class="org">{html.escape(brand)}</div><div class="sub">{html.escape(sub)}</div></div></div>
  <h1>Thank you, {html.escape(donor_name)}.</h1>
  <p class="lede">Your support helps talented students from low-income families in India reach top
    engineering and medical colleges. Below is a record of your gifts and your receipts.</p>
  {body}
  <div class="foot">{foot}<br>
    This is a private summary shared with you. Questions? {emails}</div>
</div></body></html>"""


def section_placeholder() -> dict:
    """An empty AF USA section, for a caller that passes no sections."""
    return {"entity": "AF USA", "org": ORGS["AF USA"]["name"], "has_rows": False, "gifts": [],
            "pending": [], "total_str": "$0", "matched_str": ""}


# ------------------------------------------------------------------ routes

def _router():
    from fastapi.responses import HTMLResponse, JSONResponse
    r = APIRouter()

    @r.get("/donor/{token}", response_class=HTMLResponse)
    def donor_portal_page(token: str, req: Request):   # sync: runs off the event loop
        """Public, login-exempt (server._is_public), read-only: a donor's giving history +
        receipt downloads, keyed by a random revocable token (never the account_id).
        Invalid/revoked token → 404."""
        import giving_recurring
        import server
        if not server._donor_rate_ok(req):
            return HTMLResponse("Too many requests — try again shortly.", status_code=429)
        acct = server._account_by_token(token)
        if not acct:
            return HTMLResponse("This link is not valid or has been revoked.", status_code=404)
        try:
            secs = sections(acct)
        except Exception as e:  # noqa: BLE001 — a real error status, with the trace in the log
            print(f"[donor-portal] {acct['account_id']}: {e}")
            traceback.print_exc()
            return HTMLResponse("We couldn't load your giving just now. Please try again shortly.",
                                status_code=500)
        name = (acct.get("account_name") or "Friend of Avanti").strip()
        return HTMLResponse(portal_html(name, secs, token, giving_recurring.for_account(acct["account_id"]),
                                        req.query_params.get("recurring", "")),
                            headers={"Cache-Control": "private, no-store"})

    @r.get("/donor/{token}/receipt/{did}")
    def donor_portal_receipt(token: str, did: str, req: Request):
        """A donor's receipt PDF, streamed from the private Drive. The token must own the gift,
        and the gift must be a received AF USA or AF India gift with a filed receipt."""
        import server
        import webdb
        if not server._donor_rate_ok(req):
            return JSONResponse({"error": "rate limited"}, status_code=429)
        acct = server._account_by_token(token)
        if not acct:
            return JSONResponse({"error": "not found"}, status_code=404)
        d = webdb.one("donations", "donation_id", did)
        if (not d or d.get("account_id") != acct["account_id"]
                or (d.get("entity") or "") not in gift_receipts.ENTITIES
                or not account_gifts.counts(d)):
            return JSONResponse({"error": "not found"}, status_code=404)
        return gift_receipts.pdf_response(d)

    return r


router = _router()
