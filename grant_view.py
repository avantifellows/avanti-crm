"""The grant page's one read: getGrantPage(grant_id) (grant page redesign, PR 4, Dec 2026).

WHY. Until PR 4 the grant page made four calls: getGrantFull for the record, then getTodos,
getDonations (or the Giving payload) for the flags, and the page bucketed the flags into the
Issues counts in the browser (issues.js). The counting rule lived in JavaScript, the tasks were
the whole account's, and a flag switched off with a note (PR 3) could not be shown at all. The
plan (docs/PLAN-grant-page-redesign.md, section 2) says the server decides and the browser
draws, so this module works out everything the page shows and the page draws it.

WHAT IT RETURNS. Everything getGrantFull did (the grant, its account, the money pull, reporting,
meetings, comms, pickers), plus:

  bucket        the grant's funnel bucket (grant_funnel.bucket): committed, pipeline, ...
  board_poc     the ACCOUNT's Board POC, shown read-only in the header (Akshay, 21 Dec 2026)
  flags         {page box: [result]}: every flag-engine result for the grant, every state,
                switch-offs applied (see flags_for). Each result also carries
                  page_box     the grant page box it is drawn in (PAGE_BOX)
                  open         it counts: fired, not switched off, red or amber
                  suppressible a person may switch it off with a note
                  title        what the rule means, in a line
                and switched_off (PR 3) with `by_name` added, when a switch-off covers it.
  attention     the open results, most severe first: the "Needs attention" list
  counts        flag_engine.counts: the same three Issues numbers Giving shows on the grant's row.
                Not drawn on the page. It includes an overdue report tied only to the account,
                which `flags` and `attention` leave out: that one shows once, on the account page
                (account_only, cleanup PR, Dec 2026).
  switch_offs   flag_suppressions.history: every switch-off on the grant, lifted ones included
  tasks         {items, done, sync}: this grant's tasks only (FR team, 21 Dec 2026); PR 5 adds
                the closed ones and runs the flag-task sync on read (grant_tasks)
  money         grant_money.view: committed, received, pending, scheduled; by_year; the payouts
                and linked gifts in date order; the account's gifts that could be linked (PR 6)
  details       field_stages.layout: each Details field's mode at the grant's stage (PR 7)
  documents     grant_documents.view: Needed / Not needed per document, "N of M needed" (PR 7)

WHICH TASKS. An item from getTodos(account) counts when its grant_id is this grant (reporting
rows, meetings, submission deadlines), or when it is a manual task (`tasks` table) whose Grant
field names this grant. The Tasks form stores the grant by NAME, scoped to the account, so a
manual task is matched on the name and the account together. A task with no grant (most
reconcile and account tasks) stays on the account page only. The AI concern is NOT narrowed: it
is account-wide (concern_tasks.live), and where it shows is Akshay's call, still open.

WHY THE ENGINE IS CALLED DIRECTLY. compliance.flags() takes the budget flags from
grant_budget_flags.flags(), which already drops a switched-off budget flag, so through that path
a switched-off BUD-* reads as clear and its grey line would never draw. flag_engine.run() keeps
the switched-off result. The open results are the same either way, so this page and Giving
count the same flags (tests/test_grant_view.py holds them equal).
ACCOUNT ISSUES (PR 8). getAccountIssues(account_id) is the account page's Needs attention, grouped
by grant. Until PR 8 that page listed its issues flat, each "Fix on the grant →" opening the TOP
of the grant, and it counted more than Giving: a "Missing on the grant" row for every grant of
the account, Cultivation, Rejected and Paused included (docs/FLAGS.md, problem 5). Akshay, 21 Dec
2026: "the issues likely need to be grouped by grant and clicking should take us to the box in
the grant." It returns:

  counts        flag_engine.counts over the account's live grants: the sum of what Giving shows
                for them, nothing added. `total` is their sum.
  groups        one per grant with something open, most red first: {grant_id, grant_name,
                grant_code, status, bucket, red, amber, issues}; each issue carries `page_box`,
                the box it is fixed in, so the page opens go('grant', id, '#' + page_box).
  account       the whole-account group {red, amber, issues}: the AI concern and an account-level
                overdue report, ONCE each (flag_engine.is_account_wide). The AI concern is shown
                here only, not under each grant; whether a grant the concern names should show it
                too is Akshay's call, still open.
  clear         committed grants with nothing open.
  switched_off  every Don't flag / Not needed on these grants' flags, with note, who and when.

The groups are cut from flag_engine.buckets, the pairs the counts are made of, so the lines listed
and the numbers shown cannot disagree.
"""
from __future__ import annotations

import flag_engine
import flag_suppressions
import giving_export
import webdb
from apierrors import UserError

# The engine's `box` names → the grant page's box keys. Renewal is drawn inside Details, and the
# AI concern in the AI read. Anything the map does not name keeps its own name (money, meetings,
# comms: the proposed rules switched off in flag_decisions.py; `money` is PR 6's box).
PAGE_BOX = {"renewal": "details", "ai_read": "ai", "budget": "budget",
            "documents": "documents", "reporting": "reporting"}


def page_box(r: dict) -> str:
    return PAGE_BOX.get(r.get("box") or "", r.get("box") or "details")


def account_only(r: dict) -> bool:
    """An overdue report tied to the account and no grant (REP-OVERDUE-ACCT). It rides on every
    committed grant of the account, so it is shown once, on the account page (getAccountIssues'
    Whole account group), and not on each grant page (cleanup PR, Dec 2026). The AI concern is
    also account-wide, but where it shows is Akshay's open call, so it stays."""
    return r.get("family") == "reporting" and flag_engine.is_account_wide(r)


def counts_as_flag(r: dict) -> bool:
    """Fired, not switched off, and red or amber: what turns a box red, lists in Needs
    attention and adds to the counts. Info results (REP-NODATES, FR-UNCHECKED) stay hidden, as
    they are on Giving, until PR 7 decides them (docs/FLAGS.md, decisions 3 and 8)."""
    return flag_engine.is_open(r) and (r.get("rank") or 0) >= 2


def _names_by_email() -> dict:
    out = {}
    for t in webdb.rows("team"):
        for e in [t.get("email")] + str(t.get("other_emails") or "").split(","):
            e = str(e or "").strip().lower()
            if e:
                out.setdefault(e, t.get("name") or t.get("initials") or "")
    return out


def _who(email: str, names: dict) -> str:
    e = str(email or "").strip()
    return names.get(e.lower()) or (e.split("@")[0] if "@" in e else e)


def name_for(email: str) -> str:
    """One email -> the team member's name (the part before @ when they are not on the team)."""
    return _who(email, _names_by_email())


def flags_for(g: dict, ctx: dict | None = None) -> list[dict]:
    """Every engine result for one grant, annotated for the page (see the module docstring)."""
    ctx = flag_engine.context() if ctx is None else ctx
    if "suppress" not in ctx:
        ctx = dict(ctx, suppress=flag_suppressions.snapshot())
    rules = {r.code: r for r in flag_engine.registry()}
    names = None
    out = []
    for r in flag_engine.run(g, ctx):
        rule = rules.get(r["code"])
        r = dict(r, page_box=page_box(r), open=counts_as_flag(r),
                 suppressible=bool(rule and rule.suppressible), title=(rule.title if rule else ""))
        if r.get("switched_off"):
            names = _names_by_email() if names is None else names
            r["switched_off"] = dict(r["switched_off"], by_name=_who(r["switched_off"].get("by"), names))
        out.append(r)
    return out


def grant_core(user, grant_id: str) -> dict:
    """The grant and what its boxes draw: getGrantFull's whole answer (moved here from
    server.py, which may only shrink), plus the account's Board POC."""
    import server
    g = next((x for x in server._rows("grants") if x.get("grant_id") == grant_id), None)
    if not g:
        raise UserError("Grant not found")
    acct_name = (g.get("account") or "").strip()
    acct = next((a for a in server._rows("accounts")
                 if (a.get("account_name") or "") == acct_name), None)
    return {"grant": g, "utilised": server._gmu.view(g, server._funds_available),
            # The year the Budget box shows and saves to, and whether the pull is for that year.
            "this_year": giving_export.this_year(g.get("entity")),
            "pull_year": server._bu.pull_year(g.get("entity")),
            "account_id": acct.get("account_id") if acct else "",
            "account_name": acct_name,
            # The grant's FR POC IS the account's (see server._grant_fr_poc): sent alongside so
            # the page can show it and link the edit back to the account. Board POC likewise.
            "fr_poc": acct.get("fr_poc", "") if acct else "",
            "board_poc": acct.get("board_poc", "") if acct else "",
            # Comms deliverables owed on THIS grant (the comms grid's rows).
            "comms": sorted([dict(r) for r in webdb.rows("comms_engagements")
                             if r.get("grant_id") == grant_id and (r.get("status") or "") != "Dismissed"],
                            key=lambda r: (r.get("quarter") or "Z", r.get("due_date") or "Z")),
            "reporting": server._reporting_for(grant_id=grant_id),
            "meetings": server.getGrantMeetings(user, grant_id),
            # Actuals, projection, line items and expense heads from the daily Budget connector
            # pull (budget_utilisation.py); the Budget and utilisation box reads only this.
            "budget": server._bu.for_grant(g.get("grant_code") or "", grant_id=g.get("grant_id") or ""),
            # Pickers, so ops POC and cost centre are lookups, not free text.
            "ops_team": server._team_picker_options("Operations"),
            "centres": server._FLEX_CLASSES + sorted({c.get("cost_centre", "") for c in server._cost_centre_budgets()
                                                      if c.get("cost_centre")})}


def grant_tasks(user, g: dict, account_id: str, results: list | None = None) -> dict:
    """{items, done, sync}: the Tasks box (see WHICH TASKS above). Manual tasks come from
    flag_tasks.page_rows, which carries the flag link, the close note and the owner's name, and
    which also lists the closed ones for "Show done". The other rows (reporting, submission
    deadlines, meetings) come from getTodos as before.

    When `results` is given, flag_tasks.sync runs first, so a flag fixed since the last visit has
    already closed its task. If the sync fails the page still draws: the error is logged with its
    stack and returned in `sync.error`, which the page shows (errors are loud, not page-breaking)."""
    import logging
    import server
    import flag_tasks
    sync = {"changed": []}
    if results is not None:
        try:
            sync["changed"] = flag_tasks.sync(g, results)
        except Exception as e:  # noqa: BLE001 — logged with stack, shown on the page
            logging.getLogger(__name__).exception("flag task sync failed for %s", g.get("grant_id"))
            sync["error"] = f"Could not bring the flag tasks up to date: {e}"
    rows = flag_tasks.page_rows(g)
    items = []
    if account_id:
        gid = g.get("grant_id") or ""
        for t in (server.getTodos(user, account_id) or {}).get("items") or []:
            if (t.get("grant_id") == gid and t.get("store") not in ("tasks", "concern")
                    and t.get("near_term") is not False):
                items.append(dict(t, source=t.get("source") or t.get("store")))
    items += rows["open"]
    items.sort(key=lambda r: (not r.get("deadline"), str(r.get("deadline") or "")[:10], r.get("text") or ""))
    return {"items": items, "done": rows["done"], "sync": sync}


def getGrantPage(user, grant_id):
    """Everything the grant page draws, in one call (see the module docstring)."""
    import field_stages
    import grant_documents
    import grant_funnel
    import grant_money
    import grant_renewals
    p = grant_core(user, grant_id)
    g = p["grant"]
    snap = flag_suppressions.snapshot()
    results = flags_for(g, dict(flag_engine.context(), suppress=snap))
    shown = [r for r in results if not account_only(r)]     # the account-level report: account page
    by_box: dict[str, list] = {}
    for r in shown:
        by_box.setdefault(r["page_box"], []).append(r)
    attention = [r for r in flag_engine.fired_only(shown) if r["open"]]
    p.update(
        bucket=grant_funnel.bucket(g.get("status")),
        flags=by_box,
        attention=attention,
        counts=flag_engine.counts([{"account_id": p["account_id"], "account": g.get("account"),
                                    "flags": results}]),
        switch_offs=flag_suppressions.history(grant_id),
        tasks=grant_tasks(user, g, p["account_id"], results),
        money=grant_money.view(g),   # the Committed and received box (grant_money.py, PR 6)
        details=field_stages.layout(g, fr_poc=p.get("fr_poc", ""), board_poc=p.get("board_poc", "")),
        documents=grant_documents.view(g, snap, who=_who_fn()),
        renewal=grant_renewals.for_page(g))     # the header's Renewal line
    return p


def _who_fn():
    names = None

    def who(email):
        nonlocal names
        names = _names_by_email() if names is None else names
        return _who(email, names)
    return who


# --- the account page (PR 8) ------------------------------------------------------------

def account_grants(account_name: str) -> list[dict]:
    """The account's live grants: unarchived, matched by name (grants.account holds the name)."""
    return [g for g in webdb.rows("grants", "account=?", (account_name,))
            if not str(g.get("archived") or "").strip()]


def _issue(r: dict) -> dict:
    keep = ("code", "family", "severity", "rank", "label", "detail", "item")
    return dict({k: r.get(k) for k in keep}, page_box=page_box(r))


def _tally(issues: list[dict]) -> dict:
    return {"red": sum(1 for i in issues if i["severity"] == "red"),
            "amber": sum(1 for i in issues if i["severity"] == "amber")}


def account_issues(account: dict, grants: list[dict], ctx: dict | None = None) -> dict:
    """getAccountIssues' answer for one account (see ACCOUNT ISSUES above); `ctx` is
    flag_engine.context()."""
    import grant_funnel
    ctx = flag_engine.context() if ctx is None else ctx
    aid = account.get("account_id") or ""
    results = flag_engine.evaluate(grants, ctx)
    rows = [{"account_id": aid, "account": g.get("account"), "grant_id": g.get("grant_id"),
             "flags": results.get(g.get("grant_id") or "", [])} for g in grants]
    b = flag_engine.buckets(rows)

    by_gid: dict[str, list] = {}
    whole: list[dict] = []
    for key in flag_engine.ISSUE_KEYS:
        for row, f in b[key]:
            (whole if flag_engine.is_account_wide(f) else by_gid.setdefault(row["grant_id"], [])).append(_issue(f))

    def ordered(xs):
        return sorted(xs, key=lambda i: -(i["rank"] or 0))

    groups, clear = [], []
    funnel = ctx.get("funnel")
    for g in grants:
        gid = g.get("grant_id") or ""
        head = {"grant_id": gid, "grant_name": g.get("grant_name") or g.get("grant_code") or gid,
                "grant_code": g.get("grant_code") or "", "status": g.get("status") or "",
                "bucket": grant_funnel.bucket(g.get("status"), funnel)}
        if by_gid.get(gid):
            its = ordered(by_gid[gid])
            groups.append(dict(head, issues=its, **_tally(its)))
        elif head["bucket"] == "committed":
            clear.append(head)
    groups.sort(key=lambda x: (-x["red"], -x["amber"], x["grant_name"].lower()))

    names = {g.get("grant_id"): g.get("grant_name") or g.get("grant_code") or "" for g in grants}
    people = None
    off = []
    for gid, rs in results.items():
        for r in rs:
            s = r.get("switched_off")
            if s and r.get("state") == flag_engine.FIRED:
                people = _names_by_email() if people is None else people
                off.append({"grant_id": gid, "grant_name": names.get(gid, ""), "code": r["code"],
                            "label": r.get("label") or "", "page_box": page_box(r),
                            "kind": s.get("kind"), "source": s.get("source"), "note": s.get("note") or "",
                            "by": s.get("by") or "",
                            "by_name": _who(s.get("by"), people), "at": s.get("at") or "",
                            "default_for": s.get("default_for") or ""})
    for s in (flag_suppressions.account_rows(aid) if aid else ()):     # the AI concern's "Not a concern"
        people = _names_by_email() if people is None else people
        r = flag_engine.rule(s.get("flag_code"))
        off.append({"grant_id": "", "grant_name": "Whole account", "code": r.code, "label": "AI concern",
                    "page_box": "summary", "kind": s.get("kind"), "source": "account", "id": s.get("suppression_id"),
                    "note": s.get("note") or "", "by": s.get("set_by") or "", "by_name": _who(s.get("set_by"), people),
                    "at": s.get("set_at") or "", "until": s.get("until") or "", "default_for": ""})

    counts = flag_engine.counts(rows)
    whole = ordered(whole)
    return {"account_id": aid, "account_name": account.get("account_name") or "",
            "counts": counts, "total": sum(counts.values()), "groups": groups,
            "account": dict(issues=whole, **_tally(whole)), "clear": clear, "switched_off": off}


def getAccountIssues(user, account_id):
    """The account page's Needs attention, grouped by grant (see ACCOUNT ISSUES above)."""
    acct = webdb.one("accounts", "account_id", account_id or "")
    if not acct:
        raise UserError("Account not found")
    ctx = flag_engine.context()
    if "suppress" not in ctx:
        ctx = dict(ctx, suppress=flag_suppressions.snapshot())
    return account_issues(acct, account_grants(acct.get("account_name") or ""), ctx)
