"""A task for the FR POC when a grant's renewal falls due (Akshay, 22 Dec 2026).

A renewal falls due grant_renewals.RENEW_WINDOW_DAYS (180) before the grant's end date. That day the
grant joins Giving's Renewals list, and the nightly step here gives its account's FR POC a task.

WHICH GRANTS. Exactly the ones on that list at Renewal required, this year's and next year's
(giving_stages.grant_stages through getPipeline), so the list and the tasks cannot disagree. No task is made when:
  * the grant has had its renewal task: an open one is enough, and one a person closed stays closed;
  * an open task on the grant, or on its account with no grant named, already says "renew";
  * someone switched the Renewal not started flag off for it (flag_suppressions).

THE TASK is an ordinary `tasks` row carrying the flag's code (flag_tasks.py), as "+ Task" on the flag
makes. Owner: the account's FR POC, else the org default (task_owner). Due: the grant's end date, or
MIN_DAYS from now when that is sooner or has passed. Its notes hold the grant id, because a renewal
grant copies the old grant's name and tasks name their grant by name.

CLOSING IT. settle() reads the Renewal field: a renewal grant created or linked closes the task as
Done, No renewal needed cancels it, an end date moved out of the window cancels it, and setting the
field back to Renewal required reopens what settle closed. It runs when the field is set
(grant_renewals.setRenewalStatus) and each night, for links made elsewhere.

    python -m renewal_tasks --dry-run     # what tonight's step would do; writes nothing
"""
from __future__ import annotations

import datetime as _dt
import sys

import flag_suppressions
import flag_tasks
import giving_stages
import grant_renewals
import task_states
import webdb

CODE = "REN-NOTSTARTED"
USER = "renewals"            # created_by on the tasks made here
MIN_DAYS = 14


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _open(t: dict) -> bool:
    return task_states.is_open(t.get("status"))


def due_grants() -> dict:
    """{grant id: its Renewals-list row} for those still at Renewal required, over the current year's
    list and next year's. One whose renewal has started is on the list too, but needs no task."""
    import server
    out = {}
    for back in (0, -1):
        for ent in ("AF India", "AF USA"):
            for r in (server.getPipeline("system", back).get(ent) or {}).get("renewals", []):
                if r["state"] == grant_renewals.NOT_STARTED:
                    out[r["grant_id"]] = r
    return out


def tasks_for(g: dict) -> list[dict]:
    """This grant's renewal tasks. One made here names the grant id; one made with "+ Task" does not,
    so it counts while open or when it was made inside this grant's window."""
    gid, end = _s(g.get("grant_id")), grant_renewals._date(g.get("end_date"))
    since = (end - _dt.timedelta(days=grant_renewals.RENEW_WINDOW_DAYS)).isoformat() if end else ""
    out = []
    for t in flag_tasks.tasks_of(g):
        if _s(t.get("flag_code")) != CODE:
            continue
        if _s(t.get("created_by")) == USER:
            if f"Grant {gid}." in _s(t.get("notes")):
                out.append(t)
        elif _open(t) or _s(t.get("created_at")) >= since:
            out.append(t)
    return out


def _covered(g: dict, tasks: list) -> bool:
    """An open task already asks for this renewal, in words."""
    mine = {t["task_id"] for t in flag_tasks.tasks_of(g)}
    return any(_open(t) and "renew" in _s(t.get("title")).lower() and
               (t["task_id"] in mine or (not _s(t.get("grant")) and _s(t.get("account")) == _s(g.get("account"))))
               for t in tasks)


def _day(d: _dt.date) -> str:
    return f"{d.day} {d:%b %Y}"


def create(dry_run: bool = False, today: _dt.date | None = None) -> dict:
    """Make the missing tasks. {made: [...], had, covered, off, no_owner: [grant ids]}"""
    import server
    import task_owner
    today = today or _dt.date.today()
    grants = {g["grant_id"]: g for g in webdb.rows("grants")}
    snap, tasks = flag_suppressions.snapshot(), webdb.rows("tasks")
    out = {"made": [], "had": 0, "covered": 0, "off": 0, "no_owner": []}
    for gid in due_grants():
        g = grants[gid]
        if tasks_for(g):
            out["had"] += 1
            continue
        if _covered(g, tasks):
            out["covered"] += 1
            continue
        if flag_suppressions.apply([{"code": CODE, "item": ""}], g, snap)[0].get("switched_off"):
            out["off"] += 1
            continue
        owner = task_owner.resolve(server._grant_fr_poc(g))
        if not owner:
            out["no_owner"].append(gid)
            continue
        end = grant_renewals._date(g.get("end_date"))
        name = _s(g.get("grant_name")) or gid
        row = {"grant_id": gid, "account": _s(g.get("account")), "title": f"Renew {name}: ends {_day(end)}",
               "assignee": owner, "deadline": max(end, today + _dt.timedelta(days=MIN_DAYS)).isoformat()}
        out["made"].append(row)
        if dry_run:
            continue
        res = server.saveRecord(USER, {"table": "Tasks", "values": {
            "title": row["title"], "account": row["account"], "grant": name, "contact": "", "assignee": owner,
            "deadline": row["deadline"], "status": "Open",
            "notes": f"The renewal is due. On the grant's page, set Renewal to the grant that renews it (create or "
                     f"link it), or to No renewal needed: either closes this task. Grant {gid}."}})
        tid = _s((res or {}).get("id"))
        if not tid:
            raise RuntimeError(f"saveRecord made no renewal task for {gid}: {res!r}")
        webdb.update_fields("tasks", "task_id", tid, {"flag_code": CODE, "flag_item": ""})
        webdb.log_change("tasks", tid, "flag-link", USER, [{"field": "flag_code", "old": "", "new": CODE}])
    return out


def _verdict(g: dict, renewals: dict, today: _dt.date) -> dict | None:
    """The close this grant's Renewal field calls for, or None while its renewal is still due."""
    st = giving_stages._state(g, renewals)
    if st == grant_renewals.STARTED:
        r = renewals[g["grant_id"]]
        return {"status": "Done", "close_note": f"Renewal grant created: {r.get('grant_name') or r['grant_id']}"}
    if st == grant_renewals.NOT_RENEWING:
        return {"status": "Cancelled", "close_note": "No renewal needed"}
    end = grant_renewals._date(g.get("end_date"))
    if end and not grant_renewals.in_window(end, today):
        return {"status": "Cancelled", "close_note": f"The grant now ends {_day(end)}: not due yet"}
    return None


def settle(grant_id: str = "", dry_run: bool = False, today: _dt.date | None = None) -> list[dict]:
    """Bring renewal tasks in line with the Renewal field, for one grant or all. A task a person
    closed is never reopened."""
    today = today or _dt.date.today()
    grants = [g for g in webdb.rows("grants") if grant_renewals._live(g)]
    renewals, out = grant_renewals.renewals_by_id(grants), []
    for g in grants:
        if (grant_id and g["grant_id"] != grant_id) or not grant_renewals.won(g.get("status")):
            continue
        for t in tasks_for(g):
            v = _verdict(g, renewals, today)
            if v and _open(t):
                action, f = "close", {**v, "closed_by": flag_tasks.SYNC_USER, "closed_at": webdb.now_iso()}
            elif not v and not _open(t) and _s(t.get("closed_by")) == flag_tasks.SYNC_USER:
                action, f = "reopen", {"status": "Open", "close_note": "", "closed_by": "", "closed_at": ""}
            else:
                continue
            out.append({"task_id": t["task_id"], "grant_id": g["grant_id"], "action": action, "fields": f})
            if not dry_run:
                flag_tasks._write(t["task_id"], f, flag_tasks.SYNC_USER, "flag-sync-" + action, t)
    return out


def run(dry_run: bool = False) -> dict:
    """The nightly step (`housekeeping step renewal_tasks`)."""
    settled, made = settle(dry_run=dry_run), create(dry_run=dry_run)
    return {"made": len(made["made"]), "settled": len(settled), "had": made["had"], "covered": made["covered"],
            "off": made["off"], "no_owner": made["no_owner"]}


def main(argv: list[str]) -> int:
    if argv != ["--dry-run"]:
        print("usage: python -m renewal_tasks --dry-run", file=sys.stderr)
        return 2
    for a in settle(dry_run=True):
        print(f"{a['action']}\t{a['grant_id']}\t{a['task_id']}\t{a['fields'].get('close_note', '')}")
    c = create(dry_run=True)
    for r in c["made"]:
        print(f"make\t{r['grant_id']}\t{r['account']}\t{r['title']}\t{r['assignee']}\t{r['deadline']}")
    print({k: v if k != "made" else len(v) for k, v in c.items()}, file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
