"""Compliance → Agreements: one row per live grant, with the paperwork the CFO needs.

The documents already exist — MoU, proposal, budget, reports — but they are spread
across each grant's own detail page, so answering "which committed grants have no
signed MoU?" or "what am I due to report on this quarter?" meant opening 55 pages.
This flattens all of it into one table: every link, an explicit flag for each missing
document, and the reporting schedule pulled from the grant's own timeline rows.

Read-only itself: the page's four document links and its FR POC edit through `setInlineField`
(the shared, allow-listed, change-logged inline write), not through anything defined here.
Bulk-fixing an old backlog is `mou_link_backfill.py`.

Reporting comes from `reporting_timelines`, which hangs off either a grant or just an
account. Account-level rows are shown against every live grant of that account and
marked `account_level`, because that is what they are — a commitment the CFO still owes
even though nobody tied it to a specific grant.
"""
from __future__ import annotations

import datetime as _dt
import re as _re

import concern_tasks
import grant_funnel
import task_states
import webdb
from apierrors import UserError

# Statuses that mean the money is committed — the same pair the Giving page counts.
COMMITTED = ("Approved", "Signed")

# label -> grant column, in the order the CFO reads them.
DOC_FIELDS = [
    ("MoU / agreement", "mou_link"),
    ("Proposal", "proposal_link"),
    ("Budget", "budget_link"),
    ("Reports", "reports_link"),
]
# Surfaced but never counted as missing: KPI links are captured on ~4 of 172 grants,
# and the KPIs live inside the reports anyway (same call as _grant_completeness).
OPTIONAL_FIELDS = [("KPIs", "kpi_link"), ("Drive folder", "folder_link")]


def _today() -> str:
    return _dt.date.today().isoformat()


def _fy_amount(g: dict) -> tuple[str, str]:
    """(amount, label) for the grant's current year. AF USA books on the calendar
    year (fy26_amount = CY2026); AF India on the fiscal year (fy27 = FY26-27)."""
    y = _dt.date.today().year
    if (g.get("entity") or "") == "AF USA":
        col, label = f"fy{y % 100}_amount", f"CY{y}"
    else:
        # Indian FY starts in April: before April we are still in the previous FY.
        fy_end = y + 1 if _dt.date.today().month >= 4 else y
        col, label = f"fy{fy_end % 100}_amount", f"FY{(fy_end - 1) % 100}-{fy_end % 100}"
    return str(g.get(col) or "").strip(), label


def _reporting_index() -> tuple[dict, dict]:
    """(by_grant_id, by_account_id) -> list of open/overdue timeline rows."""
    by_grant: dict[str, list] = {}
    by_acct: dict[str, list] = {}
    for r in webdb.rows("reporting_timelines"):
        if task_states.is_closed(r.get("status")):   # done or cancelled: nothing owed
            continue
        gid = (r.get("grant_id") or "").strip()
        aid = (r.get("account_id") or "").strip()
        (by_grant.setdefault(gid, []) if gid else by_acct.setdefault(aid, [])).append(r)
    return by_grant, by_acct


def _cadence(g: dict) -> str:
    """What the grant says it owes — the explicit frequency, else whichever
    per-cadence report dates are filled in."""
    freq = (g.get("reporting_frequency") or "").strip()
    if freq:
        return freq
    named = [label for label, col in (("Monthly", "monthly_report_date"),
                                      ("Quarterly", "quarterly_report_date"),
                                      ("Half-yearly", "half_yearly_report_date"),
                                      ("Annual", "annual_report_date"))
             if (g.get(col) or "").strip()]
    return " + ".join(named)


def getAgreements(user, include_pipeline: bool = False):
    """One row per committed grant: every document link, what's missing, what's due.

    include_pipeline=True also returns grants still being raised (any pipeline-bucket status:
    Sent / Renewal due / Final stages),
    which have no paperwork yet by definition — off by default so the table is the
    CFO's live book, not the pipeline.
    """
    from server import _grant_completeness   # late import: server imports this module

    _f = grant_funnel.funnel()
    _want = {"committed"} | ({"pipeline"} if include_pipeline else set())
    by_grant, by_acct = _reporting_index()
    accounts = {(a.get("account_name") or ""): a for a in webdb.rows("accounts")}
    today = _today()
    rows = []
    for g in webdb.rows("grants"):
        if str(g.get("archived") or "").strip() or grant_funnel.bucket(g.get("status"), _f) not in _want:
            continue
        gid = (g.get("grant_id") or "").strip()
        acct = accounts.get(g.get("account") or "", {})
        amount, amount_label = _fy_amount(g)

        missing = [label for label, col in DOC_FIELDS if not (g.get(col) or "").strip()]
        links = {col: (g.get(col) or "").strip() for _, col in DOC_FIELDS + OPTIONAL_FIELDS}

        # Reporting: the grant's own timeline rows, plus its account's untied ones.
        own = by_grant.get(gid, [])
        shared = by_acct.get((acct.get("account_id") or ""), [])
        due = sorted([(r.get("deadline") or "", r, bool(gid and r in own)) for r in own + shared],
                     key=lambda t: (t[0] == "", t[0]))
        overdue = [d for d, r, _ in due if d and d < today]
        nxt = next(((d, r, tied) for d, r, tied in due if d and d >= today), None)

        rows.append({
            "grant_id": gid,
            "account": g.get("account") or "",
            "account_id": acct.get("account_id") or "",
            "grant_name": g.get("grant_name") or "",
            "entity": g.get("entity") or "",
            "status": g.get("status") or "",
            "period": g.get("period") or "",
            "start_date": g.get("start_date") or "",
            "end_date": g.get("end_date") or "",
            "currency": g.get("currency") or "",
            "amount": amount,
            "amount_label": amount_label,
            "cost_centre": g.get("cost_centre") or "",
            "fr_poc": g.get("fr_poc") or "",
            "ops_poc": g.get("ops_poc") or "",
            "mou_summary": (g.get("mou_summary") or "").strip(),
            "missing": missing,
            "n_missing": len(missing),
            "complete": not missing,
            # The KB gate's own verdict, so this page and the grant page never disagree.
            "review_status": g.get("review_status") or "",
            "kb_ok": _grant_completeness(g)["ok"],
            "cadence": _cadence(g),
            "next_due": (nxt or ("", {}, False))[0],
            "next_type": ((nxt or ("", {}, False))[1] or {}).get("report_type", ""),
            "next_account_level": not (nxt[2] if nxt else True),
            "n_open": len(due),
            "n_overdue": len(overdue),
            "no_schedule": not due,
            **links,
        })
    rows.sort(key=lambda r: (r["entity"], r["account"].lower(), r["grant_name"].lower()))
    return {"rows": rows, "as_of": today,
            "totals": {"grants": len(rows),
                       "complete": sum(1 for r in rows if r["complete"]),
                       "no_mou": sum(1 for r in rows if not r["mou_link"]),
                       "overdue": sum(1 for r in rows if r["n_overdue"]),
                       "no_schedule": sum(1 for r in rows if r["no_schedule"])}}


# ===================== Grant health: one consolidated Flags list per grant =====================
#
# The Giving page used to show three adjacent flag cells — Docs, Budget, and an open-needs
# count — plus nothing about reporting. This folds them into one list per grant and rates it.
#
# What a flag MEANS, stated so nobody over-reads it: a document or a number is missing or late.
# It is paperwork and budget hygiene, not "the donor is unhappy". The escalations that started
# this work (a funder forcing an audit, a tranche being held) are not CRM fields at all.
#
# Owners reused, never re-derived:
#   reporting  → _reporting_index (this module; the only indexer of reporting_timelines)
#   budget     → grant_budget_flags.flags(), passed in verbatim (detail strings unchanged)
#   docs       → DOC_FIELDS, narrowed to the two the Giving cell has always used
#   cadence    → _cadence (this module)

# Severity order shared by health() and the UI, so there is one ordering, not two.
SEV_RANK = {"red": 3, "amber": 2, "info": 1}
REPORT_SOON_DAYS = 14        # the same lead time the Tasks page uses (server.REPORTING_LEAD_DAYS)
# The Giving cell has always flagged just these two; the Agreements page owns the full four.
GIVING_DOCS = [("No MoU", "mou_link"), ("No budget doc", "budget_link")]


def health_context() -> dict:
    """Everything flags() needs, built ONCE per request — the same shape as
    grant_budget_flags.context(). Reporting rows are read a single time."""
    by_grant, by_acct = _reporting_index()
    return {"by_grant": by_grant, "by_acct": by_acct, "today": _today(),
            "acct_id": {(a.get("account_name") or ""): (a.get("account_id") or "")
                        for a in webdb.rows("accounts")},
            # each account's summary concern, less any the team closed or dismissed
            # (concern_tasks owns that rule).
            "concern": concern_tasks.live(),
            # grants a live grant renews (grant_renewals.py), for the Renewal not started flag
            "renewed": __import__("grant_renewals").renewed_ids(webdb.rows("grants")),
            # FR's check of the Committed line budgets against the MoU (budget_utilisation)
            "line_checks": __import__("budget_utilisation").check_context()}


def _flag(family: str, severity: str, label: str, detail: str) -> dict:
    return {"family": family, "severity": severity, "rank": SEV_RANK[severity],
            "label": label, "detail": detail}


def _days_between(a: str, b: str) -> int | None:
    try:
        return (_dt.date.fromisoformat(b[:10]) - _dt.date.fromisoformat(a[:10])).days
    except ValueError:
        return None


def flags(g: dict, budget_flags: list, ctx: dict) -> list[dict]:
    """Consolidated flags for one grant, most severe first.

    Only a COMMITTED grant owes paperwork, so a pipeline or cultivation grant gets none of the
    reporting/docs flags — flagging a Qualified lead for a missing MoU that cannot exist yet is
    how an ungated version of this lit up 229 of 272 live grants.
    """
    if (g.get("status") or "") not in COMMITTED:
        return []
    out: list[dict] = []
    today = ctx["today"]
    gid = (g.get("grant_id") or "").strip()
    aid = ctx["acct_id"].get(g.get("account") or "", "")
    own = ctx["by_grant"].get(gid, [])
    shared = ctx["by_acct"].get(aid, [])

    # --- reporting ---
    for r, tied in [(r, True) for r in own] + [(r, False) for r in shared]:
        d = (r.get("deadline") or "")[:10]
        if not d:
            continue
        what = r.get("report_type") or "Report"
        where = "" if tied else " (account-level — not tied to a grant)"
        gap = _days_between(today, d)
        if d < today:
            # A report tied to THIS grant and past due is the one thing that is red on its own.
            # An account-level row is fanned onto every grant of the account, so scoring it red
            # would let one untied row redden a whole donor — it is amber instead.
            out.append(_flag("reporting", "red" if tied else "amber",
                             f"{what} overdue",
                             f"Due {d}, still open{where}."))
        elif gap is not None and gap <= REPORT_SOON_DAYS:
            out.append(_flag("reporting", "amber", f"{what} due in {gap}d",
                             f"Due {d}{where}."))
    if not own and not shared and _cadence(g):
        out.append(_flag("reporting", "info", "No reporting dates",
                         f"Grant says it reports {_cadence(g)}, but nothing is scheduled."))

    # --- concern: the account's AI summary concern (summaries.py, via concern_tasks.live) ---
    # About one grant, it rides on that grant; about giving in general, on every committed grant.
    c = ctx.get("concern", {}).get(aid)
    if c and (c.get("about") or "") in ("", "gifts", g.get("grant_id")):
        out.append(_flag("concern", c["level"], c.get("headline") or "Needs attention",
                         (c.get("why") or "") + (f" (as of {c['as_of']})" if c.get("as_of") else "")
                         + " — an AI read of the donor's channel and email (the account's AI summary), "
                         "not a CRM field. Once it is handled, mark it done on Tasks (Concern tab) or "
                         "resolve it on the account page, and it stops showing."))

    # --- documents ---
    for label, col in GIVING_DOCS:
        if not (g.get(col) or "").strip():
            out.append(_flag("docs", "amber", label,
                             "Committed grant with no signed agreement on file."
                             if col == "mou_link" else
                             "Committed grant with no budget DOCUMENT linked. (Different from "
                             "'No budget', which means the Budget app has no line items.)"))

    # --- renewal: ends within six months and nobody has started (or ruled out) its renewal ---
    import grant_renewals
    if ctx.get("renewed") is not None and grant_renewals.needs_renewal(g, ctx["renewed"], _dt.date.fromisoformat(today[:10])):
        out.append(_flag("renewal", "amber", "Renewal not started",
                         f"Ends {str(g.get('end_date'))[:10]} and no renewal is linked to it. Start the "
                         "renewal on the grant page, link the renewal you already made, or mark it "
                         "Not renewing."))

    # --- budget: grant_budget_flags verbatim, severity by the rule the UI already uses ---
    for f in budget_flags or []:
        sev = "red" if (f.get("code") == "no_budget" or f.get("direction") == "over") else "amber"
        out.append(_flag("budget", sev, f.get("label") or "Budget", f.get("detail") or ""))

    # --- FR's check of the Committed line budgets against the grant's own documents ---
    # Unchecked is info, not amber: on 18 Dec 2026 every grant started unchecked, and turning
    # ~50 rows amber overnight would bury the flags that mean something is wrong.
    import budget_utilisation
    lc = budget_utilisation.check_for(g, ctx.get("line_checks"))
    if lc:
        amt, st = _inr(lc["total"]), lc["state"]
        if st == "unchecked":
            out.append(_flag("budget", "info", "Line budget not checked",
                             f"FR: check the Budget app's line budgets ({amt}) against the MoU or grant "
                             "document, in the grant page's Budget section."))
        elif st == "changed":
            out.append(_flag("budget", "amber", "Line budget changed since FR check",
                             f"Checked by {lc['by']} on {lc['at'][:10]} at {_inr(lc['checked_total'])}; the "
                             f"Budget app now holds {amt}. Check it against the document again."))
        elif st == "differs":
            out.append(_flag("budget", "amber", "Line budget differs from MoU",
                             f"{lc['note']} (FR, {lc['by']}, {lc['at'][:10]})."))

    out.sort(key=lambda f: -f["rank"])
    return out


def health(g: dict, flags_: list[dict]) -> str:
    """'red' | 'amber' | 'ok', or '' when a rating does not apply (not committed).

    Red needs either a grant-tied overdue report, or problems in two separate families
    at once. 'Red if anything is red' turned 23-49 of 63 committed grants red on live
    data — a rating nobody can act on.
    """
    if (g.get("status") or "") not in COMMITTED:
        return ""
    serious = [f for f in flags_ if f["rank"] >= SEV_RANK["amber"]]
    if not serious:
        return "ok"
    tied_overdue = any(f["family"] == "reporting" and f["severity"] == "red" for f in serious)
    # An AI concern reddens a row only when it is itself red. An amber one makes the row at
    # least amber but does NOT count toward "two areas at once": half of committed donors
    # carry an amber concern on live data, and letting a judgment call plus one missing
    # document turn a row red would make red mean "an LLM noticed something".
    concern_red = any(f["family"] == "concern" and f["severity"] == "red" for f in serious)
    # A renewal to start is a nudge about next year, not a problem with this grant's paperwork:
    # it makes a row amber but never counts toward "two areas at once".
    paper = {f["family"] for f in serious if f["family"] not in ("concern", "renewal")}
    if tied_overdue or concern_red or len(paper) >= 2:
        return "red"
    return "amber"


def _inr(v: float) -> str:
    import grant_budget_flags               # one formatter for the chip and the Why sentence
    return grant_budget_flags.inr(v)


def _phrase(f: dict, budget: dict) -> str:
    """One flag as a clause of plain English, for why()."""
    fam, lab = f["family"], f["label"]
    if fam == "reporting":
        if "overdue" in lab:
            return f"{lab.replace(' overdue', '')} is overdue"
        m = _re.match(r"(.*) due in (\d+)d$", lab)
        return f"{m.group(1)} is due in {m.group(2)} days" if m else lab
    if fam == "docs":
        return "no signed MoU on file" if lab == "No MoU" else "no budget document linked"
    if fam == "budget":
        if lab == "No budget":
            return "the Budget app has no line items for this grant"
        if lab.startswith("Line budget"):              # FR's check against the MoU (budget_utilisation)
            return lab[0].lower() + lab[1:]
        d = budget.get("delta") or 0.0
        return (f"budget mismatch: the Budget app commits {_inr(d)} more than the grant holds"
                if d > 0 else f"under-allocated: {_inr(d)} of the grant is not yet allocated "
                              f"in the Budget app")
    return lab


def why(flags_: list[dict], health_: str, budget_flags: list | None = None) -> str:
    """The Why column: why this grant is red or amber, in words. '' when OK / not rated.

    Leads with whatever DROVE the colour, so the first words answer "why is it red?": an AI
    concern that is itself red leads; otherwise the paperwork leads and the concern follows,
    labelled "From the channel:" so nobody mistakes an AI read for a CRM fact. Built from the
    same flags health() rated, so the sentence and the colour cannot disagree."""
    if health_ not in ("red", "amber"):
        return ""
    serious = [f for f in flags_ if f["rank"] >= SEV_RANK["amber"]]
    mismatch = next((b for b in budget_flags or [] if b.get("code") == "mismatch"), {})
    concern = next((f for f in serious if f["family"] == "concern"), None)
    said = concern["detail"].split(" — an AI read")[0] if concern else ""
    paper = "; ".join(_phrase(f, mismatch) for f in serious if f["family"] != "concern")
    paper = (paper[0].upper() + paper[1:] + ".") if paper else ""
    if concern and (concern["severity"] == "red" or not paper):
        return " ".join(x for x in (said, ("Paperwork: " + paper) if paper else "") if x)
    return " ".join(x for x in (paper, ("From the channel: " + said) if said else "") if x)


def decorate(row: dict, g: dict, ctx: dict) -> None:
    """Attach `flags` + `health` to a Giving row that already carries `budget_flags`.
    Set explicitly on the row, never through GIVING_GRANT_FIELDS — that tuple is a raw
    grant-column passthrough and would write "" over these."""
    fl = flags(g, row.get("budget_flags") or [], ctx)
    row["flags"] = fl
    row["health"] = health(g, fl)
    row["why"] = why(fl, row["health"], row.get("budget_flags"))


# ===================== Compliance Tracker: one row per obligation =====================
#
# Agreements is one row per GRANT (paperwork). The tracker is one row per OBLIGATION —
# every reporting_timelines row: programme/finance reports, UCs, audits, MoU conditions —
# so Finance, Ops and Fundraising can see what is due in a month without opening grants.
# docs/compliance-tracker/ holds the requirements, architecture and decisions.
#
# Read-only. Writes reuse the existing validated, change-logged paths: setReportingStatus
# (mark done, with proof) and updateReporting (date).
#
# The Owner is the donor's FR owner (the account's FR POC), the one owner the CRM records and
# the one the Tasks page gives report tasks to. A per-item owner team/person guessed from the
# report type was tried and removed (2026-11-25): it disagreed with the team's own data (FR had
# ticked "needs Program input" on only 24 of 144 programme items it routed to Operations).
# Grants whose obligations are tracked. Grant Complete / Ended is included because a
# finished grant still owes its final UC and audit; Agreements does not need that, the
# tracker does. Its DONE rows are dropped (history of a closed grant is noise here).
# Compared lowercased and stripped. "closed" is the pre-rename spelling of Grant Complete / Ended
# (constants.DEAD_GRANT_STATUS); older rows may still carry it, and their final UC / audit is owed.
_ENDED = "Grant Complete / Ended"
_ENDED_KEYS = {"grant complete / ended", "closed"}
TRACKED_STATUSES = {s.lower() for s in COMMITTED} | _ENDED_KEYS

# Cadence words in a report type — the fallback for rows not created as a series.
_TYPE_CADENCE = (("Half-yearly", _re.compile(r"half[- ]?year|semi[- ]?annual", _re.I)),
                 ("Monthly", _re.compile(r"\bmonth", _re.I)),
                 ("Quarterly", _re.compile(r"quarter", _re.I)),
                 ("Annual", _re.compile(r"annual|yearly", _re.I)))
_GAP_CADENCE = {1: "Monthly", 3: "Quarterly", 6: "Half-yearly", 12: "Annual"}
DUE_SOON_DAYS = REPORT_SOON_DAYS     # same 14-day lead the Tasks page and Giving use


def _months_between(a: str, b: str) -> int | None:
    try:
        da, db = _dt.date.fromisoformat(a[:10]), _dt.date.fromisoformat(b[:10])
    except (TypeError, ValueError):
        return None
    return (db.year - da.year) * 12 + (db.month - da.month)


def _series_index(rows: list) -> dict:
    """series_id → (frequency, [reporting_id in deadline order]). The frequency is the
    month gap the series was generated with (addReportingSeries steps 1/3/6/12)."""
    by: dict[str, list] = {}
    for r in rows:
        sid = (r.get("series_id") or "").strip()
        if sid:
            by.setdefault(sid, []).append(r)
    out = {}
    for sid, rs in by.items():
        rs.sort(key=lambda r: (r.get("deadline") or "9999"))
        gaps = [_months_between(rs[i].get("deadline") or "", rs[i + 1].get("deadline") or "")
                for i in range(len(rs) - 1)]
        gaps = [g for g in gaps if g]
        freq = _GAP_CADENCE.get(min(gaps), "Recurring") if gaps else ""
        out[sid] = (freq, [r.get("reporting_id") for r in rs])
    return out


def frequency(r: dict, series: dict) -> tuple[str, str]:
    """(frequency, "n of N") for a row. A series says it outright; a lone row falls back to
    the cadence its type names ("Quarterly Report"), else One-off."""
    sid = (r.get("series_id") or "").strip()
    if sid in series:
        freq, ids = series[sid]
        n = ids.index(r.get("reporting_id")) + 1 if r.get("reporting_id") in ids else 0
        if freq:
            return freq, (f"{n} of {len(ids)}" if n else "")
    t = r.get("report_type") or ""
    for label, rx in _TYPE_CADENCE:
        if rx.search(t):
            return label, ""
    return "One-off", ""


def state(r: dict, today: str) -> str:
    """done · cancelled · dismissed · overdue · due_soon · open · no_date — derived, never stored."""
    st = (r.get("status") or "open").strip().lower()
    if task_states.is_closed(st):
        return st
    d = (r.get("deadline") or "")[:10]
    try:
        due = _dt.date.fromisoformat(d)
    except ValueError:
        return "no_date"
    if d < today:
        return "overdue"
    if due <= _dt.date.fromisoformat(today) + _dt.timedelta(days=DUE_SOON_DAYS):
        return "due_soon"
    return "open"


def getComplianceTracker(user):
    """Every compliance obligation of the tracked grants (+ account-level rows), one row
    each, with the donor's FR owner, frequency and state resolved."""
    from server import _acct_poc_map, _grant_fr_poc   # late import: server imports this module

    today = _today()
    all_rows = webdb.rows("reporting_timelines")
    series = _series_index(all_rows)
    grants = {(g.get("grant_id") or ""): g for g in webdb.rows("grants")}
    accts = {(a.get("account_id") or ""): a for a in webdb.rows("accounts")}
    acct_by_name = {(a.get("account_name") or ""): a for a in accts.values()}
    poc_map = _acct_poc_map()

    out = []
    for r in all_rows:
        gid = (r.get("grant_id") or "").strip()
        g = grants.get(gid) if gid else None
        st = state(r, today)
        if gid:
            if not g or str(g.get("archived") or "").strip():
                continue                                  # orphan / binned grant
            gstatus = str(g.get("status") or "").strip().lower()
            if gstatus not in TRACKED_STATUSES:
                continue                                  # pipeline / rejected: nothing owed yet
            if gstatus in _ENDED_KEYS and task_states.is_closed(st):
                continue                                  # closed grant, settled item
            acct = acct_by_name.get(g.get("account") or "") or accts.get(r.get("account_id") or "", {})
        else:
            acct = accts.get((r.get("account_id") or "").strip())
            if not acct or str(acct.get("archived") or "").strip():
                continue

        # The donor's FR owner: a grant's FR POC is its account's (_grant_fr_poc).
        owner = _grant_fr_poc(g, poc_map) if g else (acct.get("fr_poc") or "")
        freq, occ = frequency(r, series)
        out.append({
            "reporting_id": r.get("reporting_id") or "",
            "series_id": r.get("series_id") or "",
            "deadline": (r.get("deadline") or "")[:10],
            "report_type": r.get("report_type") or "",
            "report_format": r.get("report_format") or "",
            "frequency": freq,
            "occurrence": occ,
            "status": (r.get("status") or "open").strip().lower(),
            "state": st,
            "done_on": r.get("done_on") or "",
            "proof_link": r.get("proof_link") or "",
            "submitted_on": r.get("submitted_on") or "",
            "proof_note": r.get("proof_note") or "",
            "reports_folder": ((g or {}).get("reports_link") or "").strip(),
            "needs_program": (r.get("needs_program") or "") == "1",
            "needs_finance": (r.get("needs_finance") or "") == "1",
            "owner": owner,
            "account_level": not gid,
            "grant_id": gid,
            "grant_name": (g or {}).get("grant_name") or "",
            "grant_code": (g or {}).get("grant_code") or "",
            # one spelling for the page's "· ended" tag, whichever the grant carries
            "grant_status": _ENDED if str((g or {}).get("status") or "").strip().lower() in _ENDED_KEYS
                            else (g or {}).get("status") or "",
            "account": acct.get("account_name") or (g or {}).get("account") or "",
            "account_id": acct.get("account_id") or "",
            "entity": (g or {}).get("entity") or acct.get("entity") or "",
        })
    out.sort(key=lambda x: (x["deadline"] or "9999-12-31", x["account"].lower()))
    count = lambda s: sum(1 for x in out if x["state"] == s)   # noqa: E731
    return {"rows": out, "as_of": today,
            "totals": {"items": len(out), "overdue": count("overdue"),
                       "due_soon": count("due_soon"), "done": count("done"),
                       "cancelled": count("cancelled"),
                       "unassigned": sum(1 for x in out if not x["owner"]
                                         and task_states.is_open(x["state"]))}}


# ===================== Proof of submission (per compliance item) =====================
#
# Finance (2026-11-13): every "done" should carry proof, the document or a link to it.
# MANDATORY (PROOF_REQUIRED = True, 2026-11-27): a done without a link is refused. It is enforced
# in server.setReportingStatus, the one function every "mark done" path goes through; set it to
# False to make proof optional everywhere at once (the proof box label assumes it is required).
#
# A Drive FOLDER is always refused: the grant's reports folder is already in the CRM, so a
# folder link says nothing about which report was submitted.

PROOF_REQUIRED = True
PROOF_FIELDS = ("proof_link", "submitted_on", "proof_note")
STATUSES = ("open", "done", "cancelled")


def check_status(status: str) -> str:
    """The status setReportingStatus may store: open, done (with proof) or cancelled (with a
    reason). D8 refused a "Not applicable" that closed an item with no trace; cancelled is allowed
    since 5 Dec 2026 because a wrong write needs an undo that is not "done" (task_states.py), and
    it must say why. Any other word ("dismissed") is refused."""
    st = str(status or "").strip().lower()
    if st not in STATUSES:
        raise UserError("A report can be marked done (with proof), cancelled (with a reason) or "
                        "reopened.")
    return st
_URL_RX = _re.compile(r"^https?://\S+$", _re.I)
_DRIVE_FOLDER_RX = _re.compile(r"drive\.google\.com/(?:drive/(?:u/\d+/|mobile/)?folders/|folderview)", _re.I)


def status_fields(row: dict, status: str, link: str = "", submitted_on: str = "", note: str = ""):
    """The fields server.setReportingStatus writes for `row`, or None when there is nothing to
    write: a repeat "done" with no new link must not wipe the proof already there.
    Done → proof validated (proof_fields); open → proof cleared (decision D6). Adding proof to an
    item that is already done keeps the date it was first marked done."""
    st = check_status(status)
    was_done = str(row.get("status") or "").lower() == "done"
    if st == "done" and was_done and not str(link or "").strip():
        return None
    if st == "cancelled":   # the reason rides in proof_note; reopening clears it like any proof
        reason = str(note or "").strip()[:500]
        if not reason:
            raise UserError("Say why this report is cancelled (a one-line reason).")
        return {"status": st, "done_on": "", **dict.fromkeys(PROOF_FIELDS, ""), "proof_note": reason}
    if st != "done":
        return {"status": st, "done_on": "", **dict.fromkeys(PROOF_FIELDS, "")}
    return {"status": st, "done_on": (row.get("done_on") if was_done else "") or _today(),
            **proof_fields(link, submitted_on, note)}


def status_changes(row: dict, fields: dict) -> list:
    """Change-log entries for a status write: the status always, then each field that changed."""
    return [{"field": k, "old": row.get(k) or "", "new": v} for k, v in fields.items()
            if k == "status" or str(row.get(k) or "") != str(v)]


def proof_fields(link: str = "", submitted_on: str = "", note: str = "") -> dict:
    """Validated proof fields for an item being marked done. Raises ValueError with a message
    the person can act on. submitted_on defaults to today when a link is given."""
    link = str(link or "").strip()
    note = str(note or "").strip()[:500]
    submitted_on = str(submitted_on or "").strip()[:10]
    if link:
        if not _URL_RX.match(link):
            raise UserError("The proof must be a web link (starting with https://).")
        if _DRIVE_FOLDER_RX.search(link):
            raise UserError("That is a Drive folder. Link the submitted document itself, "
                             "so it is clear which report was sent.")
    elif PROOF_REQUIRED:
        raise UserError("Add a link to the submitted document to mark this done.")
    if submitted_on:
        try:
            d = _dt.date.fromisoformat(submitted_on)
        except ValueError:
            raise UserError("Submitted-on must be a date (YYYY-MM-DD).") from None
        # +1 day: the server runs on UTC, so for the first 5.5 hours of an IST day "today"
        # in the browser is already tomorrow here.
        if d > _dt.date.today() + _dt.timedelta(days=1):
            raise UserError("Submitted-on cannot be in the future.")
    elif link:
        submitted_on = _today()
    return {"proof_link": link, "submitted_on": submitted_on, "proof_note": note}
