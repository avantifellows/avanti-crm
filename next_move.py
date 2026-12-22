"""Each account's next move: the most urgent step, its colour, and a line saying it (Dec 2026).

Akshay, 21 Dec 2026: the summaries should read the tasks, the flags and everything else, and
surface the most urgent immediate step in one or two lines, with a red mark when it is urgent.
Prospecting: no reply to the last email, follow up. Cultivation: red when there has been no
contact in a long while. Renewals: contact them before the year ends (March for AF India,
December for AF USA). Committed: reporting.

CODE decides which move it is and how urgent (this module). The AI only rewords the line, in the
account summary (summaries.py feeds it `line` and stores `next_move` with the `line` it worded);
the Giving sheet shows the AI's wording only while that line is still today's, else the line
itself. So the colour and the facts can never drift from the data. Lines name dates, not day
counts, so a line stays the same until the facts change.

The rules, by stage. Every rule that fires gives a candidate; the reddest wins, ties going to
the first in RULES order:

  committed    report_overdue   red     an open report past its deadline (the grant's or the
                                        account's own)
               report_due       amber   one due within REPORT_SOON_DAYS
               on_track         green   nothing else: the next report, if any
  renewals     renew_now        red     a won grant ends inside RENEW_RED_DAYS, or its year (31 Mar
                                        AF India, 31 Dec AF USA) does, with no renewal started
               renew_soon       amber   a won grant ends inside RENEW_WINDOW_DAYS, no renewal
                                        started
               renewal_started  green   its renewal is under way: keep it moving
               renewed          green   its renewal is already won
  pipeline     decision_passed  red     an open ask's decision date has passed
               decision_soon    amber   one inside DECISION_SOON_DAYS
               pipeline_quiet   amber   an open ask and nothing from them in QUIET_AMBER days
  cultivation  quiet_long       red     a conversation started, then nothing from them in
                                        QUIET_RED days (or never)
               quiet            amber   nothing in QUIET_AMBER days
  prospecting  no_reply         red     we wrote NO_REPLY_DAYS or more ago and have heard nothing
                                        since
               stage_behind     amber   still a Qualified lead, but we have heard from them
               reach_out        amber   a qualified lead untouched for LEAD_AMBER_DAYS
               new_lead         green   a newer qualified lead: make the first contact
  lapsed       lapsed           amber   nothing live, and a won grant ended in the last three years

  A donor who gives without a grant (donor_renewal.covers, .moves) raises one of these instead:
  renewals     donor_renew_now  red     gave last year, nothing yet this year, and the year ends inside
                                        RENEW_RED_DAYS (gifts of donor_renewal.MIN_ASK and up)
               donor_renew_due  amber   the same, and a year since the gift is up, or is within
                                        donor_renewal.ASK_LEAD_DAYS
               donor_renew_later green  the same, with the anniversary further off
  committed    donor_gave       green   gave this year: when to ask next
               donor_recurring  green   gives regularly: no renewal to chase
  lapsed       donor_lapsed     amber   last gave two or three years ago (MIN_ASK and up)

A person asked with no grant (person_stage.py) raises the pipeline, cultivation and prospecting moves
like a grant at the same stage, beside their renewal move if one is due.

"Last heard" is last_heard.latest (email or WhatsApp from them, a note, a meeting held); "we
wrote" is last_heard.latest_sent. A grant marked Not renewing raises no renewal move, and nor does an AF USA mirror grant
(grant_renewals.is_mirror): its donors renew on the AF USA side. A corpus's yearly interest
(corpus.py) raises only the reporting moves, and a corpus donor never lapses. The task
that covers the move is the account's soonest open task (giving_history `next_step`); with
none, the sheet offers to make one from `line`.
"""
from __future__ import annotations

import datetime as _dt

import corpus
import donor_renewal
import grant_funnel
import grant_renewals
import person_stage
import task_states
import webdb
from donor_renewal import RENEW_RED_DAYS, year_end

REPORT_SOON_DAYS = 30
DECISION_SOON_DAYS = 14
QUIET_AMBER = 30
QUIET_RED = 60
NO_REPLY_DAYS = 10
LEAD_AMBER_DAYS = 30      # a qualified lead untouched this long turns amber
LAPSE_YEARS = 3

LEVEL = {"red": 3, "amber": 2, "green": 1}
RULES = ("report_overdue", "renew_now", "donor_renew_now", "decision_passed", "no_reply", "quiet_long",
         "report_due", "renew_soon", "donor_renew_due", "decision_soon", "pipeline_quiet", "quiet", "stage_behind",
         "reach_out", "lapsed", "donor_lapsed", "renewal_started", "renewed", "new_lead", "donor_renew_later",
         "donor_gave", "donor_recurring", "on_track")


def _date(s):
    try:
        return _dt.date.fromisoformat(str(s or "")[:10])
    except ValueError:
        return None


def _fmt(d: _dt.date) -> str:
    return f"{d.day} {d.strftime('%b')} {d.year}"


def _name(g: dict) -> str:
    return (g.get("grant_name") or g.get("grant_code") or "the grant").strip()


def account_moves(grants: list, reports: list, heard: str, sent: str, today: _dt.date,
                  f: dict | None = None, donor: list | None = None) -> list[dict]:
    """Every move that fires for one account, most urgent first. donor: its donor_renewal.moves,
    when its gifts rather than a grant say when it renews; they stand in for the grant `lapsed` move.

    grants: the account's grants (archived ones are skipped here); reports: its open reporting
    rows (the grants' and its own); heard / sent: yyyy-mm-dd or ''."""
    f = f or grant_funnel.funnel()
    live = [g for g in grants if not (g.get("archived") or "").strip()]
    renewals = grant_renewals.renewals_by_id(live)
    bucket = {g.get("grant_id"): grant_funnel.bucket(g.get("status"), f) for g in live}
    hd = _date(heard)
    quiet = (today - hd).days if hd else None
    out = []

    def add(code, level, stage, line, **facts):
        out.append({"code": code, "level": level, "stage": stage, "line": line, **facts})

    # Committed: reporting, on the won grants still running (a Signed grant past its end date has
    # ended, whatever its status says).
    def running(g):
        end = _date(g.get("end_date"))
        return corpus.is_interest(g) or not end or end >= today      # interest comes in every year
    committed = [g for g in live if bucket[g.get("grant_id")] == "committed" and running(g)]
    if committed:
        # sort on the date alone: two reports due the same day must not compare their rows
        dated = sorted(((d, r) for r in reports if (d := _date(r.get("deadline")))), key=lambda x: x[0])
        late = [(d, r) for d, r in dated if d < today]
        soon = [(d, r) for d, r in dated if today <= d <= today + _dt.timedelta(days=REPORT_SOON_DAYS)]
        if late:
            d, r = late[0]
            more = f" (+{len(late) - 1} more)" if len(late) > 1 else ""
            add("report_overdue", "red", "committed",
                f"{r.get('report_type') or 'Report'} overdue since {_fmt(d)}{more}: send it, or agree a new date.",
                due=d.isoformat())
        elif soon:
            d, r = soon[0]
            add("report_due", "amber", "committed",
                f"{r.get('report_type') or 'Report'} due {_fmt(d)}: get the inputs in now.", due=d.isoformat())
        else:
            nxt = next((f" Next report: {r.get('report_type') or 'Report'}, {_fmt(d)}." for d, r in dated if d >= today), "")
            add("on_track", "green", "committed", "On track." + nxt)

    # Renewals: won grants inside the renewal window.
    for g in live:
        if (not grant_renewals.won(g.get("status"), f) or (g.get("no_renewal") or "") == "1"
                or corpus.is_interest(g) or g.get("_mirror")):     # the AF USA mirror renews on the AF USA side
            continue
        end = _date(g.get("end_date"))
        if not end or end < today:
            continue
        ye = year_end(g.get("entity") or "AF India", today)
        left = (end - today).days
        if not grant_renewals.in_window(end, today):
            continue
        ren = renewals.get(g.get("grant_id"))
        if ren and grant_renewals.won(ren.get("status"), f):
            add("renewed", "green", "renewals",
                f"Renewed: {_name(ren)} is {ren.get('status')}.",
                grant_id=g.get("grant_id"), renewal_id=ren.get("grant_id"))
        elif ren:
            add("renewal_started", "green", "renewals",
                f"Renewal of {_name(g)} is at {ren.get('status') or 'an early stage'}: keep it moving.",
                grant_id=g.get("grant_id"), renewal_id=ren.get("grant_id"))
        elif left <= RENEW_RED_DAYS or (ye - today).days <= RENEW_RED_DAYS:
            add("renew_now", "red", "renewals",
                f"{_name(g)} ends {_fmt(end)} and no renewal has started: ask for it now.",
                grant_id=g.get("grant_id"), due=end.isoformat())
        else:
            add("renew_soon", "amber", "renewals",
                f"{_name(g)} ends {_fmt(end)}: open the renewal conversation.",
                grant_id=g.get("grant_id"), due=end.isoformat())

    # Pipeline: open asks waiting on a decision.
    asks = [g for g in live if bucket[g.get("grant_id")] == "pipeline"]
    if asks:
        dates = sorted(d for g in asks if (d := _date(g.get("decision_date"))))
        passed = [d for d in dates if d < today]
        if passed:
            add("decision_passed", "red", "pipeline",
                f"The decision was due {_fmt(passed[-1])}: ask where it stands.", due=passed[-1].isoformat())
        elif dates and dates[0] <= today + _dt.timedelta(days=DECISION_SOON_DAYS):
            add("decision_soon", "amber", "pipeline",
                f"Decision due {_fmt(dates[0])}: check in before then.", due=dates[0].isoformat())
        what = "ask" if all(g.get("_person") for g in asks) else "proposal"
        if quiet is None or quiet > QUIET_AMBER:
            add("pipeline_quiet", "amber", "pipeline",
                f"Nothing from them on record: follow up on the {what}." if quiet is None
                else f"Nothing from them since {_fmt(hd)}: follow up on the {what}.")

    # Cultivation (a conversation started) and Prospecting (before one).
    early = [g for g in live if bucket[g.get("grant_id")] == "cultivation"]
    prospect = [g for g in early if str(g.get("status") or "").strip().lower() in grant_funnel.PROSPECTING]
    talking = [g for g in early if g not in prospect]
    if talking:
        if quiet is None or quiet > QUIET_RED:
            add("quiet_long", "red", "cultivation",
                "No contact on record: get back in touch." if quiet is None
                else f"No contact since {_fmt(hd)}: get back in touch.")
        elif quiet > QUIET_AMBER:
            add("quiet", "amber", "cultivation", f"No contact since {_fmt(hd)}: plan the next conversation.")
    if prospect and not talking:
        sd = _date(sent)
        if sd and (not hd or hd < sd) and (today - sd).days >= NO_REPLY_DAYS:
            add("no_reply", "red", "prospecting",
                f"No reply to our email of {_fmt(sd)}: follow up.", sent=sd.isoformat())
        elif all(str(g.get("status") or "").strip().lower() == "qualified lead" for g in prospect) and not sd:
            if hd:      # they wrote, we met, or a call was written up: the stage is behind
                add("stage_behind", "amber", "prospecting",
                    f"In touch since {_fmt(hd)} but still a Qualified lead: move the stage on.")
            else:
                since = min((d for g in prospect if (d := _date(g.get("created_at")))), default=None)
                if since and (today - since).days > LEAD_AMBER_DAYS:
                    add("reach_out", "amber", "prospecting",
                        f"A qualified lead since {_fmt(since)}, not approached yet: make the first contact.")
                else:
                    add("new_lead", "green", "prospecting", "New lead: make the first contact.")

    # Lapsed: nothing live, a won grant that ended in the last three years.
    out += donor or []
    if not donor and not committed and not any(bucket[g.get("grant_id")] in ("pipeline", "cultivation") for g in live):
        cut = _dt.date(today.year - LAPSE_YEARS, today.month, min(today.day, 28))
        ended = sorted(((e, g) for g in live if grant_renewals.won(g.get("status"), f) and not g.get("_mirror") and not corpus.is_interest(g)
                        and (g.get("no_renewal") or "") != "1" and (e := _date(g.get("end_date"))) and cut <= e < today),
                       key=lambda x: x[0])
        if ended:
            e, g = ended[-1]
            add("lapsed", "amber", "lapsed",
                f"{_name(g)} ended {_fmt(e)} with no renewal: reconnect, or mark it No renewal needed.")

    return sorted(out, key=lambda m: (-LEVEL[m["level"]], RULES.index(m["code"])))


def for_accounts(aids, heard: dict, today: _dt.date | None = None) -> dict:
    """{account_id: the most urgent move} for the accounts in `aids`, reading grants and reporting
    rows once. heard = last_heard.latest's {aid: (date, source)}."""
    import last_heard
    today = today or _dt.date.today()
    aids = set(aids or ())
    if not aids:
        return {}
    accts = webdb.rows("accounts")
    ids = {a.get("account_id") for a in accts}
    name2id = {a.get("account_name"): a.get("account_id") for a in accts}
    grants: dict = {}
    gid2aid: dict = {}
    for g in webdb.rows("grants"):
        ref = g.get("account") or ""
        aid = ref if ref in ids else name2id.get(ref)       # grants name their account, by id or name
        if aid in aids:
            # grant_renewals.is_mirror: AF USA's mirror grants raise no renewal or lapsed move
            grants.setdefault(aid, []).append({**g, "_mirror": True} if grant_renewals.is_mirror(g, aid) else g)
            gid2aid[g.get("grant_id")] = aid
    reports: dict = {}
    for r in webdb.rows("reporting_timelines"):
        if task_states.is_closed(r.get("status")):
            continue
        aid = (r.get("account_id") or "").strip() or gid2aid.get((r.get("grant_id") or "").strip())
        if aid in aids:
            reports.setdefault(aid, []).append(r)
    sent = last_heard.latest_sent(aids)
    f = grant_funnel.funnel()
    gave = donor_renewal.index(webdb.rows("donations"), aids)
    by_id = {a.get("account_id"): a for a in accts}
    out = {}
    for aid in aids:
        h, gs, a = heard.get(aid), grants.get(aid, []), by_id.get(aid) or {}
        donor = donor_renewal.moves(a, gave[aid], today) if aid in gave and donor_renewal.covers(a, gs, f, today) else []
        ask = person_stage.open_ask(a, gave.get(aid), gs, f)
        if ask:                                # a person asked with no grant: the same rules, and not lapsed
            gs, donor = gs + [person_stage.as_grant(a, ask)], [m for m in donor if m["stage"] != "lapsed"]
        moves = account_moves(gs, reports.get(aid, []), h[0] if h else "",
                              sent.get(aid, ""), today, f, donor)
        if corpus.is_donor(aid):
            moves = [m for m in moves if m["code"] != "lapsed"]
        if moves:
            out[aid] = moves[0]
    return out
