"""A relationship concern, as a task the team can close.

WHY. Each account's AI summary (summaries.py) carries a concern: its most serious flagged open
item (funder unhappy, money at risk, delivery short, a promise overdue, a tranche blocked).
Giving shows it as the **Donor:** flag and the Tasks page as a **Concern** task owned by the
account's FR POC. Before Dec 2026 the concern came from a separate nightly read (concerns.py,
table `account_concerns`); that layer is retired, and this module now reads the summaries.

Closing the task does two things:

  * resolves the flagged open item on the summary (the card's "resolved" click), so the AI
    cannot reopen it and the concern moves to the next flagged item, if any;
  * writes a row to `concern_resolutions`. The read-time gate (`live`) hides an account's
    concern while the item it rests on was last seen on or before the latest close. That is
    what carries the closes made against the OLD concerns over to the summaries: a corporate
    donor's flag, closed on 20 Nov, stays closed unless a later message raises it again.
"""
from __future__ import annotations

import json
import uuid
from datetime import date

import webdb

TABLE = "concern_resolutions"
PREFIX = "CONCERN-"
LEVELS = ("red", "amber")


def _resolved_on() -> dict[str, str]:
    """{account_id: date (YYYY-MM-DD) of the latest close}."""
    out: dict[str, str] = {}
    for r in webdb.rows(TABLE):
        aid = (r.get("account_id") or "").strip()
        d = (r.get("resolved_at") or "")[:10]
        if aid and d > out.get(aid, ""):
            out[aid] = d
    return out


def is_resolved(concern: dict, resolved_on: str) -> bool:
    """A verdict is covered by a close when the latest message it rests on is no newer than
    the close. A blank `as_of` rests on nothing dated, so any close covers it."""
    if not resolved_on:
        return False
    as_of = (concern.get("as_of") or "")[:10]
    return not as_of or as_of <= resolved_on


def live() -> dict[str, dict]:
    """{account_id: concern} for every red/amber summary concern the team has not closed or
    dismissed. The one definition Giving (compliance.health_context) and the Tasks lane share."""
    import summaries
    closed, today, out = _resolved_on(), date.today().isoformat(), {}
    for r in webdb.rows("summaries"):
        if r.get("kind") != "account" or not r.get("body"):
            continue
        try:
            ov = json.loads(r.get("human_overrides") or "{}")
        except ValueError:
            ov = {}
        body = summaries.apply_overrides(json.loads(r["body"]), ov, today)
        c = body.get("concern") or {}
        if c.get("level") not in LEVELS or c.get("dismissed_until"):
            continue
        item = next((i for i in body.get("open_items", []) if i.get("id") == c.get("item")), {})
        aid = r["entity_id"]
        row = {"account_id": aid, "level": c["level"], "kind": c.get("kind", ""),
               "about": c.get("about", ""), "headline": c.get("headline", ""), "why": c.get("why", ""),
               "item": c.get("item", ""), "as_of": _date(item.get("last_seen") or item.get("since"))}
        if not is_resolved(row, closed.get(aid, "")):
            out[aid] = row
    return out


def _date(v) -> str:
    v = str(v or "")[:10]
    return v if len(v) == 10 and v[4] == "-" else ""


def todo_items(id2name: dict, id2poc: dict, make_item) -> list[dict]:
    """getTodos lane: one task per live concern. `make_item` is server._todo_item."""
    items = []
    for aid, c in live().items():
        why = (c.get("why") or "").strip()
        items.append(make_item(
            "concern", task_id=PREFIX + aid, account_id=aid,
            account_name=id2name.get(aid) or c.get("account_name") or "",
            owner=id2poc.get(aid, ""),
            text="Donor concern: " + ((c.get("headline") or "").strip() or "needs attention"),
            evidence=why + (f" (AI read, as of {c['as_of']})" if c.get("as_of") else ""),
            source="concern", status="open", level=c.get("level") or ""))
    return items


def resolveConcern(user, taskId):
    """Mark an account's current concern handled. Records what was closed (headline, why,
    as_of) so the nightly read can be told about it, and the change log names who did it."""
    aid = str(taskId or "").strip()
    aid = aid[len(PREFIX):] if aid.startswith(PREFIX) else aid
    c = live().get(aid)
    if not c:
        return {"error": "That concern is already closed or no longer raised — refresh the page."}
    if c.get("item"):                  # the card shows it resolved too, and the AI cannot reopen it
        import summaries
        summaries.setSummaryOverride(user, "account", aid, "resolve", item_id=c["item"])
    now = webdb.now_iso()
    rid = "CR-" + uuid.uuid4().hex[:8]
    webdb.insert(TABLE, {"resolution_id": rid, "account_id": aid,
                         "headline": c.get("headline") or "", "why": c.get("why") or "",
                         "as_of": c.get("as_of") or "", "level": c.get("level") or "",
                         "resolved_by": user or "", "resolved_at": now})
    webdb.log(TABLE, aid, "resolved", c.get("headline") or "", user)
    return {"ok": True, "resolution_id": rid}


DISMISS_DAYS = 30     # "Not a concern" hides it this long unless a date is given (as the card did)


def dismissConcern(user, account_id, note="", until=""):
    """"Not a concern": hide the account's AI concern, with the reason (grant page redesign,
    cleanup PR, Dec 2026). Before this it was a bare "hide 30 days" on the summary card, with no
    note, so nobody could see why a concern had gone. Now it is stored like a grant's Don't flag
    (flag_suppressions, PR 3): a row on the whole account with the note, who and when, kept when
    lifted. The summary's own dismissal (summaries.set_concern_dismissal) still does the hiding,
    so Giving, the Tasks lane, the grant and account pages and the card all drop it together.
    Undo is liftSuppression(id, note), which brings the concern back everywhere.

    A blank note is refused (HTTP 400); an editor only (403). `until` defaults to 30 days."""
    import datetime as _dt

    import flag_suppressions as fs
    import summaries
    aid = str(account_id or "").strip()
    days = (_dt.date.today() + _dt.timedelta(days=DISMISS_DAYS)).isoformat()
    row = fs.account_switch_off(user, aid, "CONCERN", note, until or days, what="dismissing the AI concern")
    summaries.set_concern_dismissal(user, aid, row["suppression"]["until"], row["suppression"]["note"],
                                    row["suppression"]["suppression_id"])
    return dict(row, summary=summaries.getSummary(user, "account", aid))
