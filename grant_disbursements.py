"""A grant's disbursement schedule: when the funder is due to pay, and how much.

Akshay, 18 Dec 2026: "add disbursement schedule to each grant - payout and date ... add it to the
money section in each grant below budget." Before this the schedule was only in the agreement's
prose ("50% on signing, the balance after the half-yearly report"). It now sits in one table:
one row per expected payout, with its due date and amount.

    grant_disbursements: disb_id, grant_id, due_date (YYYY-MM-DD, may be blank when the agreement
                         ties a payout to an event and not a date), amount, currency, note (the
                         condition or clause, "on signing", "after the Q2 report"), received_on
                         (set by hand when a payout came in that no linked gift shows), source
                         (where the row came from: the document and clause), archived ("1" =
                         removed), created_by/at, updated_by/at.

Status per row, worked out on read and never stored:
    received   received_on is set, or the gifts linked to this grant (donations.grant_id,
               donation_grants.py) cover the row. A gift goes first to a payout of the same
               amount (within 0.5%), the one due nearest the gift's date; what no payout matches
               is then laid over the remaining rows in schedule order. Without the first step an
               "on signing" payout, which has no date and so sorts last, was never matched to
               the gift that paid it (found on the 80G-linked grants, 18 Dec 2026). Gifts in
               another currency are converted with fx (approximate).
    part       linked gifts cover some of this row, not all of it
    due        the date has passed and the money is not in
    upcoming   the date is still ahead (or there is no date)
    ""         (no status) due before TRACKED_FROM and not marked received: older payouts are not
               reconciled, so they carry no flag and take no linked gift
This is a pointer, not reconciliation: most gifts are not linked to a grant yet, so a row reads
"due" until someone links the gift or sets received_on.

Writes are editor-only, one changelog row per field. Amounts are money: through the connector
(changelog source 'agent') each write first returns a preview with a `money_confirmation` phrase,
and goes through only when called again with that exact phrase, as agent_rpc.agentPatchGrantMoney
does for a grant's yearly amounts. On the website the inline edit saves directly, as the grant's
other amounts do.
"""
from __future__ import annotations

import re
from datetime import date

import webdb

DDL = ("CREATE TABLE IF NOT EXISTS grant_disbursements ("
       "disb_id TEXT PRIMARY KEY, grant_id TEXT, due_date TEXT, amount TEXT, currency TEXT, "
       "note TEXT, received_on TEXT, source TEXT, archived TEXT, "
       "created_by TEXT, created_at TEXT, updated_by TEXT, updated_at TEXT)")
INDEX = "CREATE INDEX IF NOT EXISTS ix_grant_disb_grant ON grant_disbursements(grant_id)"

# Payouts are tracked against linked gifts from AF India's FY27 on. Akshay, 19 Dec 2026: "for
# anything before FY27 - just remove the flags - since we wont backwards reconcile."
TRACKED_FROM = "2026-04-01"

FIELDS = ("due_date", "amount", "currency", "note", "received_on", "source")
CURRENCIES = ("INR", "USD", "GBP")
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MONEY_ASK = ("This changes a grant's disbursement schedule (MONEY). Show the person this exact change "
             "and ask them to confirm it specifically, then call again with money_confirmation set "
             "to the phrase exactly.")


class UserError(ValueError):
    """A bad input the caller can fix: shown to them as is."""


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)
        c.execute(INDEX)


def _editor(user) -> None:
    import server  # late: server imports this module
    if not server._is_editor(user):
        raise PermissionError("Only an editor can change a grant's disbursement schedule")


def _grant(grant_id) -> dict:
    g = webdb.one("grants", "grant_id", str(grant_id or "").strip())
    if not g or str(g.get("archived") or "").strip():
        raise UserError(f"grant {grant_id!r} not found")
    return g


def _via_agent() -> bool:
    return webdb.CHANGE_SOURCE.get() == "agent"


# ---- cleaning --------------------------------------------------------------------------------

def _amount(v) -> str:
    """'5,00,000' / '₹5,00,000' / '$12,500.50' -> '500000' / '12500.5'. Must be > 0."""
    s = re.sub(r"[,\s₹$£]|INR|USD|GBP|Rs\.?", "", str(v if v is not None else ""), flags=re.I)
    try:
        n = float(s)
    except ValueError:
        raise UserError(f"amount {v!r} is not a number") from None
    if n <= 0:
        raise UserError("amount must be more than 0")
    return ("%.2f" % n).rstrip("0").rstrip(".")


def _date(v, field) -> str:
    s = str(v or "").strip()[:10]
    if s and not _DATE.match(s):
        raise UserError(f"{field} must be a date, YYYY-MM-DD (got {v!r})")
    if s:
        try:
            date.fromisoformat(s)
        except ValueError:
            raise UserError(f"{field} {s!r} is not a real date") from None
    return s


def _clean(field, v) -> str:
    if field == "amount":
        return _amount(v)
    if field in ("due_date", "received_on"):
        return _date(v, field)
    if field == "currency":
        c = str(v or "").strip().upper()
        if c and c not in CURRENCIES:
            raise UserError(f"currency must be one of {', '.join(CURRENCIES)}")
        return c
    return " ".join(str(v or "").split())[:500]


def _clean_row(values: dict, grant: dict) -> dict:
    bad = sorted(set(values) - set(FIELDS))
    if bad:
        raise UserError(f"unknown field(s): {', '.join(bad)} (allowed: {', '.join(FIELDS)})")
    out = {f: _clean(f, values.get(f, "")) for f in FIELDS}
    out["currency"] = out["currency"] or (grant.get("currency") or "INR").upper()
    return out


# ---- the money-confirmation phrase (connector only) -------------------------------------------

def _gname(g: dict) -> str:
    return f"{g.get('grant_name') or g.get('grant_code') or g['grant_id']} ({g['grant_id']})"


def _desc(r: dict) -> str:
    return f"{r.get('due_date') or 'no date'} {r.get('amount') or '0'} {r.get('currency') or ''}".strip()


def _gate(user_phrase, phrase: str, preview: dict):
    """None when the write may go ahead; else the preview to return. Website writes pass."""
    if not _via_agent() or str(user_phrase or "").strip() == phrase:
        return None
    return {"preview": True, "money": True, "money_confirmation": phrase, "ask": MONEY_ASK, **preview}


# ---- reads -----------------------------------------------------------------------------------

def _live_rows(grant_id) -> list[dict]:
    ensure_table()
    rs = webdb.rows("grant_disbursements", "grant_id=? AND IFNULL(archived,'')=''", (str(grant_id),))
    return sorted(rs, key=lambda r: (r.get("due_date") or "9999", r.get("created_at") or "", r["disb_id"]))


def _num(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _linked_gifts(grant_id) -> list[dict]:
    rs = webdb.rows("donations", "grant_id=?", (str(grant_id),)) if webdb.has_table("donations") else []
    return sorted((d for d in rs if _num(d.get("amount")) > 0), key=lambda d: d.get("date") or "")


def _days_apart(due: str | None, paid: str | None) -> int:
    """Days between a payout's due date and a gift's date; an undated payout is far from all."""
    try:
        return abs((date.fromisoformat(str(due)) - date.fromisoformat(str(paid)[:10])).days)
    except (TypeError, ValueError):
        return 10 ** 6


def schedule(grant_id, today: str | None = None) -> dict:
    """The schedule with each row's status; see the module docstring for the rule."""
    import fx
    g = _grant(grant_id)
    cur = (g.get("currency") or "INR").upper()
    today = today or date.today().isoformat()
    gifts = _linked_gifts(g["grant_id"])
    approx = any((d.get("currency") or cur).upper() != cur for d in gifts)
    rows = _live_rows(g["grant_id"])
    amts = [fx.convert(_num(r.get("amount")), (r.get("currency") or cur).upper(), cur) for r in rows]
    got = [0.0] * len(rows)
    old = [bool(r.get("due_date")) and r["due_date"] < TRACKED_FROM
           for r in rows]               # before tracking: no gift is laid on it, no flag
    pool = received = 0.0               # pool: gift money no payout matched by amount
    for d in gifts:
        v = fx.convert(_num(d.get("amount")), (d.get("currency") or cur).upper(), cur)
        received += v
        same = [i for i, a in enumerate(amts)
                if not old[i] and not got[i] and a and abs(v - a) <= a * 0.005]
        if same:
            got[min(same, key=lambda i: (_days_apart(rows[i].get("due_date"), d.get("date")), i))] = v
        else:
            pool += v
    for i, a in enumerate(amts):        # the rest, in schedule order
        if pool <= 0:
            break
        if old[i]:
            continue
        take = min(pool, max(a - got[i], 0.0))
        got[i] += take
        pool -= take
    out = []
    for r, amt_cur, g_i, before in zip(rows, amts, got, old):
        if r.get("received_on"):
            status = "received"
        elif before:
            status = ""
        elif amt_cur and g_i >= amt_cur * 0.995:
            status = "received"
        elif g_i > 0:
            status = "part"
        elif r.get("due_date") and r["due_date"] <= today:
            status = "due"
        else:
            status = "upcoming"
        out.append({**{k: r.get(k) or "" for k in ("disb_id", "due_date", "amount", "currency", "note",
                                                    "received_on", "source", "updated_by", "updated_at")},
                    "status": status, "covered": round(min(g_i, amt_cur) if amt_cur else g_i, 2)})
    sched = sum(fx.convert(_num(r["amount"]), (r["currency"] or cur), cur) for r in out)
    return {"grant_id": g["grant_id"], "currency": cur, "rows": out,
            "scheduled_total": round(sched, 2), "received_linked": round(received, 2),
            "linked_gifts": len(gifts), "approx": approx}


def getGrantDisbursements(user, grant_id):
    """A grant's disbursement schedule: each expected payout's due date, amount, note and status
    (received / part / due / upcoming), plus the total scheduled and the total of gifts linked to
    the grant. Read-only."""
    return schedule(grant_id)


# ---- writes ----------------------------------------------------------------------------------

def addGrantDisbursement(user, grant_id, due_date="", amount="", note="", currency="", source="",
                         money_confirmation="", received_on=""):
    """Add one expected payout to a grant's schedule: due date (YYYY-MM-DD, blank when tied to an
    event), amount (> 0), note (the condition), currency (the grant's when blank), source (the
    document and clause it came from), received_on (only if it is already in). Through the
    connector: preview first, then confirm."""
    _editor(user)
    g = _grant(grant_id)
    row = _clean_row({"due_date": due_date, "amount": amount, "note": note, "currency": currency,
                      "source": source, "received_on": received_on}, g)
    stop = _gate(money_confirmation,
                 f"CONFIRM MONEY on grant {_gname(g)}: add disbursement {_desc(row)}",
                 {"grant": _gname(g), "add": row})
    if stop:
        return stop
    ensure_table()
    did = webdb.new_id("DISB")
    now = webdb.now_iso()
    webdb.insert("grant_disbursements", {"disb_id": did, "grant_id": g["grant_id"], **row, "archived": "",
                                         "created_by": user, "created_at": now,
                                         "updated_by": user, "updated_at": now})
    webdb.log_change("grant_disbursements", did, "create", user,
                     [{"field": f"{g['grant_id']}.{f}", "old": "", "new": v} for f, v in row.items() if v])
    return {"ok": True, "disb_id": did}


def _one(disb_id) -> dict:
    ensure_table()
    r = webdb.one("grant_disbursements", "disb_id", str(disb_id or ""))
    if not r or str(r.get("archived") or "").strip():
        raise UserError(f"disbursement {disb_id!r} not found")
    return r


def editGrantDisbursement(user, disb_id, fields, money_confirmation=""):
    """Change some fields of one payout: {field: value}, any of due_date, amount, currency, note,
    received_on, source. Only the fields sent change. Through the connector: preview, then confirm."""
    _editor(user)
    if not isinstance(fields, dict) or not fields:
        raise UserError("fields must be a non-empty {field: value} object")
    r = _one(disb_id)
    g = _grant(r["grant_id"])
    bad = sorted(set(fields) - set(FIELDS))
    if bad:
        raise UserError(f"unknown field(s): {', '.join(bad)} (allowed: {', '.join(FIELDS)})")
    clean = {f: _clean(f, v) for f, v in fields.items()}
    if "currency" in clean and not clean["currency"]:
        clean["currency"] = (g.get("currency") or "INR").upper()
    diff = [{"field": f, "old": r.get(f) or "", "new": v} for f, v in clean.items() if (r.get(f) or "") != v]
    if not diff:
        return {"ok": True, "changed": 0}
    stop = _gate(money_confirmation,
                 f"CONFIRM MONEY on grant {_gname(g)}: disbursement {_desc(r)} -> "
                 + "; ".join(f"{d['field']} {d['old'] or '(blank)'} -> {d['new'] or '(blank)'}" for d in diff),
                 {"grant": _gname(g), "disb_id": r["disb_id"], "diff": diff})
    if stop:
        return stop
    webdb.update_fields("grant_disbursements", "disb_id", r["disb_id"],
                        {**{d["field"]: d["new"] for d in diff}, "updated_by": user, "updated_at": webdb.now_iso()})
    webdb.log_change("grant_disbursements", r["disb_id"], "edit", user, diff)
    return {"ok": True, "changed": len(diff)}


def removeGrantDisbursement(user, disb_id, money_confirmation=""):
    """Take one payout off the schedule (archived, kept in the table and the changelog).
    Through the connector: preview, then confirm."""
    _editor(user)
    r = _one(disb_id)
    g = _grant(r["grant_id"])
    stop = _gate(money_confirmation,
                 f"CONFIRM MONEY on grant {_gname(g)}: remove disbursement {_desc(r)}",
                 {"grant": _gname(g), "remove": {k: r.get(k) or "" for k in ("disb_id",) + FIELDS}})
    if stop:
        return stop
    webdb.update_fields("grant_disbursements", "disb_id", r["disb_id"],
                        {"archived": "1", "updated_by": user, "updated_at": webdb.now_iso()})
    webdb.log_change("grant_disbursements", r["disb_id"], "delete", user,
                     [{"field": "archived", "old": "", "new": "1"}])
    return {"ok": True}


def addGrantDisbursements(user, grant_id, rows, money_confirmation=""):
    """Fill an EMPTY schedule in one go: rows = [{due_date, amount, note, currency, source}, ...].
    For loading a schedule read from the agreement. Refused when the grant already has payouts
    (edit those one by one instead), so a re-run cannot double the schedule. Through the
    connector: one preview and one confirmation phrase for the whole schedule."""
    _editor(user)
    g = _grant(grant_id)
    if not isinstance(rows, list) or not rows:
        raise UserError("rows must be a non-empty list of {due_date, amount, note, currency, source}")
    if _live_rows(g["grant_id"]):
        raise UserError(f"grant {_gname(g)} already has a disbursement schedule; edit its rows instead")
    clean = [_clean_row(dict(r or {}), g) for r in rows]
    stop = _gate(money_confirmation,
                 f"CONFIRM MONEY on grant {_gname(g)}: schedule " + "; ".join(_desc(r) for r in clean),
                 {"grant": _gname(g), "add": clean})
    if stop:
        return stop
    ids = []
    for r in clean:
        out = addGrantDisbursement(user, g["grant_id"], **r,
                                   money_confirmation=f"CONFIRM MONEY on grant {_gname(g)}: add disbursement {_desc(r)}")
        ids.append(out["disb_id"])
    return {"ok": True, "disb_ids": ids}
