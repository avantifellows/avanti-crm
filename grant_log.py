"""The grant page's activity log: getGrantLog(grant_id), who did what on one grant, newest first.

WHY. Akshay, 22 Dec 2026: "activity log of all notes, removal of flags etc are missing from the
grant page". There never was one: every change was logged, but only the Edit log page (all records,
raw ids and column names) showed it, and getGrantPage's `switch_offs` was sent and never drawn.

WHAT IT READS. Nothing new is stored. The `changelog` rows of the grant and of the records that
hang off it, plus `flag_suppressions` (the switch-offs, with their notes):
    grants                field edits, notes, documents, status, renewals, FR's budget check
    tasks                 added, edited, closed (with the close note), reopened, deleted
    reporting_timelines   reports added, edited, marked done, deleted
    grant_meetings        meetings added, edited, held, hidden; calendar invites
    grant_disbursements   payouts; donations.grant_id: gifts linked and unlinked
    comms_engagements     comms items on the grant
A task, report, meeting or payout whose adding was not logged falls back to its own created_by /
created_at. An old inline edit has no previous value (inline_log.py), so it reads "set to": the log
never guesses what a value was. A meeting pulled from a calendar is left out: nobody did it.
Defaults for a kind of grant (flag_defaults) are left out too: they are not about this grant.

RETURNS {events: [...], total}, at most LIMIT events. Each event:
    ts     as logged, UTC, minute precision
    who    a name, never an email or a team id; agent: True when it was done through Claude
    kind   note | flag | task | document | report | meeting | money | renewal | comms | edit | grant
    text   what happened, in plain words
    note   the words someone wrote: the note, the close note, why a flag was switched off
    was    the text it replaced (notes and long text only), when it was recorded
    lines  [str], when one save changed several fields
    link   the document or proof, when it is a web link
Rows logged by one person in one minute on one record are one event.

WHO MAY SEE IT. The same people who see the Edit log (getChangelog is a read for every viewer), and
less of it: an invite's row holds the guests' email addresses, so only their number is sent.
"""
from __future__ import annotations

import re
from datetime import date

import flag_engine
import flag_suppressions
import flag_tasks
import grant_move
import task_states
import webdb
from apierrors import UserError
from flag_rules_docs import DOCUMENTS
from formatting import fmt_money

LIMIT = 300
TEXT_MAX = 2000

DOC_LABEL = {col: lab for lab, col in DOCUMENTS}
# Labels for columns neither SCHEMA nor field_stages names.
EXTRA_LABEL = {
    **DOC_LABEL, "mou_summary": "MoU summary", "reporting_frequency": "Reporting frequency",
    "period": "Period", "comms_ask": "What the donor asked of comms", "comms_q1": "Comms Q1",
    "comms_q2": "Comms Q2", "comms_q3": "Comms Q3", "comms_q4": "Comms Q4", "start_date": "Start date",
    "end_date": "End date", "utilised_amount": "Utilised amount", "utilised_as_of": "Utilised as of",
    "amount": "Amount", "carry_forward": "Carry forward", "report_type": "Report", "report_format": "Format",
    "deadline": "Due date", "needs_program": "Needs programme input", "needs_finance": "Needs finance input",
    "due_date": "Due date", "received_on": "Received on", "note": "Note", "source": "Source",
    "fr_poc": "FR POC", "submitted_on": "Submitted on", "proof_link": "Proof", "done_on": "Done on",
}
LONG = {"notes", "mou_summary", "flexibility_description", "comms_ask", "comms_q1", "comms_q2", "comms_q3",
        "comms_q4", "rejection_reason", "comms_suggestion"}
PEOPLE = {"ops_poc", "fr_poc", "board_poc", "assignee", "owner"}
MONEY = {"amount", "utilised_amount", "carry_forward"}
_YEAR = re.compile(r"^fy(\d\d)_(amount|carry)$")
_DATE = re.compile(r"^(\d{4})-(\d\d)-(\d\d)")
_SWEPT = re.compile(r"^(\w+) ← (.*?) \(typed ")   # doc_sweep.py's note on a link it filled


def _s(v) -> str:
    s = str(v if v is not None else "").strip()
    return "" if s in ("None", "nan") else s


def _new(c: dict) -> str:
    return _s(c.get("new")) or _s(c.get("detail"))   # `detail`: the log's first shape


def _ts(v) -> str:
    return _s(v).replace("T", " ")[:16]


def _date(v) -> str:
    m = _DATE.match(_s(v))
    if not m:
        return _s(v)
    try:
        d = date(int(m[1]), int(m[2]), int(m[3]))
    except ValueError:
        return _s(v)
    return f"{d.day} {d:%b} {d.year}"


def _url(v) -> str:
    return _s(v) if _s(v).lower().startswith(("http://", "https://")) else ""


def _pair(c: dict) -> tuple[str, str, str]:
    """(field, old, new) of a change-log row, either shape: one row per field, or `field=value` in
    `new` with the field blank (setInlineField)."""
    f, new = _s(c.get("field")), _new(c)
    if f:
        return f, _s(c.get("old")), new
    k, eq, v = new.partition("=")
    return (k, _s(c.get("old")), _s(v)) if eq and k.isidentifier() else ("", _s(c.get("old")), new)


class _Log:
    """One grant's log: the lookups its wording needs, and the events so far."""

    def __init__(self, g: dict):
        import grant_view
        import server
        self.g, self.gid, self.events = g, _s(g.get("grant_id")), []
        self.entity, self.cur = _s(g.get("entity")) or "AF India", _s(g.get("currency"))
        self.people = {**server._team_name_map(), **grant_view._names_by_email()}
        self.labels = self._labels(server.SCHEMA)
        self._grants = None

    # --- words -----------------------------------------------------------------------------

    @staticmethod
    def _labels(schema: dict) -> dict:
        import field_stages
        out = {t: {f["name"]: f["label"] for f in spec["fields"]} for t, spec in schema.items()}
        one = {f["cols"][0]: f["label"] for f in field_stages.FIELDS if len(f["cols"]) == 1}
        out["Grants"] = {**out["Grants"], **one, **EXTRA_LABEL, "notes": "Notes"}
        return out

    def label(self, field: str, table: str = "Grants") -> str:
        m = _YEAR.match(field)
        if m:
            year = ("CY" if self.entity == "AF USA" else "FY") + m[1]      # as the page writes it (_yLabel)
            return f"{year} {'amount' if m[2] == 'amount' else 'carry forward'}"
        return (self.labels.get(table, {}).get(field) or EXTRA_LABEL.get(field)
                or field.replace("_", " ").strip().capitalize())

    def who(self, user) -> str:
        u = _s(user)
        if u == flag_tasks.SYNC_USER:
            return "Automatic check"
        name = self.people.get(u) or self.people.get(u.lower())
        if name:
            return name
        return u.split("@")[0] if "@" in u else "CRM"   # "system", an import: not a person

    def person(self, v) -> str:
        return ", ".join(self.people.get(p) or self.people.get(p.lower()) or p.split("@")[0]
                         for p in (x.strip() for x in _s(v).split(",")) if p)

    def grant_name(self, gid) -> str:
        if self._grants is None:
            self._grants = {_s(x.get("grant_id")): x for x in webdb.rows("grants")}
        x = self._grants.get(_s(gid)) or {}
        return _s(x.get("grant_name")) or _s(x.get("grant_code")) or "a grant that is no longer here"

    def value(self, field: str, v, cur: str = "") -> str:
        v = _s(v)
        if not v:
            return ""
        if field in MONEY or _YEAR.match(field):
            shown = fmt_money(v, cur or self.cur)
            return shown if shown != "—" else v
        if field in PEOPLE:
            return self.person(v)
        if field.startswith("needs_"):
            return "yes" if v == "1" else "no"
        return v if len(v) <= 160 else v[:157] + "…"

    def change(self, field: str, old: str, new: str, table: str = "Grants", cur: str = "") -> str:
        """One field's change in words. No `was` when the old value was not recorded."""
        lab = self.label(field, table)
        o, n = self.value(field, old, cur), self.value(field, new, cur)
        if _DATE.match(old):
            o = _date(old)
        if _DATE.match(new):
            n = _date(new)
        if field.endswith("_link"):
            return f"{lab} link " + ("removed" if not new else "changed" if old else "added")
        if not new:
            return f"{lab} cleared" + (f" (was {o})" if o else "")
        return f"{lab}: {o} → {n}" if o else f"{lab} set to {n}"

    # --- events ----------------------------------------------------------------------------

    def add(self, ts, user, kind, text, note="", was="", lines=None, link="", agent=False) -> None:
        self.events.append({"ts": _ts(ts), "who": self.who(user), "kind": kind, "text": text,
                            "note": _s(note)[:TEXT_MAX], "was": _s(was)[:TEXT_MAX], "lines": lines or [],
                            "link": _url(link), "agent": bool(agent)})

    def fields(self, rows: list[dict], table: str, kind: str, what: str, cur: str = "") -> None:
        """The field edits of one save as one event: `what` leads when it is about another record."""
        changed: dict = {}
        for c in rows:
            f, old, new = _pair(c)
            if not f or f in ("updated_at", "updated_by"):
                continue
            changed[f] = (old, new)
        lines = [self.change(f, o, n, table, cur) for f, (o, n) in changed.items()]
        if not lines:
            return
        head = f"{what}: " if what else ""
        one = len(lines) == 1
        c = rows[0]
        self.add(c.get("ts"), c.get("user"), kind,
                 head + lines[0] if one else f"{head}{len(lines)} fields changed",
                 lines=[] if one else lines, agent=c.get("source") == "agent",
                 link=next((n for f, (_, n) in changed.items() if f.endswith("_link")), "") if one else "")


# --- the change-log rows ------------------------------------------------------------------------

def _rows(log: _Log) -> tuple[dict, dict]:
    """({table: {row_id: record}}, the change-log rows about the grant, oldest first). The log has
    no index and tens of thousands of rows, so it is scanned twice in SQL and never loaded whole."""
    g, gid = log.g, log.gid
    recs = {
        "tasks": {_s(t.get("task_id")): t for t in flag_tasks.tasks_of(g)},
        "reporting_timelines": {_s(r.get("reporting_id")): r
                                for r in webdb.rows("reporting_timelines", "grant_id=?", (gid,))},
        "grant_meetings": {_s(m.get("meeting_id")): m for m in webdb.rows("grant_meetings", "grant_id=?", (gid,))},
        "grant_disbursements": {_s(d.get("disb_id")): d
                                for d in webdb.rows("grant_disbursements", "grant_id=?", (gid,))},
        "comms_engagements": {_s(e.get("engagement_id")): e
                              for e in webdb.rows("comms_engagements", "grant_id=?", (gid,))},
    }
    ids = {t: set(r) for t, r in recs.items()}
    ids["reporting_timelines"] |= {_s(r.get("series_id")) for r in recs["reporting_timelines"].values()} - {""}
    # An invite is logged under the calendar's own id; its meeting is keyed gcal:<id>.
    ids["grant_meetings"] |= {m.removeprefix("gcal:") for m in recs["grant_meetings"]}
    ids["tasks"] |= _deleted_tasks(g)
    ids["reporting_timelines"] |= {_s(r["row_id"]) for r in webdb.rows(
        "changelog", "table_name='reporting_timelines' AND field='grant_id' AND new=?", (gid,))
        if not webdb.one("reporting_timelines", "reporting_id", r["row_id"])}
    where = ["(table_name='grants' AND (row_id=? OR (field='renews_grant_id' AND (new=? OR old=?)) OR new=? "
             "OR (IFNULL(field,'')='' AND old=? AND new LIKE 'renews_grant_id=%') "
             "OR (action='merge' AND instr(new, ?) > 0)))",
             "(table_name='donations' AND field='grant_id' AND (new=? OR old=?))"]
    params = [gid, gid, gid, f"renews_grant_id={gid}", gid, f"({gid})", gid, gid]
    for t, some in ids.items():
        if some:
            where.append(f"(table_name='{t}' AND row_id IN ({','.join('?' * len(some))}))")
            params += sorted(some)
    with webdb._conn() as c:
        got = [dict(r) for r in c.execute(
            f"SELECT * FROM changelog WHERE IFNULL(action,'') <> ? AND ({' OR '.join(where)}) ORDER BY ts, rowid",
            [grant_move.CASCADE, *params]).fetchall()]       # a move is one event, the grant's own
    return recs, got


def _deleted_tasks(g: dict) -> set:
    """Tasks that were on this grant and are gone: the log's own add rows name the grant and account."""
    gid, name, acct = _s(g.get("grant_id")), _s(g.get("grant_name")), _s(g.get("account"))
    names = [n for n in (gid, name) if n]
    accts = [acct, *grant_move.past_accounts(gid)]
    ids = {_s(r["row_id"]) for r in webdb.rows(
        "changelog", f"table_name='tasks' AND field='grant' AND new IN ({','.join('?' * len(names))})", tuple(names))}
    out = set()
    for tid in ids:
        if webdb.one("tasks", "task_id", tid):
            continue        # still there: tasks_of says whether it is this grant's
        if webdb.rows("changelog", "table_name='tasks' AND row_id=? AND ((field='account' "
                      f"AND new IN ({','.join('?' * len(accts))})) OR (field='grant' AND new=?))", (tid, *accts, gid)):
            out.add(tid)
    return out


def _groups(rows: list[dict], by_action: bool = True) -> list[list[dict]]:
    """Rows of one save together: the same minute, person and record (and action). A field that
    comes up again is a second save in that minute (closed, then reopened), so it starts a new group."""
    out: list = []
    last: dict = {}
    for c in rows:
        k = (_ts(c.get("ts")), _s(c.get("user")), _s(c.get("row_id")), _s(c.get("source")),
             _s(c.get("action")) if by_action else "")
        f = (_s(c.get("action")), _pair(c)[0])
        if k not in last or (f[1] and f in last[k][1]):
            last[k] = ([], set())
            out.append(last[k][0])
        last[k][0].append(c)
        last[k][1].add(f)
    return out


# --- one function per kind of record ------------------------------------------------------------

def _grant_rows(log: _Log, rows: list[dict]) -> None:
    own = [c for c in rows if _s(c.get("row_id")) == log.gid]
    created = any(c.get("action") == "add" for c in own)
    if not created and _s(log.g.get("created_at")):
        log.add(log.g["created_at"], log.g.get("created_by"), "grant", "Grant added")
    long_now: dict = {}      # field -> the last value the log holds, to tell added from edited
    for grp in _groups(own, by_action=False):
        c0 = grp[0]
        meta = {"ts": c0.get("ts"), "user": c0.get("user"), "agent": c0.get("source") == "agent"}
        if any(c.get("action") == "add" for c in grp):
            log.add(kind="grant", text="Grant added", **meta)
            long_now.update({f: n for f, _, n in map(_pair, grp) if f in LONG})
        plain, docs, swept = [], [], {}
        for c in grp:
            a, (f, old, new) = c.get("action"), _pair(c)
            if a == "add":
                continue
            if a == "archive" or a == "unarchive":
                log.add(kind="grant", text="Grant archived" if a == "archive" else "Grant restored from the archive", **meta)
            elif a == "budget-check":
                verdict, _, note = _new(c).partition(": ")
                log.add(kind="money", text="Line-budget check cleared" if verdict == "check cleared"
                        else f"Line-budget check by FR: {verdict}", note=note, **meta)
            elif a == "code-parked":
                log.add(kind="edit", text="Grant code changed, because another live grant uses it", **meta)
            elif a == "note":
                m = _SWEPT.match(_new(c))
                if m:
                    swept[m[1]] = m[2]
                else:
                    log.add(kind="note", text="Note", note=_new(c), **meta)
            elif a == "merge":
                log.add(kind="grant", text="Merged into another grant", **meta)
            elif a == grant_move.MOVE:       # two rows: the account, and what went with the grant
                if f == "account":
                    went = next((_new(x) for x in grp if _s(x.get("field")) == "carried"), "")
                    log.add(kind="grant", text=f"Moved from {old or 'no account'} to {new}",
                            note=f"With it: {went}" if went else "", **meta)
            elif f == "renews_grant_id":
                log.add(kind="renewal", text=f"Set as the renewal of {log.grant_name(new)}" if new
                        else "No longer the renewal of " + (log.grant_name(old) if old else "another grant"), **meta)
            elif f == "no_renewal":
                log.add(kind="renewal", text="Renewal set to No renewal needed" if new
                        else "Renewal no longer set to No renewal needed", **meta)
            elif f in LONG:
                _long(log, f, old, new, long_now, created, meta)
            elif f.endswith("_link"):
                docs.append(c)
            elif a == "bulk-status" and not f:
                plain.append(dict(c, field="status"))
            elif f:
                plain.append(c)
        log.fields(plain, "Grants", "edit", "")
        for c in docs:
            f = _pair(c)[0]
            log.fields([c], "Grants", "document", "")
            if f in swept:
                log.events[-1]["note"] = f"File found in Drive: {swept[f]}"
    for c in rows:
        if _s(c.get("row_id")) == log.gid:
            continue
        meta = {"ts": c.get("ts"), "user": c.get("user"), "agent": c.get("source") == "agent"}
        if c.get("action") == "merge":
            log.add(kind="grant", text=f"Merged in: {_new(c).split(' → ')[0]}", **meta)
        else:
            name = log.grant_name(c.get("row_id"))
            log.add(kind="renewal", text=f"{name} set as this grant's renewal" if _pair(c)[2] == log.gid
                    else f"{name} is no longer this grant's renewal", **meta)


def _long(log: _Log, f: str, old: str, new: str, seen: dict, created: bool, meta: dict) -> None:
    """Notes and other free text: added, edited or deleted, with the words. When neither the row nor
    an earlier one says what was there, and the grant's own adding is not in the log, it reads
    "written": it may have replaced something."""
    before = old or seen.get(f, "")
    known = bool(before) or created or f in seen
    seen[f] = new
    lab = log.label(f)
    kind = "note" if f == "notes" else "comms" if f.startswith("comms_") else "edit"
    if not new:
        log.add(kind=kind, text=f"{lab} deleted", was=before, **meta)
    elif not before:
        log.add(kind=kind, text=f"{lab} {'added' if known else 'written'}", note=new, **meta)
    elif new != before and (new.startswith(before) or new.endswith(before)):
        more = new[len(before):] if new.startswith(before) else new[:-len(before)]
        log.add(kind=kind, text=f"{lab} added to", note=more, **meta)
    else:
        log.add(kind=kind, text=f"{lab} edited", note=new, was=before, **meta)


_SYNC = {"flag-sync-check": "Flag cleared, task left open to check: ", "flag-sync-uncheck": "Flag is back, task still open: ",
         "flag-sync-carry": "Task now follows a newer flag: ", "flag-sync-reopen": "Task reopened, the flag came back: ",
         "flag-reopen": "Task reopened from its flag: ", "delete": "Task deleted: "}


def _task_rows(log: _Log, rows: list[dict], recs: dict) -> None:
    title = {tid: _s(t.get("title")) for tid, t in recs.items()}
    for c in rows:
        if c.get("field") == "title" and _new(c):
            title.setdefault(_s(c.get("row_id")), _new(c))
    logged = {_s(c.get("row_id")) for c in rows if c.get("action") == "add"}
    for tid, t in recs.items():
        if tid not in logged and _s(t.get("created_at")):
            log.add(t["created_at"], t.get("created_by"), "task", f"Task added: {title[tid]}")
    for grp in _groups(rows, by_action=False):
        tid = _s(grp[0].get("row_id"))
        name = title.get(tid) or "(untitled)"
        by: dict = {}
        for c in grp:
            by.setdefault(_s(c.get("action")), []).append(c)
        for a, cs in by.items():
            if a in ("rename-cascade", "flag-link"):
                continue            # the CRM keeping a name in step; the link shows on its add
            vals = {f: (o, n) for f, o, n in map(_pair, cs) if f}
            meta = {"ts": cs[0].get("ts"), "user": cs[0].get("user"), "kind": "task",
                    "agent": cs[0].get("source") == "agent"}
            note = vals.get("close_note", ("", ""))[1]
            if a == "add":
                to, due = vals.get("assignee", ("", ""))[1], vals.get("deadline", ("", ""))[1]
                flag = next((_new(c) for c in by.get("flag-link", []) if c.get("field") == "flag_code"), "")
                extra = [f"for {log.person(to)}" if to else "", f"due {_date(due)}" if due else "",
                         f"from the flag “{_flag(flag)}”" if flag else ""]
                log.add(text=f"Task added: {name}", note=", ".join(x for x in extra if x), **meta)
            elif a in ("close", "flag-sync-close"):
                log.add(text=f"Task closed: {name}", note=note, **meta)
            elif a == "status":
                st = vals.get("status", ("", ""))[1] or _new(cs[0])
                was = vals.get("status", ("", ""))[0]
                word = (f"Task {'done' if task_states.is_done(st) else 'cancelled'}" if task_states.is_closed(st)
                        else "Task reopened" if was and task_states.is_closed(was) else f"Task now {st.lower()}")
                log.add(text=f"{word}: {name}", **meta)
            elif a in _SYNC:
                log.add(text=_SYNC[a] + name, note=note, **meta)
            elif a == "reassign":
                log.add(text=f"Task given to {log.person(_new(cs[0]))}: {name}", **meta)
            elif a == "due":
                new = _new(cs[0])
                log.add(text=f"Task {'due date set to ' + _date(new) if new else 'due date cleared'}: {name}", **meta)
            else:
                log.fields(cs, "Tasks", "task", f"Task “{name}”")


def _report_name(r: dict) -> str:
    due = _date(r.get("deadline"))
    return (_s(r.get("report_type")) or "Report") + (f", due {due}" if due else "")


def _report_rows(log: _Log, rows: list[dict], recs: dict) -> None:
    names = {rid: _report_name(r) for rid, r in recs.items()}
    logged = {_s(c.get("row_id")) for c in rows if c.get("action") in ("add", "add-series")}
    series: dict = {}
    for rid, r in recs.items():
        sid = _s(r.get("series_id"))
        if sid:
            series.setdefault(sid, []).append(r)
        elif rid not in logged and _s(r.get("created_at")):
            log.add(r["created_at"], r.get("created_by"), "report", f"Report added: {names[rid]}")
    for sid, rs in series.items():
        names[sid] = _s(rs[0].get("report_type")) or "Report"
        if sid not in logged and _s(rs[0].get("created_at")):
            log.add(rs[0]["created_at"], rs[0].get("created_by"), "report",
                    f"Reports added: {names[sid]}, {len(rs)} date{'s' if len(rs) != 1 else ''}")
    for grp in _groups(rows):
        c0, a, rid = grp[0], grp[0].get("action"), _s(grp[0].get("row_id"))
        v = {f: n for f, _, n in map(_pair, grp) if f}
        meta = {"ts": c0.get("ts"), "user": c0.get("user"), "kind": "report", "agent": c0.get("source") == "agent"}
        if a == "add":
            names.setdefault(rid, _report_name(v))
            log.add(text=f"Report added: {_report_name(v)}", **meta)
        elif a == "add-series":
            log.add(text=f"Reports added: {v.get('report_type', 'Report')}, {v.get('count', '?')} dates"
                    + (f" ({v['frequency'].lower()})" if v.get("frequency") else ""), **meta)
        elif a == "status":
            st = v.get("status", "") or _new(c0)
            log.add(text=f"Report {'marked done' if st.lower() == 'done' else 'reopened' if st.lower() == 'open' else 'now ' + st}: "
                    f"{names.get(rid, 'Report')}", note=v.get("proof_note", ""), link=v.get("proof_link", ""), **meta)
        elif a == "due":
            log.add(text=f"Report due date set to {_date(_new(c0))}: {names.get(rid, 'Report')}", **meta)
        elif a == "delete":
            log.add(text=f"Report deleted: {names.get(rid) or _s(c0.get('old')) or 'Report'}", **meta)
        elif a == "delete-series":
            log.add(text=f"Reports deleted: {names.get(rid, 'Report')}, {v.get('count', '?')} dates", **meta)
        else:
            log.fields(grp, "Reporting", "report", names.get(rid, "Report"))


def _meeting_rows(log: _Log, rows: list[dict], recs: dict) -> None:
    key = {m.removeprefix("gcal:"): m for m in recs}
    invited = {key.get(_s(c.get("row_id")), "") for c in rows if c.get("action") == "invite"}
    added = set()
    for grp in _groups(rows):
        c, mid = grp[0], key.get(_s(grp[0].get("row_id")).removeprefix("gcal:"), "")
        m, a, (_, _, new) = recs.get(mid) or {}, c.get("action"), _pair(c)
        name = _s(m.get("title")) or "Meeting"
        meta = {"ts": c.get("ts"), "user": c.get("user"), "kind": "meeting", "agent": c.get("source") == "agent"}
        if a == "invite":
            guests = _new(c)     # addresses, cut at 160 characters: never sent, counted when whole
            n = guests.count(",") + 1 if guests and len(guests) < 160 else 0
            log.add(text=f"Calendar invite sent{f' to {n} ' + ('person' if n == 1 else 'people') if n else ''}: "
                    f"{name}, {_date(m.get('scheduled_on'))}", **meta)
        elif a == "save":
            # An add and an edit log alike; the first save in the minute the row was made is the add.
            first = mid not in added and _ts(m.get("created_at")) == _ts(c.get("ts"))
            added.add(mid)
            log.add(text=f"Meeting {'added' if first else 'edited'}: {name}, {_date(new)}", **meta)
        elif a == "status":
            log.add(text=f"Meeting marked {new}: {name}, {_date(m.get('scheduled_on'))}", **meta)
        elif a == "dismiss":
            log.add(text=f"Meeting {'hidden' if new else 'shown again'}: {name}", **meta)
        else:
            log.fields(grp, "Meetings", "meeting", name)
    for mid, m in recs.items():
        if (mid not in added and mid not in invited and _s(m.get("created_at"))
                and _s(m.get("source")) in ("manual", "crm-invite")):
            log.add(m["created_at"], m.get("created_by"), "meeting",
                    f"Meeting added: {_s(m.get('title')) or 'Meeting'}, {_date(m.get('scheduled_on'))}")


def _payout_rows(log: _Log, rows: list[dict], recs: dict) -> None:
    def name(d):
        due = _date(d.get("due_date"))
        return fmt_money(d.get("amount"), _s(d.get("currency")) or log.cur) + (f" due {due}" if due else "")
    logged = {_s(c.get("row_id")) for c in rows if c.get("action") == "create"}
    for did, d in recs.items():
        if did not in logged and _s(d.get("created_at")):
            log.add(d["created_at"], d.get("created_by"), "money", f"Payout added: {name(d)}")
    for grp in _groups(rows):
        c, d = grp[0], recs.get(_s(grp[0].get("row_id"))) or {}
        meta = {"ts": c.get("ts"), "user": c.get("user"), "kind": "money", "agent": c.get("source") == "agent"}
        if c.get("action") == "create":     # its fields are logged as "<grant id>.<field>"
            v = {f.rpartition(".")[2]: n for f, _, n in ((_s(x.get("field")), "", _new(x)) for x in grp)}
            log.add(text=f"Payout added: {name(v)}", note=v.get("note", ""), **meta)
        elif c.get("action") == "delete":
            log.add(text=f"Payout removed: {name(d)}", **meta)
        else:
            log.fields(grp, "Payouts", "money", f"Payout {name(d)}", cur=_s(d.get("currency")))


def _gift_rows(log: _Log, rows: list[dict]) -> None:
    for c in rows:
        d = webdb.one("donations", "donation_id", c.get("row_id")) or {}
        what = f"{fmt_money(d.get('amount'), _s(d.get('currency')))}, {_date(d.get('date'))}" if d else "no longer in the CRM"
        log.add(c.get("ts"), c.get("user"), "money",
                f"Gift {'linked' if _new(c) == log.gid else 'unlinked'}: {what}", agent=c.get("source") == "agent")


def _comms_rows(log: _Log, rows: list[dict], recs: dict) -> None:
    for grp in _groups(rows):
        c, e = grp[0], recs.get(_s(grp[0].get("row_id"))) or {}
        name = _s(e.get("title")) or "Comms item"
        if c.get("action") == "add":
            log.add(c.get("ts"), c.get("user"), "comms", f"Comms item added: {name}", agent=c.get("source") == "agent")
        else:
            log.fields(grp, "CommsEngagements", "comms", f"Comms “{name}”")


def _flag(code: str) -> str:
    """What a flag means, in its rule's own words; a code no rule has any more is shown as it is."""
    try:
        return (flag_engine.rule(code).title or code).rstrip(".")
    except KeyError:
        return code


def _switch_offs(log: _Log) -> None:
    import server
    acct = next((a for a in server._rows("accounts") if _s(a.get("account_name")) == _s(log.g.get("account"))), None)
    rows = flag_suppressions.history(log.gid)
    if acct:
        rows += flag_suppressions.account_rows(acct.get("account_id"), live_only=False)
    for r in rows:
        code, item = _s(r.get("flag_code")), _s(r.get("item"))
        not_needed = r.get("kind") == flag_suppressions.NOT_NEEDED
        what = DOC_LABEL[item] + ("" if not_needed else " link missing") if item in DOC_LABEL else _flag(code)
        whole = "" if _s(r.get("grant_id")) else " (for the whole account)"
        until = f", until {_date(r.get('until'))}" if _s(r.get("until")) else ""
        head = "Marked not needed" if not_needed else "Flag switched off"
        log.add(r.get("set_at"), r.get("set_by"), "flag", f"{head}{whole}: {what}{until}", note=r.get("note"))
        # "Replaced" is the bookkeeping of a new switch-off, which has a line of its own.
        if _s(r.get("lifted_at")) and _s(r.get("lift_note")) != "Replaced":
            log.add(r["lifted_at"], r.get("lifted_by"), "flag", f"Flag back on{whole}: {what}", note=r.get("lift_note"))


def getGrantLog(user, grant_id):
    """What has happened on one grant, newest first (see the module docstring)."""
    g = webdb.one("grants", "grant_id", _s(grant_id))
    if not g:
        raise UserError("Grant not found")
    log = _Log(g)
    recs, rows = _rows(log)
    of: dict = {}
    for c in rows:
        of.setdefault(c.get("table_name"), []).append(c)
    _grant_rows(log, of.get("grants", []))
    _task_rows(log, of.get("tasks", []), recs["tasks"])
    _report_rows(log, of.get("reporting_timelines", []), recs["reporting_timelines"])
    _meeting_rows(log, of.get("grant_meetings", []), recs["grant_meetings"])
    _payout_rows(log, of.get("grant_disbursements", []), recs["grant_disbursements"])
    _gift_rows(log, of.get("donations", []))
    _comms_rows(log, of.get("comms_engagements", []), recs["comms_engagements"])
    _switch_offs(log)
    # Stable, so two events of one minute keep the order they were logged in; then newest first.
    events = sorted(log.events, key=lambda e: e["ts"])[::-1]
    return {"events": events[:LIMIT], "total": len(events)}
