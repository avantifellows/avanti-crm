"""Recurring gifts on the donor portal: list a donor's monthly / annual giving-page gifts
and let them cancel one themselves, from their existing /donor/<token> page.

A recurring gift is found from the donor's own donations: giving-page gifts carry
"giving page: monthly · sub_…" in their notes (stripe_api_import / razorpay_api_import),
and the row's platform says whether sub_… is a Stripe or a Razorpay subscription. Its live
status comes from the provider each time the page is shown, so a gift cancelled in a
dashboard disappears here too. Cancelling checks the subscription belongs to the token's
account (it must appear on one of that account's donations) before calling the provider.
"""
from __future__ import annotations

import re
import traceback

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here

import webdb

_SUB = re.compile(r"giving page: (monthly|annual)\b.*?·\s*(sub_\w+)")
_LIVE = {"Stripe": {"active", "trialing", "past_due", "unpaid", "incomplete"},
         "Razorpay": {"created", "authenticated", "active", "pending", "halted"}}


def _status(platform: str, sub_id: str) -> str:
    """The provider's status for a subscription, or "" if it couldn't be read."""
    try:
        if platform == "Stripe":
            import giving
            return giving._stripe("GET", f"/subscriptions/{sub_id}").get("status", "")
        import giving_india
        return giving_india._rzp("GET", f"/subscriptions/{sub_id}").get("status", "")
    except Exception as e:  # noqa: BLE001 — the portal still renders
        print(f"[recurring] status {platform} {sub_id}: {e}")
        traceback.print_exc()
        return ""


def _subs(account_id: str) -> dict:
    """{(platform, sub_id): newest donation row} for an account's recurring page gifts."""
    out: dict = {}
    for d in webdb.rows("donations", "account_id = ? AND notes LIKE 'giving page:%'",
                        (account_id,)):
        if d.get("platform") not in _LIVE:
            continue
        m = _SUB.search(d.get("notes") or "")
        if not m:
            continue
        k = (d["platform"], m.group(2))
        if k not in out or (d.get("date") or "") > (out[k].get("date") or ""):
            out[k] = d
    return out


def for_account(account_id: str) -> list[dict]:
    """The donor's recurring gifts that are still running, for the portal."""
    import server
    out = []
    for (platform, sub_id), d in sorted(_subs(account_id).items()):
        status = _status(platform, sub_id)
        if status and status not in _LIVE[platform]:
            continue        # cancelled / completed / expired: nothing to stop
        freq = _SUB.search(d["notes"]).group(1)
        out.append({"platform": platform, "sub_id": sub_id, "frequency": freq,
                    "amount_str": server._fmt_money(float(d.get("amount") or 0),
                                                    d.get("currency") or "USD"),
                    "entity": d.get("entity") or "", "since": d.get("date") or ""})
    return out


def cancel(account_id: str, platform: str, sub_id: str) -> None:
    """Stop a recurring gift now. Refuses a subscription that isn't this account's."""
    if (platform, sub_id) not in _subs(account_id):
        raise PermissionError("not this donor's recurring gift")
    if platform == "Stripe":
        import giving
        giving._stripe("DELETE", f"/subscriptions/{sub_id}")
    else:
        import giving_india
        giving_india._rzp("POST", f"/subscriptions/{sub_id}/cancel", {"cancel_at_cycle_end": 0})
    webdb.log("accounts", account_id, "donor-portal",
              f"donor cancelled their recurring gift ({platform} {sub_id})", "donor")


def _router():
    from urllib.parse import parse_qs

    from fastapi.responses import HTMLResponse, RedirectResponse
    r = APIRouter()

    @r.post("/donor/{token}/recurring/cancel")
    async def cancel_recurring(token: str, req: Request):
        import server
        if not server._donor_rate_ok(req, limit=20):
            return HTMLResponse("Too many requests — try again shortly.", status_code=429)
        acct = server._account_by_token(token)
        if not acct:
            return HTMLResponse("This link is not valid or has been revoked.", status_code=404)
        form = {k: v[0] for k, v in parse_qs((await req.body()).decode("utf-8", "replace")).items()}
        try:
            cancel(acct["account_id"], form.get("platform", ""), form.get("sub", ""))
        except PermissionError:
            return HTMLResponse("That recurring gift isn't on this page.", status_code=404)
        except Exception as e:  # noqa: BLE001
            print(f"[recurring] cancel failed: {e}")
            traceback.print_exc()
            return RedirectResponse(f"/donor/{token}?recurring=error", status_code=303)
        return RedirectResponse(f"/donor/{token}?recurring=cancelled", status_code=303)

    return r


router = _router()
