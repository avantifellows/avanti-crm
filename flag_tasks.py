"""Tasks linked to grant flags, and tasks closed with a note (grant page redesign PR 5, Dec 2026).

WHY. A flag is the CRM noticing something (no MoU link); a task is a person's to-do. The
fundraising team asked to act on tasks from the grant page, and to turn a flag into a task with
one click ("+ Task"). Before this nothing linked a task to the flag it came from, so nothing
could close it when the flag was fixed, and a task closed without being done carried no reason.
docs/FLAGS.md ("Flags and tasks are separate") sets the rules this module keeps.

THE COLUMNS (`tasks`, all TEXT, added by webdb._COLUMN_MIGRATIONS):
    flag_code, flag_item   the flag "+ Task" made it from (flag_engine codes; the item is the
                           result's `item`, blank for a flag with one item per grant)
    close_note             why it closed ("Not needed: the donor dropped the ask", "MoU link
                           added by …"). On an OPEN task it may hold CHECK_NOTE (see below).
    closed_by, closed_at   who closed it and when. closed_by == SYNC_USER when the flag's own
                           clear closed it, which is what lets a flag that fires again reopen it.

THE RPCS
    addFlagTask(grant_id, code, item, title, due)   "+ Task". One open task per grant, flag and
            item: an open one is returned as it is, a closed one is reopened, and only then is a
            new one made. Reporting flags open the reporting row (it IS the task: it is marked
            done with a proof link) and CONCERN opens the Concern task; neither makes a row here.
    closeTask(task_id, reason, note)                "Close…": Cancelled, Not needed or Done
            elsewhere, and a note, which is required.
    getGrantTasks(grant_id)                         the grant page's task rows (read).
    set_status() is setTaskStatus's body: a close stamps closed_by/closed_at, a reopen clears
    them, and a task that is not there is an error, not a silent success.

sync(grant, results) APPLIES THE FOUR CONDITIONS (FLAGS.md). It is run with the flag engine's
results for one grant (grant_view.getGrantPage, every time the page is read):
  1. A task closes only when its rule RAN and found the problem fixed. No result for the code
     (the rule does not apply: the grant moved to Ended) or an `unknown` result (the Budget app
     could not be read) leaves the task exactly as it is.
  2. The close note says what fixed it, taken from the change log ("MoU link added by ‹who› on
     ‹date›"). A clear with no edit behind it (the Budget app's projection moved, the AI dropped
     a concern) is decision 7, still open with Akshay: see CLOSE_WITHOUT_EDIT.
  3. A cleared flag that fires again reopens the SAME task (one task per grant, flag and item).
  4. Ticking a task done does not clear a flag that still fires: the flag is worked out from the
     grant, not from the task, so it stays on the page (the page asks "mark done anyway, or
     Don't flag with a note"), and sync never reopens a task a PERSON closed.
A switched-off flag (Don't flag / Not needed, flag_suppressions.py) closes its task with the
same note. A flag that turns into another (FR-UNCHECKED → FR-CHANGED, CARRY) moves the task.

Nothing here runs on a schedule yet: a grant's tasks sync when its page is read. `python -m
flag_tasks --dry-run` lists what a sync of every grant would do, to read before a nightly step
is added (a bulk auto-writer runs as a dry run first).
"""
from __future__ import annotations

import sys

import flag_engine
import task_states
import webdb
from apierrors import Forbidden, UserError

COLS = ("flag_code", "flag_item", "close_note", "closed_by", "closed_at")

# Decision 7 (docs/FLAGS.md), still open with Akshay. False is the recommended rule: a cleared flag
# closes its task only when the change log names the edit that fixed it; a clear with no edit
# behind it only marks the task "Flag cleared: check" and leaves it open. True = every clear closes.
CLOSE_WITHOUT_EDIT = False

SYNC_USER = "flag check"            # closed_by on a task the flag's own clear (or switch-off) closed
CHECK_NOTE = "Flag cleared: check"  # close_note prefix on an OPEN task whose flag cleared with no edit
NOTE_MAX = 2000

# These flags already have a task of their own, so "+ Task" opens it instead of making a row here.
REPORTING = frozenset({"REP-OVERDUE", "REP-OVERDUE-ACCT", "REP-SOON"})
CONCERN = "CONCERN"

# A flag that turns into another carries its task over rather than closing it (FLAGS.md, cond. 1).
CARRY = {"FR-UNCHECKED": "FR-CHANGED"}

# "Close…": reason -> (tasks.status, how the note starts)
REASONS = {"cancelled": ("Cancelled", "Cancelled"),
           "not_needed": ("Cancelled", "Not needed"),
           "done_elsewhere": ("Done", "Done elsewhere")}

# What fixed each flag, as the change log records it (condition 2). kind:
#   field   an edit on THIS grant that sets one of the fields to a non-blank value
#   action  a change-log action on this grant (setGrantBudgetCheck logs "budget-check")
#   renew   a grant that renews this one, or this grant's end date or "not renewing" changed
#   report  a reporting row added for this grant
# A code with no entry has no CRM edit that fixes it (BUD-NONE is fixed in the Budget app).
FIXES = {
    "DOC-MOU": ("field", ("mou_link",), "MoU link added"),
    "DOC-BUDGET": ("field", ("budget_link",), "Budget document link added"),
    "FR-UNCHECKED": ("action", ("budget-check",), "FR's line-budget check recorded"),
    "FR-CHANGED": ("action", ("budget-check",), "FR's line-budget check recorded"),
    "FR-DIFFERS": ("action", ("budget-check",), "FR's line-budget check changed"),
    "BUD-OVER": ("field", ("fy25_amount", "fy26_amount", "fy27_amount", "fy28_amount", "fy29_amount",
                           "fy30_amount", "amount", "carry_forward"), "Grant amount changed"),
    "BUD-UNDER": ("field", ("fy25_amount", "fy26_amount", "fy27_amount", "fy28_amount", "fy29_amount",
                            "fy30_amount", "amount", "carry_forward"), "Grant amount changed"),
    "REN-NOTSTARTED": ("renew", (), "Renewal"),
    "REP-NODATES": ("report", (), "Reporting date added"),
}


# --- small helpers ------------------------------------------------------------------------------

def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _editor(user) -> None:
    import server  # late: server imports this module
    if not server._is_editor(user):
        raise Forbidden("Only an editor can change tasks.")


def _grant(grant_id) -> dict:
    g = webdb.one("grants", "grant_id", _s(grant_id))
    if not g or _s(g.get("archived")):
        raise UserError(f"Grant {_s(grant_id) or '(blank)'} not found.")
    return g


def _task(task_id) -> dict:
    t = webdb.one("tasks", "task_id", _s(task_id))
    if not t:
        raise UserError("That task is not there any more: refresh the page.")
    return t


def _note(note, what: str) -> str:
    n = _s(note)
    if not n:
        raise UserError(f"A note is required when {what}: say why, so the next person can see it.")
    if len(n) > NOTE_MAX:
        raise UserError(f"Keep the note under {NOTE_MAX} characters.")
    return n


def _name(email: str) -> str:
    """A team member's name for a close note, else the login as it was logged."""
    e = _s(email).lower()
    for t in webdb.rows("team"):
        if _s(t.get("email")).lower() == e and _s(t.get("name")):
            return _s(t.get("name"))
    return _s(email) or "someone"


def is_check(t: dict) -> bool:
    """An open task whose flag cleared with no edit behind it: someone should look."""
    return task_states.is_open(t.get("status")) and _s(t.get("close_note")).startswith(CHECK_NOTE)


def tasks_of(g: dict) -> list[dict]:
    """The `tasks` rows on this grant: its Grant field names it (by name, on its account, as the
    Tasks form stores it), or holds its id."""
    gid, name, acct = _s(g.get("grant_id")), _s(g.get("grant_name")), _s(g.get("account"))
    out = []
    for t in webdb.rows("tasks"):
        tg = _s(t.get("grant"))
        if tg and (tg == gid or (name and tg == name and _s(t.get("account")) == acct)):
            out.append(t)
    return out


def linked(g: dict, code: str, item: str = "") -> dict | None:
    """The task linked to this grant, flag and item, open ones first (there should be one)."""
    hits = [t for t in tasks_of(g) if _s(t.get("flag_code")) == code and _s(t.get("flag_item")) == _s(item)]
    hits.sort(key=lambda t: (not task_states.is_open(t.get("status")), _s(t.get("created_at"))))
    return hits[0] if hits else None


# --- writes -------------------------------------------------------------------------------------

def _write(task_id: str, fields: dict, user: str, action: str, old: dict) -> None:
    n = webdb.update_fields("tasks", "task_id", task_id, fields)
    if not n:
        raise UserError("That task is not there any more: refresh the page.")
    webdb.log_change("tasks", task_id, action, user,
                     [{"field": k, "old": _s(old.get(k)), "new": v} for k, v in fields.items()
                      if _s(old.get(k)) != _s(v)])


def set_status(user, task_id, status) -> dict:
    """setTaskStatus: the tick, Undo and the Tasks page. A close stamps who and when; a reopen
    clears the close (the change log keeps the old note)."""
    tid, status = _s(task_id), _s(status)
    t = _task(tid)
    f = {"status": status}
    was_open = task_states.is_open(t.get("status"))
    if task_states.is_closed(status):
        if was_open:
            f.update(closed_by=_s(user), closed_at=webdb.now_iso())
            if is_check(t):
                f["close_note"] = ""
    elif not was_open:
        f.update(close_note="", closed_by="", closed_at="")
    _write(tid, f, user, "status", t)
    return {"ok": True, "task_id": tid, "status": status}


def closeTask(user, task_id, reason, note=""):
    """Close a task without doing it, or done somewhere else, with a note (required).
    reason: cancelled | not_needed | done_elsewhere."""
    _editor(user)
    key = _s(reason).lower().replace(" ", "_")
    if key not in REASONS:
        raise UserError(f"Pick a reason: {', '.join(r.replace('_', ' ') for r in REASONS)}.")
    note = _note(note, "closing a task")
    t = _task(task_id)
    status, lead = REASONS[key]
    f = {"status": status, "close_note": f"{lead}: {note}", "closed_by": _s(user), "closed_at": webdb.now_iso()}
    _write(t["task_id"], f, user, "close", t)
    return {"ok": True, "task_id": t["task_id"], **f}


def _rule(code: str):
    code = _s(code).upper()
    try:
        return flag_engine.rule(code)
    except KeyError:
        raise UserError(f"There is no flag {code or '(blank)'}.") from None


def addFlagTask(user, grant_id, code, item="", title="", due=""):
    """"+ Task" on a flag. Returns {ok, kind: task | reporting | concern, ...}:
        task       {task_id, created | reopened | existing: True}
        reporting  {reporting_id}: the reporting row is the task (marked done with proof)
        concern    {task_id: CONCERN-<account_id>, account_id}: the Concern task on Tasks"""
    _editor(user)
    r = _rule(code)
    g = _grant(grant_id)
    item = _s(item)
    if r.code in REPORTING:
        row = webdb.one("reporting_timelines", "reporting_id", item) if item else None
        if not row:
            raise UserError("This report has no reporting row to open: add it under Reporting.")
        return {"ok": True, "kind": "reporting", "reporting_id": item, "grant_id": g["grant_id"]}
    if r.code == CONCERN:
        import concern_tasks
        return {"ok": True, "kind": "concern", "task_id": concern_tasks.PREFIX + item, "account_id": item}
    t = linked(g, r.code, item)
    if t and task_states.is_open(t.get("status")):
        return {"ok": True, "kind": "task", "task_id": t["task_id"], "existing": True}
    if t:
        _write(t["task_id"], {"status": "Open", "close_note": "", "closed_by": "", "closed_at": ""},
               user, "flag-reopen", t)
        return {"ok": True, "kind": "task", "task_id": t["task_id"], "reopened": True}
    import server
    import task_owner
    owner = task_owner.resolve(server._grant_fr_poc(g))   # the account's FR POC, else the org default
    if not owner:
        raise UserError("Nobody to own this task: set the account's FR POC first.")
    values = {"title": _s(title)[:300] or r.title or r.code, "account": _s(g.get("account")),
              "grant": _s(g.get("grant_name")) or g["grant_id"], "contact": "", "assignee": owner,
              "deadline": _s(due)[:10], "status": "Open",
              "notes": f"From the flag {r.code}" + (f" ({item})" if item else "") + "."}
    res = server.saveRecord(user, {"table": "Tasks", "values": values})
    tid = _s((res or {}).get("id"))
    if not tid:
        raise RuntimeError(f"saveRecord made no task for flag {r.code} on {g['grant_id']}: {res!r}")
    webdb.update_fields("tasks", "task_id", tid, {"flag_code": r.code, "flag_item": item})
    webdb.log_change("tasks", tid, "flag-link", user, [{"field": "flag_code", "old": "", "new": r.code},
                                                        {"field": "flag_item", "old": "", "new": item}])
    return {"ok": True, "kind": "task", "task_id": tid, "created": True}


# --- what fixed it (condition 2) ---------------------------------------------------------------

def _since(t: dict) -> str:
    """When the task last started: made, linked or reopened. Only an edit from then on counts."""
    ts = [_s(t.get("created_at"))]
    for c in webdb.rows("changelog", "table_name='tasks' AND row_id=?", (_s(t.get("task_id")),)):
        if c.get("action") in ("flag-link", "flag-reopen", "flag-sync-reopen") or (
                c.get("action") == "status" and c.get("field") == "status" and task_states.is_open(c.get("new"))):
            ts.append(_s(c.get("ts")))
    return max(ts)


def _sets(c: dict, fields) -> bool:
    """Does this change-log row set one of `fields` to a non-blank value? saveRecord logs one row
    per field; setInlineField logs `field=value` in `new`."""
    f, new = _s(c.get("field")), _s(c.get("new"))
    if f:
        return f in fields and bool(new)
    k, eq, v = new.partition("=")
    return bool(eq) and k in fields and bool(v.strip())


def evidence(g: dict, code: str, since: str) -> str:
    """The close note for a cleared flag: the latest edit since `since` that fixed it, as
    "‹what› by ‹who› on ‹date›"; '' when the change log shows none."""
    spec = FIXES.get(code)
    if not spec:
        return ""
    kind, fields, what = spec
    gid = _s(g.get("grant_id"))
    hits: list[tuple[str, str, str]] = []   # (ts, who, what)
    if kind in ("field", "action"):
        for c in webdb.rows("changelog", "table_name='grants' AND row_id=? AND ts>=?", (gid, since)):
            if (kind == "field" and _sets(c, fields)) or (kind == "action" and c.get("action") in fields):
                hits.append((_s(c.get("ts")), _s(c.get("user")), what))
    elif kind == "renew":
        for c in webdb.rows("changelog", "table_name='grants' AND ts>=?", (since,)):
            f, new = _s(c.get("field")), _s(c.get("new"))
            if (f == "renews_grant_id" and new == gid) or (not f and new == f"renews_grant_id={gid}"):
                hits.append((_s(c.get("ts")), _s(c.get("user")), "Renewal linked"))
            elif _s(c.get("row_id")) == gid and (f in ("no_renewal", "end_date") or
                                                 (not f and new.partition("=")[0] in ("no_renewal", "end_date"))):
                hits.append((_s(c.get("ts")), _s(c.get("user")),
                             "Marked No renewal needed" if "no_renewal" in (f or new) else "End date changed"))
    elif kind == "report":
        for r in webdb.rows("reporting_timelines", "grant_id=?", (gid,)):
            if _s(r.get("created_at")) >= since:
                hits.append((_s(r.get("created_at")), _s(r.get("created_by")), what))
    if not hits:
        return ""
    ts, who, label = max(hits)
    return f"{label} by {_name(who)} on {ts[:10]}"


# --- sync: the four conditions -----------------------------------------------------------------

def _fired_on(rs: list[dict], code: str, item: str) -> list[dict]:
    """The fired results of `code` on this item (any item when the task names none). A clear
    result carries no item: it covers the whole rule."""
    return [r for r in rs if r.get("code") == code and r.get("state") == flag_engine.FIRED
            and (not item or _s(r.get("item")) == item)]


def _off_note(off: dict) -> str:
    if off.get("source") == "default":
        return f"Not needed (default for {off.get('default_for') or 'this kind of grant'}): {off.get('note', '')}"
    lead = "Not needed" if off.get("kind") == "not_needed" else "Don't flag"
    return f"{lead}, by {_name(off.get('by'))} on {_s(off.get('at'))[:10]}: {off.get('note', '')}"


def decide(t: dict, results: list[dict], g: dict, today: str) -> tuple[str, dict] | None:
    """What sync does to one linked task: (action, fields) or None to leave it. Pure but for the
    change-log read in evidence()."""
    code, item = _s(t.get("flag_code")), _s(t.get("flag_item"))
    is_open = task_states.is_open(t.get("status"))
    ran = [r for r in results if r.get("code") == code]
    fired = _fired_on(results, code, item)
    nxt = CARRY.get(code)
    if nxt and not fired and (is_open or _s(t.get("closed_by")) == SYNC_USER) and _fired_on(results, nxt, item):
        return "carry", {"flag_code": nxt}
    if not ran or any(r.get("state") == flag_engine.UNKNOWN for r in ran):
        return None                                                    # condition 1: not checked
    live = [r for r in fired if not r.get("switched_off")]
    if live:
        if not is_open and _s(t.get("closed_by")) == SYNC_USER:       # condition 3: it came back
            return "reopen", {"status": "Open", "close_note": "", "closed_by": "", "closed_at": ""}
        if is_open and is_check(t):
            return "uncheck", {"close_note": ""}
        return None                                                    # condition 4: a person's close stands
    if not is_open:
        return None
    if fired:                                                          # switched off: close with its note
        return "close", {"status": "Cancelled", "close_note": _off_note(fired[0]["switched_off"]),
                         "closed_by": SYNC_USER, "closed_at": webdb.now_iso()}
    proof = evidence(g, code, _since(t))
    if proof:
        return "close", {"status": "Done", "close_note": proof, "closed_by": SYNC_USER,
                         "closed_at": webdb.now_iso()}
    if CLOSE_WITHOUT_EDIT:
        return "close", {"status": "Done", "close_note": f"Flag cleared on {today} (no edit found behind it)",
                         "closed_by": SYNC_USER, "closed_at": webdb.now_iso()}
    if is_check(t):
        return None
    return "check", {"close_note": f"{CHECK_NOTE}: the flag cleared on {today} with no edit behind it. "
                                   "Close the task if the work is done."}


def sync(g: dict, results: list[dict], *, dry_run: bool = False) -> list[dict]:
    """Bring this grant's flag-linked tasks in line with its flag results (every result
    flag_engine.run returned for it, with switch-offs applied). Returns what it did (or would do):
    [{task_id, code, action, fields}]."""
    import datetime as _dt
    today = _dt.date.today().isoformat()
    out = []
    for t in tasks_of(g):
        if not _s(t.get("flag_code")):
            continue
        d = decide(t, results or [], g, today)
        if not d:
            continue
        action, fields = d
        out.append({"task_id": t["task_id"], "code": t.get("flag_code"), "action": action, "fields": fields})
        if not dry_run:
            _write(t["task_id"], fields, SYNC_USER, "flag-sync-" + action, t)
    return out


def sync_all(dry_run: bool = True) -> list[dict]:
    """sync() for every grant that has a flag-linked task. Dry run unless asked."""
    linked_names = {(_s(t.get("account")), _s(t.get("grant"))) for t in webdb.rows("tasks")
                    if _s(t.get("flag_code"))}
    if not linked_names:
        return []
    grants = [g for g in webdb.rows("grants") if not _s(g.get("archived")) and (
        (_s(g.get("account")), _s(g.get("grant_name"))) in linked_names
        or any(n == _s(g.get("grant_id")) for _, n in linked_names))]
    ctx = flag_engine.context()
    out = []
    for g in grants:
        for a in sync(g, flag_engine.run(g, ctx), dry_run=dry_run):
            out.append(dict(a, grant_id=g["grant_id"]))
    return out


# --- the page's rows ---------------------------------------------------------------------------

def page_rows(g: dict, *, done_limit: int = 50) -> dict:
    """{open, done}: this grant's `tasks` rows as task_list.js draws them, open ones by due date,
    then the closed ones newest first (for "Show done")."""
    import server
    names = server._team_name_map()
    rows = []
    for t in tasks_of(g):
        rows.append({"store": "tasks", "task_id": t["task_id"], "text": _s(t.get("title")),
                     "owner": _s(t.get("assignee")), "owner_name": names.get(_s(t.get("assignee")), ""),
                     "deadline": _s(t.get("deadline"))[:10], "status": _s(t.get("status")) or "Open",
                     "notes": _s(t.get("notes")), "flag_code": _s(t.get("flag_code")),
                     "flag_item": _s(t.get("flag_item")), "close_note": _s(t.get("close_note")),
                     "closed_by": _s(t.get("closed_by")), "closed_at": _s(t.get("closed_at")),
                     "closed_by_name": _name(t.get("closed_by")) if _s(t.get("closed_by")) else "",
                     "check": is_check(t), "grant_id": g["grant_id"], "source": "manual"})
    op = sorted((r for r in rows if task_states.is_open(r["status"])),
                key=lambda r: (not r["deadline"], r["deadline"], r["text"]))
    dn = sorted((r for r in rows if not task_states.is_open(r["status"])),
                key=lambda r: r["closed_at"], reverse=True)[:done_limit]
    return {"open": op, "done": dn}


def getGrantTasks(user, grant_id):
    """The grant page's Tasks box: {open, done, reporting}. `reporting` = this grant's open
    reporting rows due within the Tasks page's window (they are marked done with a proof link)."""
    import server
    g = _grant(grant_id)
    out = page_rows(g)
    out["reporting"] = [dict(r, store="reporting", task_id=r["reporting_id"], source="reporting")
                        for r in server._reporting_items() if r.get("grant_id") == g["grant_id"]]
    return out


def main(argv: list[str]) -> int:
    if argv[:1] != ["--dry-run"] and argv[:1] != ["--apply"]:
        print("usage: python -m flag_tasks --dry-run | --apply", file=sys.stderr)
        return 2
    acts = sync_all(dry_run=argv[0] == "--dry-run")
    for a in acts:
        print(f"{a['grant_id']}\t{a['task_id']}\t{a['code']}\t{a['action']}\t{a['fields'].get('close_note', '')}")
    print(f"{len(acts)} task(s) {'would change' if argv[0] == '--dry-run' else 'changed'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
