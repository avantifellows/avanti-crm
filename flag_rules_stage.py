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

PROPOSED (PR 7, Dec 2026), switched off until Akshay decides (flag_decisions.SWITCHED_ON):
  CONTACT-30        Committed. The account's last interaction (last_heard.latest, the rule Giving's
                    Days since reads) is more than CONTACT_DAYS ago, or none is on record. Item: the
                    account id. Unknown without `last_heard`.
  FIELDS-STAGE      Cultivation, Pipeline, Committed. The core fields for the stage (field_stages.CORE)
                    that are blank, as ONE result listing them. A field marked Not needed (item =
                    its key) is left out; when nothing is left it is clear. Unknown without the
                    accounts' FR POCs (`acct_fr_poc`), since FR POC is the account's.
  DECISION-PASSED   Pipeline. decision_date is set and in the past.
  RENEWAL-ASK-LATE  Cultivation: a renewal ask whose proposal is not out. The grant it renews has renewal_state STARTED
                    (grant_renewals) and ends within RENEWAL_ASK_LATE_DAYS (red), or within
                    RENEWAL_ASK_AMBER_DAYS when that is set (amber). Unknown without `renewals`.
"""
from __future__ import annotations

import datetime as _dt

import field_stages
import flag_decisions as D
import grant_renewals
from flag_engine import COMMITTED, Rule, clear, fired, unknown

OPEN_STAGES = frozenset({"cultivation", "pipeline", "committed"})
PIPELINE = frozenset({"pipeline"})
CULTIVATION = frozenset({"cultivation"})


def _today(ctx) -> _dt.date:
    return _dt.date.fromisoformat(str(ctx.get("today") or _dt.date.today().isoformat())[:10])


def _days_to(d: str, today: _dt.date) -> int | None:
    try:
        return (_dt.date.fromisoformat(str(d)[:10]) - today).days
    except ValueError:
        return None


def _renewal(g, ctx):
    if ctx.get("renewed") is None:
        return unknown("The set of grants a live grant renews was not read for this request.")
    today = _dt.date.fromisoformat(ctx["today"][:10])
    if grant_renewals.needs_renewal(g, ctx["renewed"], today, ctx.get("funnel")):
        return fired("Renewal not started",
                     f"Ends {str(g.get('end_date'))[:10]} and no renewal is linked to it. Create the "
                     "renewal grant on the grant page, link one you already made, or mark it "
                     "No renewal needed.")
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


def _contact(g, ctx):
    heard = ctx.get("last_heard")
    if heard is None:
        return unknown("The accounts' last interactions were not read for this request.")
    aid = (ctx.get("acct_id") or {}).get(g.get("account") or "", "")
    last = (heard.get(aid) or ("", ""))[0]
    ago = _days_to(last, _today(ctx)) if last else None
    if ago is not None and -ago <= D.CONTACT_DAYS:
        return clear(aid)
    if ago is None:
        return fired("No contact on record",
                     "No email or WhatsApp from them, note or meeting is on record for this account. "
                     "Log the last meeting or note, or get in touch.", item=aid)
    return fired(f"No contact for {-ago} days",
                 f"Last heard from on {last}. Get in touch, or log the meeting or note that is missing.",
                 item=aid)


def _fields(g, ctx):
    fr = ctx.get("acct_fr_poc")
    if fr is None:
        return unknown("The accounts' FR POCs were not read for this request.")
    import flag_suppressions
    st = field_stages.stage_of(g.get("status"), ctx.get("funnel"))
    snap = ctx.get("suppress")
    miss = [k for k in field_stages.missing(g, st, fr.get(g.get("account") or "", ""))
            if not flag_suppressions.covering(snap, g, "FIELDS-STAGE", k)]
    if not miss:
        return clear()
    names = [field_stages.label(k) for k in miss]
    n = len(names)
    return fired(f"{n} field{'s' if n > 1 else ''} to fill for this stage",
                 f"{field_stages.STAGE_LABEL.get(st, st)} grants need: {', '.join(names)}. Fill them in "
                 "Details, or mark one Not needed with a note.", item="")


def _decision(g, ctx):
    d = str(g.get("decision_date") or "").strip()[:10]
    left = _days_to(d, _today(ctx)) if d else None
    if left is None or left >= 0:
        return clear()
    return fired(f"Decision was due {d}; still {g.get('status') or 'open'}",
                 "The funder's decision date has passed. Move the status on, or set the new date.")


def _ask_late(g, ctx):
    """Fires on the ask, about the grant it renews. Whether that grant's renewal is under way is
    grant_renewals.renewal_state (the one definition, shared with the Committed sheet and
    REN-NOTSTARTED): only STARTED counts, so a grant marked Not renewing, or no longer committed,
    never fires."""
    if not str(g.get("renews_grant_id") or "").strip():
        return clear()
    src = ctx.get("renewals")
    if src is None:
        return unknown("The renewed grants were not read for this request.")
    old = src["grants"].get(str(g.get("renews_grant_id") or "").strip())
    if not old or grant_renewals.renewal_state(old, src["renewed"], ctx.get("funnel")) != grant_renewals.STARTED:
        return clear()
    end = str(old.get("end_date") or "")[:10]
    left = _days_to(end, _today(ctx))
    if left is None:
        return clear()
    sev = ("red" if left <= D.RENEWAL_ASK_LATE_DAYS else
           "amber" if D.RENEWAL_ASK_AMBER_DAYS and left <= D.RENEWAL_ASK_AMBER_DAYS else None)
    if not sev:
        return clear()
    when = f"ends in {left} days" if left >= 0 else f"ended {-left} days ago"
    return fired(f"Current grant ends {end}; ask still at {g.get('status')}",
                 f"The grant this renews {when}, and the renewal proposal has not gone out. "
                 "Send it, or move the status on.", severity=sev)


RULES = [
    Rule("CONCERN", "concern", "ai_read", COMMITTED, "amber", True, _concern, 30,
         "The AI read of the donor's channel and email raises a red or amber concern."),
    Rule("REN-NOTSTARTED", "renewal", "renewal", COMMITTED, "amber", True, _renewal, 50,
         "The grant ends within 180 days (or has ended) and no renewal is started or ruled out."),
    Rule("CONTACT-30", D.FAMILY["CONTACT-30"], "meetings", COMMITTED, D.SEVERITY["CONTACT-30"], True,
         _contact, 83, "No email, WhatsApp, note or meeting with the donor for over a month."),
    Rule("FIELDS-STAGE", D.FAMILY["FIELDS-STAGE"], "details", OPEN_STAGES, D.SEVERITY["FIELDS-STAGE"], True,
         _fields, 84, "Fields the grant's stage needs are blank."),
    Rule("DECISION-PASSED", D.FAMILY["DECISION-PASSED"], "details", PIPELINE, D.SEVERITY["DECISION-PASSED"], True,
         _decision, 85, "The funder's decision date has passed and the ask is still open."),
    Rule("RENEWAL-ASK-LATE", D.FAMILY["RENEWAL-ASK-LATE"], "renewal", CULTIVATION, D.SEVERITY["RENEWAL-ASK-LATE"],
         True, _ask_late, 86, "The grant a renewal ask renews ends soon and the ask has not gone out."),
]
