"""CRM tasks → Google Tasks. Each opted-in user's open CRM tasks (the `tasks` table, assignee =
them) appear in a task list called "Avanti CRM" in their own Google Tasks, so they show on the
phone, in the Gmail and Calendar side panel, and in Google's reminders. One direction carries
everything (CRM → Google); one thing comes back: ticking a task off in Google marks it Done in
the CRM.

WORKED EXAMPLE. Ravi has CRM task T-91 "Send Q2 report to Example Foundation", account Example Foundation,
deadline 2026-11-20, assignee TM-609183ea (him). At the next quarter-hour the job finds his token
(tokens/token_ravi.json, which carries the tasks scope), finds or creates his "Avanti CRM"
list, and inserts a Google task: title "Send Q2 report to Example Foundation", due 20 Nov, notes
"Account: Example Foundation", then the CRM's notes, then a link to the account page. The row
google_task_links(owner=ravi@…, task_id=T-91, gtask_id=…, state=open, pushed_hash=…) records it.
- He changes the deadline in the CRM to 25 Nov: the hash of what we would send changes, so the
  next run patches the Google task's due date. Nothing changed → no API write at all.
- He ticks it off on his phone: the next run sees the Google task completed while our link says
  open, sets T-91 to Done in the CRM (edit log: "Done (ticked in Google Tasks)"), and marks the
  link completed.
- Or he marks it Done in the CRM: the Google task is ticked off. Reopened in the CRM: unticked.
- The task is deleted in the CRM or reassigned to Asha: the Google task is deleted from his
  list (link state removed). If Asha is opted in, she gets her own copy.
- He deletes the Google task by hand while the CRM task is still open: it is created again. The
  CRM is the list of record; close a task by ticking it, not by deleting it.

WHO. Only the team members in org config `gtasks_users` (a list of emails; env AVANTI_GTASKS_USERS
overrides: comma-separated emails),
and only once they have re-connected Google with the Tasks permission. A member whose token lacks
the scope is skipped and their status says so. Opt-in, because one member has ~2,000 undated open
tasks that nobody wants on a phone.

WHEN. vm/cron/tasks/google_tasks_sync.sh every 15 minutes, and the "Sync to Google Tasks" button
on the Tasks page (syncMyGoogleTasks), which runs the same code for the caller only. A per-owner
file lock stops the two from running together for one person (they would both insert).

WHERE IT WRITES. Google only from the live VM (AVANTI_ENV=production, and never under pytest).
Staging, local runs and tests compute the same plan and write nothing — to Google or to the CRM —
because staging's DB is a copy: its link table would not know about prod's Google tasks and would
create every one again in the user's real list.

This module does not import server: the cron runs it every 15 minutes, and importing server
re-runs every startup migration. The two rules it borrows (the token slug, a member's emails) are
copied below and pinned to server's by tests/test_google_tasks_sync.py.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sys
import traceback
from urllib.parse import quote

import apierrors
import task_states
import org_config
import webdb

SCOPE = "https://www.googleapis.com/auth/tasks"
LIST_TITLE = "Avanti CRM"
BASE_URL = os.environ.get("AVANTI_WEB_BASE_URL", "https://crm.avantifellows.org")
MAX_WRITES = 300   # Google writes per owner per run; a bigger first push finishes on later runs

STATE_DDL = ("CREATE TABLE IF NOT EXISTS google_tasks_state ("
             "owner TEXT PRIMARY KEY, tasklist_id TEXT, last_run_at TEXT, last_ok_at TEXT, "
             "status TEXT, error TEXT, counts TEXT)")
# One row per (owner, CRM task) ever pushed. state: open | completed | removed. Rows are upserted,
# never deleted, so a reopened or reassigned-back task reuses its history.
LINKS_DDL = ("CREATE TABLE IF NOT EXISTS google_task_links ("
             "owner TEXT, task_id TEXT, gtask_id TEXT, tasklist_id TEXT, pushed_hash TEXT, "
             "state TEXT, synced_at TEXT, PRIMARY KEY (owner, task_id))")


# ---------- who ----------

def users() -> set[str]:
    raw = os.environ.get("AVANTI_GTASKS_USERS")
    if raw is None:
        return {e.strip().lower() for e in org_config.get("gtasks_users", [])}
    return {e.strip().lower() for e in raw.split(",") if e.strip()}


def _emails_of(m: dict) -> set[str]:
    """Same rule as server._emails_of: primary email + other_emails, lowercased."""
    out = set()
    for raw in (m.get("email", ""), m.get("other_emails", "")):
        for tok in re.split(r"[,\s]+", str(raw or "")):
            if tok.strip():
                out.add(tok.strip().lower())
    return out


def member_for(email: str) -> dict:
    e = (email or "").strip().lower()
    return next((m for m in webdb.rows("team") if e and e in _emails_of(m)), {})


def token_slug(email: str) -> str:
    """Same rule as server._token_slug (the token_<slug>.json key)."""
    primary = os.environ.get("AVANTI_ALLOWED_DOMAINS",
                             os.environ.get("AVANTI_ALLOWED_DOMAIN", "avantifellows.org")).split(",")[0]
    local, _, dom = (email or "").lower().partition("@")
    slug = local.replace(".", "_")
    if dom and dom != primary.strip().lower():
        slug += "_" + dom.split(".")[0]
    return slug


def has_scope(token_path: str) -> bool:
    try:
        return SCOPE in (json.load(open(token_path)).get("scopes") or [])
    except (OSError, ValueError):
        return False


def token_for(m: dict) -> str | None:
    """The stored token, for any of this member's emails, that grants the tasks scope."""
    import email_common
    slugs = {token_slug(e) for e in _emails_of(m)}
    return next((p for p, s in email_common.discover_user_tokens("token")
                 if s in slugs and has_scope(p)), None)


# ---------- what we send ----------

def is_done(t: dict) -> bool:
    return (t.get("status") or "").strip().lower() == "done"


def assigned_to(t: dict, m: dict) -> bool:
    keys = {str(m.get(k) or "").strip().lower() for k in ("team_id", "initials", "name")} - {""}
    return any(a.strip().lower() in keys for a in str(t.get("assignee") or "").split(","))


def body(t: dict, account_ids: dict) -> dict:
    title = (t.get("title") or "").strip() or "(untitled CRM task)"
    acct = (t.get("account") or "").strip()
    if acct and acct.lower() not in title.lower():
        title = f"{title} · {acct}"
    ctx = " · ".join(f"{k}: {v}" for k, v in (("Account", acct), ("Grant", (t.get("grant") or "").strip()),
                                                ("Contact", (t.get("contact") or "").strip())) if v)
    aid = account_ids.get(acct, "")
    link = f"{BASE_URL}/#donor/{quote(aid)}" if aid else f"{BASE_URL}/#needs"
    notes = "\n\n".join(x for x in (ctx, (t.get("notes") or "").strip(),
                                    f"Open in the CRM: {link}", f"CRM task {t.get('task_id')}") if x)
    dl = str(t.get("deadline") or "").strip()[:10]
    due = f"{dl}T00:00:00.000Z" if re.fullmatch(r"\d{4}-\d{2}-\d{2}", dl) else None
    return {"title": title[:1000], "notes": notes[:8000], "due": due}


def _hash(b: dict) -> str:
    return hashlib.sha1(json.dumps(b, sort_keys=True).encode()).hexdigest()


# ---------- state ----------

def _ensure() -> None:
    with webdb._conn() as c:
        c.execute(STATE_DDL)
        c.execute(LINKS_DDL)


def state(owner: str) -> dict:
    _ensure()
    with webdb._conn() as c:
        r = c.execute("SELECT * FROM google_tasks_state WHERE owner=?", (owner,)).fetchone()
    return dict(r) if r else {}


def _set_state(owner: str, **cols) -> None:
    names = sorted(cols)
    with webdb._conn() as c:
        c.execute(f"INSERT INTO google_tasks_state(owner, {', '.join(names)}) VALUES(?{', ?' * len(names)}) "
                  f"ON CONFLICT(owner) DO UPDATE SET {', '.join(f'{n}=excluded.{n}' for n in names)}",
                  (owner, *[cols[n] for n in names]))


def _links(owner: str) -> dict:
    with webdb._conn() as c:
        return {r["task_id"]: dict(r) for r in
                c.execute("SELECT * FROM google_task_links WHERE owner=?", (owner,)).fetchall()}


def _link(owner, task_id, gtask_id, list_id, h, st) -> None:
    with webdb._conn() as c:
        c.execute("INSERT INTO google_task_links(owner, task_id, gtask_id, tasklist_id, pushed_hash, state, "
                  "synced_at) VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner, task_id) DO UPDATE SET "
                  "gtask_id=excluded.gtask_id, tasklist_id=excluded.tasklist_id, "
                  "pushed_hash=excluded.pushed_hash, state=excluded.state, synced_at=excluded.synced_at",
                  (owner, task_id, gtask_id, list_id, h, st, webdb.now_iso()))


@contextlib.contextmanager
def _owner_lock(owner: str):
    with open(f"/tmp/avanti-gtasks-{token_slug(owner)}.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise apierrors.UserError("A Google Tasks sync is already running for you — try again in a minute")
        yield


# ---------- Google ----------

def _prod() -> bool:
    return (os.environ.get("AVANTI_ENV", "").strip().lower() in ("production", "prod")
            and not os.environ.get("PYTEST_CURRENT_TEST"))


def service(token_path: str):
    import email_common
    from googleapiclient.discovery import build
    return build("tasks", "v1", credentials=email_common.load_user_credentials(token_path),
                 cache_discovery=False)


def _find_list(svc, known_id: str) -> str | None:
    page = None
    while True:
        r = svc.tasklists().list(maxResults=100, pageToken=page).execute()
        items = r.get("items") or []
        hit = next((x["id"] for x in items if x["id"] == known_id), None) or \
            next((x["id"] for x in items if x.get("title") == LIST_TITLE), None)
        if hit:
            return hit
        page = r.get("nextPageToken")
        if not page:
            return None


def _remote(svc, list_id: str) -> dict:
    out, page = {}, None
    while True:
        r = svc.tasks().list(tasklist=list_id, maxResults=100, showCompleted=True, showHidden=True,
                             pageToken=page).execute()
        out.update({g["id"]: g for g in r.get("items") or []})
        page = r.get("nextPageToken")
        if not page:
            return out


# ---------- the sync ----------

def sync_member(svc, m: dict, live: bool) -> dict:
    """Bring one member's "Avanti CRM" list in line with their open CRM tasks, after taking back
    any Google tick-offs. live=False reads Google and writes nothing anywhere: it returns the counts
    a live run would produce."""
    owner = (m.get("email") or "").strip().lower()
    n = dict.fromkeys(("created", "updated", "completed", "reopened", "removed", "done_in_crm",
                       "unchanged", "deferred"), 0)
    _ensure()
    list_id = _find_list(svc, state(owner).get("tasklist_id") or "")
    if not list_id and live:
        list_id = svc.tasklists().insert(body={"title": LIST_TITLE}).execute()["id"]
    remote = _remote(svc, list_id) if list_id else {}
    links = _links(owner)
    tasks = {t["task_id"]: t for t in webdb.rows("tasks")}
    account_ids = {a.get("account_name"): a.get("account_id") for a in webdb.rows("accounts")}
    writes, done_ids = 0, []

    def write(fn):
        nonlocal writes
        writes += 1
        return fn().execute() if live else {"id": ""}

    # 1. Ticked off in Google → Done in the CRM. Only a link we left open counts: a completed one
    #    is our own echo of a CRM Done.
    for tid, ln in links.items():
        g = remote.get(ln["gtask_id"])
        if ln["state"] != "open" or not g or g.get("status") != "completed":
            continue
        t = tasks.get(tid)
        if t and task_states.is_open(t.get("status")):   # a CRM cancel is not undone by a tick
            n["done_in_crm"] += 1
            done_ids.append(tid)
            if live:
                tok = webdb.CHANGE_SOURCE.set("google-tasks")
                try:
                    webdb.update_fields("tasks", "task_id", tid, {"status": "Done"})
                    webdb.log("tasks", tid, "status", "Done (ticked in Google Tasks)", owner)
                finally:
                    webdb.CHANGE_SOURCE.reset(tok)
            t["status"] = "Done"
        if live:
            _link(owner, tid, ln["gtask_id"], list_id, ln["pushed_hash"], "completed")
        ln["state"] = "completed"

    # 2. Every open task of theirs: create, reopen, update, or leave alone.
    mine = [t for t in tasks.values() if assigned_to(t, m) and task_states.is_open(t.get("status"))]
    for t in sorted(mine, key=lambda t: (not t.get("deadline"), str(t.get("deadline")), t["task_id"])):
        if writes >= MAX_WRITES:
            n["deferred"] += 1
            continue
        b = body(t, account_ids)
        h, tid = _hash(b), t["task_id"]
        ln = links.get(tid)
        g = remote.get(ln["gtask_id"]) if ln else None
        if not ln or ln["state"] == "removed" or not g:
            new = write(lambda: svc.tasks().insert(tasklist=list_id, body={k: v for k, v in b.items() if v is not None}))
            n["created"] += 1
            if live:
                _link(owner, tid, new["id"], list_id, h, "open")
        elif ln["state"] == "completed" or g.get("status") == "completed":
            write(lambda: svc.tasks().patch(tasklist=list_id, task=g["id"],
                                            body=dict(b, status="needsAction", completed=None)))
            n["reopened"] += 1
            if live:
                _link(owner, tid, g["id"], list_id, h, "open")
        elif ln["pushed_hash"] != h:
            write(lambda: svc.tasks().patch(tasklist=list_id, task=g["id"], body=b))
            n["updated"] += 1
            if live:
                _link(owner, tid, g["id"], list_id, h, "open")
        else:
            n["unchanged"] += 1

    # 3. Linked tasks that are no longer open and theirs: tick off if Done, else (Cancelled,
    #    reassigned, deleted) delete.
    mine_ids = {t["task_id"] for t in mine}
    for tid, ln in links.items():
        if tid in mine_ids or ln["state"] == "removed" or writes >= MAX_WRITES:
            continue
        t, g = tasks.get(tid), remote.get(ln["gtask_id"])
        if t and is_done(t) and assigned_to(t, m):
            if ln["state"] == "open":
                if g and g.get("status") != "completed":
                    write(lambda: svc.tasks().patch(tasklist=list_id, task=g["id"], body={"status": "completed"}))
                n["completed"] += 1
                if live:
                    _link(owner, tid, ln["gtask_id"], list_id, ln["pushed_hash"], "completed")
            continue
        if g:
            write(lambda: svc.tasks().delete(tasklist=list_id, task=g["id"]))
        n["removed"] += 1
        if live:
            _link(owner, tid, ln["gtask_id"], list_id, ln["pushed_hash"], "removed")

    if live:
        _set_state(owner, tasklist_id=list_id, last_ok_at=webdb.now_iso(), status="ok", error="",
                   counts=json.dumps(n))
    return dict(n, done_ids=done_ids)


def run_one(m: dict, live: bool | None = None) -> dict:
    """Sync one member end to end (token, lock, state). Raises UserError when they can't be synced."""
    owner = (m.get("email") or "").strip().lower()
    live = _prod() if live is None else live
    path = token_for(m)
    if not path:
        raise apierrors.UserError("Google Tasks isn't connected — reconnect Google (top-right → Connect) "
                                  "and tick the Tasks permission")
    with _owner_lock(owner):
        if live:
            _ensure()
            _set_state(owner, last_run_at=webdb.now_iso())
        try:
            return dict(sync_member(service(path), m, live), live=live)
        except Exception as e:
            if live:
                _set_state(owner, status="error", error=f"{type(e).__name__}: {e}"[:500])
            raise


def sync_all() -> int:
    """Every opted-in member. One member's failure is logged with its traceback and recorded in
    google_tasks_state; the rest still run, and the exit code is 1 so the cron status shows it."""
    webdb.ensure_schema()
    if webdb.config_get("google_tasks_disabled") == "1":
        print("[google_tasks] disabled (app_config google_tasks_disabled=1)")
        return 0
    failed = 0
    for email in sorted(users()):
        m = member_for(email)
        if not m:
            failed += 1
            print(f"[google_tasks] {email}: no team member with this email", file=sys.stderr)
            continue
        try:
            print(f"[google_tasks] {email}: {run_one(m)}", flush=True)
        except apierrors.UserError as e:
            print(f"[google_tasks] {email}: skipped — {e}", flush=True)   # not connected yet: not a failure
        except Exception:  # noqa: BLE001 — recorded per member, loudly, then the run goes on
            failed += 1
            print(f"[google_tasks] {email}: FAILED", file=sys.stderr, flush=True)
            traceback.print_exc()
    return 1 if failed else 0


# ---------- RPCs (the Tasks page) ----------

def googleTasksStatus(user):
    """Whether the caller is opted in and connected, and how the last sync went."""
    m = member_for(user)
    enabled = bool(m) and bool(_emails_of(m) & users())
    if not enabled:
        return {"enabled": False}
    st = state((m.get("email") or "").lower())
    return {"enabled": True, "connected": bool(token_for(m)), "last_ok_at": st.get("last_ok_at") or "",
            "status": st.get("status") or "", "error": st.get("error") or "",
            "counts": json.loads(st.get("counts") or "{}")}


def syncMyGoogleTasks(user):
    """The Tasks page's "Sync to Google Tasks" button: run the sync now, for the caller only."""
    m = member_for(user)
    if not m or not (_emails_of(m) & users()):
        raise apierrors.UserError("Google Tasks sync isn't switched on for you yet — ask an admin")
    return run_one(m)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="sync every opted-in member (the cron)")
    dry = sub.add_parser("dry-run", help="print what a sync for one member would do (writes nothing)")
    dry.add_argument("--owner", required=True)
    a = ap.parse_args()
    if a.cmd == "sync":
        sys.exit(sync_all())
    print(run_one(member_for(a.owner), live=False))
