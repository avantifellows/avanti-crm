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
  counts        flag_engine.counts: the same three Issues numbers Giving and the account page show
  switch_offs   flag_suppressions.history: every switch-off on the grant, lifted ones included
  tasks         {items}: this grant's tasks only (FR team, 21 Dec 2026)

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
"""
from __future__ import annotations

import flag_engine
import flag_suppressions
import webdb
from apierrors import UserError

# The engine's `box` names → the grant page's box keys. Renewal is drawn inside Details, and the
# AI concern in the AI read. Anything the map does not name keeps its own name.
PAGE_BOX = {"renewal": "details", "ai_read": "ai", "budget": "budget",
            "documents": "documents", "reporting": "reporting"}


def page_box(r: dict) -> str:
    return PAGE_BOX.get(r.get("box") or "", r.get("box") or "details")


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


def grant_tasks(user, g: dict, account_id: str) -> dict:
    """{items}: getTodos for the account, narrowed to this grant (see WHICH TASKS above)."""
    import server
    if not account_id:
        return {"items": []}
    gid, name, acct = g.get("grant_id") or "", (g.get("grant_name") or "").strip(), (g.get("account") or "").strip()
    named = {t.get("task_id") for t in server._rows("tasks")
             if name and (t.get("grant") or "").strip() == name and (t.get("account") or "").strip() == acct}
    items = []
    for t in (server.getTodos(user, account_id) or {}).get("items") or []:
        if t.get("grant_id") == gid:
            items.append(t)
        elif t.get("store") == "tasks" and t.get("task_id") in named:
            items.append(dict(t, grant_id=gid))
    return {"items": items}


def getGrantPage(user, grant_id):
    """Everything the grant page draws, in one call (see the module docstring)."""
    import grant_funnel
    p = grant_core(user, grant_id)
    g = p["grant"]
    results = flags_for(g)
    by_box: dict[str, list] = {}
    for r in results:
        by_box.setdefault(r["page_box"], []).append(r)
    attention = [r for r in flag_engine.fired_only(results) if r["open"]]
    p.update(
        bucket=grant_funnel.bucket(g.get("status")),
        flags=by_box,
        attention=attention,
        counts=flag_engine.counts([{"account_id": p["account_id"], "account": g.get("account"),
                                    "flags": results}]),
        switch_offs=flag_suppressions.history(grant_id),
        tasks=grant_tasks(user, g, p["account_id"]))
    return p
