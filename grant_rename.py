"""Renaming a grant, with the tasks that name it (Dec 2026).

WHY. A task finds its grant by name and account (flag_tasks.tasks_of), as the Tasks form stores it.
The connector carried a grant's tasks to its new name; editing the name on the grant page, and
saveRecord, changed `grants.grant_name` alone, so every task that named the grant dropped off it.
The rule now lives here once, and every write of a grant's name goes through it:
    setInlineField  -> inline_log.write -> save()
    saveRecord      -> check() before anything is written, then save()
    agentPatch      -> plan() for its preview, then apply() and log() in its own transaction

WHICH TASKS GO ALONG
  - every task tasks_of finds by the old name. A task that holds the grant's id needs nothing.
  - a task with that name and no account, when no other grant anywhere has the name (else it is not
    provably this grant's).

TWO GRANTS OF ONE NAME ON ONE ACCOUNT. This is routine: startRenewal gives a renewal the name of the
grant it renews. Both grants then show the same tasks, and nothing on a task says whose it is.
  - Renaming one of them leaves the tasks with the grant that keeps the name, and says how many
    stayed. Nothing drops out of sight, and no task moves on a guess. An archived namesake does not
    count: tasks left with it would be lost.
  - Renaming a grant TO a name another live grant on its account has is refused when either has tasks:
    they would mix, and no later rename could separate them.
"""
from __future__ import annotations

import flag_tasks
import webdb
from apierrors import UserError

CASCADE = "rename-cascade"      # the change-log action on every task carried along


def _s(v) -> str:
    return str(v if v is not None else "").strip()


def _by_name(g: dict) -> list[dict]:
    """The grant's tasks that name it, leaving out those that hold its id."""
    return [t for t in flag_tasks.tasks_of(g) if _s(t.get("grant")) != _s(g.get("grant_id"))]


def plan(g: dict, fields: dict) -> dict | None:
    """What saving `fields` on grant row `g` does to the tasks that name it: {old, new, tasks (rows to
    carry), left (how many stay with a namesake)}. None when the name does not change. Writes nothing;
    raises UserError for a name the grant cannot take."""
    old, new = _s(g.get("grant_name")), _s(fields.get("grant_name", g.get("grant_name")))
    if old == new:
        return None
    if not new:
        raise UserError("A grant needs a name: its tasks find it by that name.")
    acct = _s(g.get("account"))
    others = [x for x in webdb.rows("grants") if x.get("grant_id") != g.get("grant_id")]

    def namesakes(name, account):
        return [x for x in others if _s(x.get("grant_name")) == name and _s(x.get("account")) == account
                and not _s(x.get("archived"))]

    mine, left = _by_name(g), 0
    if namesakes(old, acct):
        mine, left = [], len(mine)
    elif old and acct and not any(_s(x.get("grant_name")) == old for x in others):
        mine += [t for t in webdb.rows("tasks") if _s(t.get("grant")) == old and not _s(t.get("account"))]
    on = _s(fields.get("account", acct))        # the account the grant is on after this save
    taken = namesakes(new, on)
    if taken and (mine or _by_name(taken[0])):
        raise UserError(f"{on or 'This account'} already has a grant called “{new}”, so their tasks would mix. "
                        "Pick a name that tells the two apart.")
    return {"old": old, "new": new, "account": acct, "tasks": mine, "left": left}


def check(g: dict, name: str) -> None:
    """Refuse a name the grant cannot take, before a caller writes anything else."""
    plan(g, {"grant_name": name})


def apply(c, p: dict) -> None:
    """Carry the plan's tasks, in the caller's transaction."""
    c.executemany('UPDATE tasks SET "grant" = ? WHERE task_id = ?', [(p["new"], t["task_id"]) for t in p["tasks"]])


def log(p: dict, user: str) -> None:
    """After the commit: one row per task carried, with the name it had."""
    for t in p["tasks"]:
        webdb.log_change("tasks", t["task_id"], CASCADE, user,
                         [{"field": "grant", "old": t["grant"], "new": p["new"]}])


def told(p: dict | None) -> dict:
    """What a caller hands back: {} when nothing was renamed, else the counts, and a note for the
    person when tasks stayed behind."""
    if not p:
        return {}
    n, out = p["left"], {"tasks_carried": len(p["tasks"])}
    if n:
        out.update(tasks_left=n, note=f"{n} task{'s stay' if n > 1 else ' stays'} with the other grant called "
                                      f"“{p['old']}” on {p['account'] or 'no account'}. To move one here, "
                                      "edit the task and pick this grant.")
    return out


def save(grant_id: str, fields: dict, user: str) -> dict:
    """Write `fields` on one grant and carry its tasks if they rename it, in one transaction. Logs the
    tasks; the caller logs the grant's own change. Returns told()."""
    with webdb._conn() as c:
        c.execute("BEGIN IMMEDIATE")            # plan and write under one lock
        g = webdb.one("grants", "grant_id", grant_id)
        if not g:
            raise UserError("This grant no longer exists. Reload the page.")
        p = plan(g, fields)
        sets = ", ".join(f'"{k}" = ?' for k in fields)
        c.execute(f"UPDATE grants SET {sets} WHERE grant_id = ?", [*fields.values(), grant_id])
        if p:
            apply(c, p)
    if p:
        log(p, user)
    return told(p)
