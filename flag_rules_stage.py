"""Flag rules about where the grant and the relationship stand: the renewal clock and the AI's
read of the donor's channel.

Moved unchanged from compliance.flags() (Dec 2026, PR 2 of the grant page redesign).

  REN-NOTSTARTED  grant_renewals.needs_renewal owns the rule (it also feeds the Giving
                  Pipeline's faint "renewal missing" rows, so it stays there); this is the flag.
                  Unknown when the context has no set of renewed grants.
  CONCERN         the account's AI summary concern, less any the team closed or dismissed
                  (concern_tasks.live owns that). About one grant it rides on that grant; about
                  giving in general, on every committed grant of the account. Its severity is
                  whatever the AI set, red or amber. Unknown when the context has no concerns.
"""
from __future__ import annotations

import datetime as _dt

import grant_renewals
from flag_engine import COMMITTED, Rule, clear, fired, unknown


def _renewal(g, ctx):
    if ctx.get("renewed") is None:
        return unknown("The set of grants a live grant renews was not read for this request.")
    today = _dt.date.fromisoformat(ctx["today"][:10])
    if grant_renewals.needs_renewal(g, ctx["renewed"], today, ctx.get("funnel")):
        return fired("Renewal not started",
                     f"Ends {str(g.get('end_date'))[:10]} and no renewal is linked to it. Start the "
                     "renewal on the grant page, link the renewal you already made, or mark it "
                     "Not renewing.")
    return clear()


def _concern(g, ctx):
    if ctx.get("concern") is None:
        return unknown("The account summaries' concerns were not read for this request.")
    aid = (ctx.get("acct_id") or {}).get(g.get("account") or "", "")
    c = ctx["concern"].get(aid)
    if c and (c.get("about") or "") in ("", "gifts", g.get("grant_id")):
        return fired(c.get("headline") or "Needs attention",
                     (c.get("why") or "") + (f" (as of {c['as_of']})" if c.get("as_of") else "")
                     + " — an AI read of the donor's channel and email (the account's AI summary), "
                     "not a CRM field. Once it is handled, mark it done on Tasks (Concern tab) or "
                     "resolve it on the account page, and it stops showing.",
                     item=aid, severity=c["level"])
    return clear()


RULES = [
    Rule("CONCERN", "concern", "ai_read", COMMITTED, "amber", True, _concern, 30,
         "The AI read of the donor's channel and email raises a red or amber concern."),
    Rule("REN-NOTSTARTED", "renewal", "renewal", COMMITTED, "amber", True, _renewal, 50,
         "The grant ends within six months (or has ended) and no renewal is started or ruled out."),
]
