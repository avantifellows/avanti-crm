#!/usr/bin/env python3
"""Removing a target gift (an "ask") — and making the removal stick.

An ask created by mistake could not be removed at all. `skipped` only greys the card, `manual='1'`
makes a hand-created row survive the nightly recompute, and there was no delete RPC, so a mistaken
ask was permanent.

Deleting the row alone is not enough either. `recomputeTargetGifts` recreates an ask for any donor
who has given and has no live grant, so a deleted AUTO row reappears the same night. The removal has
to be recorded somewhere the recompute can see.

That record is the **changelog**, not a column and not a status:

  * a status would have to be excluded at all SIX places that read `target_gifts` (the account page,
    the asks list, `_next_gift_map`, the todo lane, the profile, the account tasks) and any new
    reader would silently show dismissed asks again. Deleting the row makes it disappear from all of
    them for free.
  * the changelog is already how this codebase records "a human decided this" — `donor_file_classify`
    reads it the same way to protect human edits from the next classifier pass.

A deletion suppresses the ask **for the gift it was based on**, not forever. If the donor gives
again after the deletion, that later gift justifies a new ask and the recompute makes one — which is
the behaviour you want, and it means a mistaken deletion self-heals on the next donation rather than
needing a hidden un-delete.
"""
from __future__ import annotations

import webdb

ACTION = "gift-deleted"
STATUSES = ["open", "asked", "given", "skipped"]


def _split(target_id: str) -> tuple[str, str]:
    """"ACC-1:AF India" -> ("ACC-1", "AF India"). Entity names contain no colon; account ids do not
    either, but rsplit is used so an id that ever does still yields the right entity."""
    tid = (target_id or "").strip()
    if ":" not in tid:
        return tid, ""
    aid, ent = tid.rsplit(":", 1)
    return aid, ent


def deleted_since() -> dict[tuple[str, str], str]:
    """(account_id, entity) -> the timestamp of the most recent deletion.

    Read by `recomputeTargetGifts` so it does not recreate what someone removed."""
    out: dict[tuple[str, str], str] = {}
    for row in webdb.rows("changelog"):
        if (row.get("action") or "") != ACTION or (row.get("table_name") or "") != "target_gifts":
            continue
        key = _split(row.get("row_id") or "")
        ts = (row.get("ts") or "")
        if ts > out.get(key, ""):
            out[key] = ts
    return out


def suppressed(deleted: dict, account_id: str, entity: str, basis_date: str) -> bool:
    """Was the ask for this (account, entity) removed AFTER the gift it would be based on?

    Comparing against the basis date is what makes the suppression expire: a donation that arrives
    after the deletion is new information, and the ask it justifies is not the one that was removed.
    """
    ts = deleted.get((account_id, entity or ""))
    if not ts:
        return False
    return (str(basis_date or "")[:10]) <= ts[:10]


def deleteTargetGift(user, targetId):
    """Remove an ask. Registered directly in server.RPC — the registry keys on __name__.

    Hard-deletes the row so it vanishes from every view at once, and logs the removal so the
    nightly recompute does not put it back. Returns what actually happened rather than a bare ok:
    deleting something that is already gone is not an error worth a 500, but the caller should be
    able to tell the difference.
    """
    tid = (targetId or "").strip()
    if not tid:
        raise ValueError("deleteTargetGift needs a target_id")
    row = webdb.one("target_gifts", "target_id", tid)
    if not row:
        return {"ok": True, "action": "already-gone", "target_id": tid}

    aid, ent = _split(tid)
    amt, cur = row.get("amount") or 0, row.get("currency") or ""
    manual = str(row.get("manual") or "") == "1"
    with webdb._conn() as c:
        c.execute("DELETE FROM target_gifts WHERE target_id=?", (tid,))
    webdb.log("target_gifts", tid, ACTION,
              f"removed the {ent or '?'} ask ({cur} {amt}, "
              f"{'hand-created' if manual else 'auto from ' + str(row.get('basis_date') or '?')}); "
              f"the nightly recompute will not recreate it for this gift", user)
    return {"ok": True, "action": "deleted", "target_id": tid,
            "account_id": aid, "entity": ent, "manual": manual}


def setTargetGiftStatus(user, targetId, status):
    """Move an ask through open → asked → given / skipped. Registered directly in server.RPC."""
    if status not in STATUSES:
        raise ValueError(f"bad status {status!r}")
    webdb.update_fields("target_gifts", "target_id", targetId,
                        {"status": status, "updated_by": user, "updated_at": webdb.now_iso()})
    return {"ok": True, "status": status}
