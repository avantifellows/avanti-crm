"""The few things that need doing today — for the morning Discord.

Drawn from the SAME stores the web CRM's task list uses (`server.getTodos` /
`server.getMyTasks` over account_tasks + tasks + target_gifts + grant submission
deadlines + reporting), plus two signals that aren't CRM tasks: emails awaiting a
reply (3d+) and big uncommitted grants to close. Everything else lives in the CRM
— each line here links into it. notify.py renders these into the team post + DMs.
"""

from __future__ import annotations

import os
from datetime import date, timedelta

import pandas as pd

import org_config
import server
import datastore
import grant_funnel

WEB = os.environ.get("AVANTI_WEB_BASE_URL", "https://crm.avantifellows.org").rstrip("/")
TEAM_CAP = int(os.environ.get("AVANTI_TEAM_CAP", "8"))
PERSON_CAP = int(os.environ.get("AVANTI_PERSON_CAP", "4"))
AWAITING_DAYS = int(os.environ.get("AVANTI_AWAITING_DAYS", "3"))
# A deadline older than this is "lapsed", not "today's priority" — it stays in the
# CRM but drops off the morning nudge (e.g. a 2012 donor's never-renewed ask).
STALE_DAYS = int(os.environ.get("AVANTI_STALE_DAYS", "120"))
UNCOMMITTED_MIN = {"INR": 1e7, "USD": 1e5}          # ₹1cr / $100k to surface

def _admin() -> str:
    """The user the team digest reads the CRM as: env AVANTI_ADMIN_EMAIL, else org config."""
    return os.environ.get("AVANTI_ADMIN_EMAIL") or org_config.get("admin_email", "")


def _team_names() -> dict:
    """Ownership token → display name. Keyed by team_id AND initials: records have carried
    team_id since Aug 2026, so an initials-only map leaves the digest printing `TM-…`."""
    out = {}
    for t in server._rows("team"):
        ini = (t.get("initials") or "").strip().upper()
        nm = t.get("full_name") or t.get("name") or ini
        for k in ((t.get("team_id") or "").strip(), ini):
            if k:
                out[k] = nm
    return out


def _owner_email() -> dict:
    """ownership token → primary email, for per-person getMyTasks(). Keyed by team_id
    and initials both, so a caller holding either one resolves."""
    out = {}
    for t in server._rows("team"):
        em = (t.get("email") or "").strip()
        for k in ((t.get("team_id") or "").strip(), (t.get("initials") or "").strip().upper()):
            if k and em:
                out[k] = em
    return out


def _team_discord() -> dict:
    """ownership token → Discord user id (int), from the team table — so a new member's DM
    routing follows their team row instead of a hardcoded map. Keyed by team_id and
    initials both (records carry team_id since Aug 2026)."""
    out = {}
    for t in server._rows("team"):
        d = str(t.get("discord_id") or "").strip()
        for k in ((t.get("team_id") or "").strip(), (t.get("initials") or "").strip().upper()):
            if k and d.isdigit():
                out[k] = int(d)
    return out


# --- severity ----------------------------------------------------------------
_TODAY = date.today()
_TOM = (_TODAY + timedelta(days=1)).isoformat()
_WEEK = (_TODAY + timedelta(days=7)).isoformat()
_TODAYS = _TODAY.isoformat()
_SEV = {0: "🔴", 1: "🟠", 2: "📨", 3: "🟡", 4: "💰", 5: "⚪"}
# Severities that make the morning DM. 🔴 overdue · 🟠 today/tomorrow · 📨 reply
# owed · 💰 big uncommitted grant. 🟡 this-week (3) and ⚪ no-deadline (5) are
# deliberately left to the CRM (Tasks · needs attention), not the morning nudge.
_MORNING_SEV = {0, 1, 2, 4}


def _sev(deadline: str, kind: str) -> int:
    dl = (deadline or "")[:10]
    if kind == "awaiting":
        return 2
    if kind == "uncommitted":
        return 4
    if dl and dl < _TODAYS:
        return 0                                     # overdue
    if dl and dl <= _TOM:
        return 1                                     # today / tomorrow
    if dl and dl <= _WEEK:
        return 3                                     # this week
    return 5                                         # no deadline / later


def _link(item: dict) -> str:
    if item.get("grant_id") and item.get("store") in ("grant_deadline", "reporting"):
        return f"{WEB}#grant/{item['grant_id']}"
    aid = item.get("account_id") or ""
    return f"{WEB}#donor/{aid}" if aid else f"{WEB}#needs"


def _norm(item: dict, kind: str = "") -> dict:
    text = (item.get("text") or item.get("title") or "").strip()
    return {
        "owner": (item.get("owner") or item.get("assignee") or "").strip().upper(),
        "deadline": (item.get("deadline") or "")[:10],
        "text": text[:160],
        "link": _link(item),
        "key": (item.get("account_id") or item.get("account_name") or "") + "|" + text[:40].lower(),
        "sev": _sev(item.get("deadline", ""), kind or item.get("store", "")),
        "account_id": item.get("account_id") or "",
        "store": kind or item.get("store") or "",
        "amount": float(item.get("amount") or 0),
        "currency": (item.get("currency") or "").upper(),
    }


# Drop trivial target-gift renewals from the morning push — placeholder/tiny
# asks (e.g. ₹100, $500) are noise; they live in the CRM. Tunable per currency.
_MIN_ASK = {"INR": float(os.environ.get("AVANTI_MIN_ASK_INR", "25000")),
            "USD": float(os.environ.get("AVANTI_MIN_ASK_USD", "2500"))}


def _passes_ask_floor(it: dict) -> bool:
    if it.get("store") != "target_gift":
        return True
    return it.get("amount", 0) >= _MIN_ASK.get(it.get("currency") or "USD", 2500)


# --- non-CRM-task signals ----------------------------------------------------
def _awaiting_reply() -> list[dict]:
    """Threads whose latest message is from an external party and ≥AWAITING_DAYS old."""
    try:
        e = datastore.read("emails")
    except FileNotFoundError:
        return []
    if e.empty or "matched_account_ids" not in e.columns:
        return []
    accts = {a["account_id"]: a for a in server._rows("accounts")}
    e = e.assign(aid=e["matched_account_ids"].fillna("").str.split(",")).explode("aid")
    e = e[e["aid"].isin(accts)]
    if e.empty:
        return []
    e["ts_dt"] = pd.to_datetime(e["ts"], utc=True, errors="coerce")
    last = e.sort_values("ts_dt").groupby("thread_id").tail(1)
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=AWAITING_DAYS)
    dom = last["sender"].fillna("").str.extract(r"@([\w.\-]+)", expand=False).fillna("")
    waiting = last[~dom.str.endswith("avantifellows.org") & (last["ts_dt"] < cutoff)]
    out = []
    for _, r in waiting.iterrows():
        a = accts.get(r["aid"], {})
        age = (pd.Timestamp.now(tz="UTC") - r["ts_dt"]).days
        who = (r.get("sender_name") or r.get("sender") or "")
        out.append(_norm({
            "owner": a.get("fr_poc", ""), "account_id": r["aid"],
            "text": f"Reply owed to {who}: \"{str(r.get('subject') or '')[:50]}\" ({age}d)",
        }, kind="awaiting"))
    return out


def _uncommitted_grants() -> list[dict]:
    """Big pipeline (uncommitted) grants worth chasing to close."""
    name2id = {a.get("account_name"): a.get("account_id") for a in server._rows("accounts")}
    out, f = [], grant_funnel.funnel()
    for g in server._rows("grants"):
        if str(g.get("archived") or "").strip():
            continue
        if grant_funnel.bucket(g.get("status"), f) != "pipeline":
            continue
        cur = (g.get("currency") or "INR").strip() or "INR"
        try:
            amt = float(str(g.get("fy27_amount") or 0).replace(",", "") or 0)
        except ValueError:
            amt = 0.0
        if amt < UNCOMMITTED_MIN.get(cur, 1e7):
            continue
        acc = g.get("account") or ""
        aid = g.get("account_id") or name2id.get(acc, "")
        from formatting import money
        out.append(_norm({
            "owner": g.get("fr_poc", ""), "account_id": aid,
            "text": f"Close {acc}: {money(amt, cur)} uncommitted ({g.get('grant_name', '')[:40]})",
        }, kind="uncommitted"))
    return out


_STALE_FLOOR = (date.today() - timedelta(days=STALE_DAYS)).isoformat()


def _rank(items: list[dict], cap: int) -> list[dict]:
    seen, ranked = set(), []
    for it in sorted(items, key=lambda x: (x["sev"], x["deadline"] or "9999")):
        if not it["text"] or it["key"] in seen:
            continue
        if it["deadline"] and it["deadline"] < _STALE_FLOOR:
            continue                                  # lapsed — lives in the CRM, not the morning nudge
        seen.add(it["key"])
        ranked.append(it)
        if len(ranked) >= cap:
            break
    return ranked


# --- public API --------------------------------------------------------------
def team_items() -> list[dict]:
    raw = [_norm(t) for t in server.getTodos(_admin()).get("items", [])]
    raw += _awaiting_reply() + _uncommitted_grants()
    return _rank([r for r in raw if r["sev"] <= 4 and _passes_ask_floor(r)], TEAM_CAP)


# --- team-digest extras (stat line · new deals · individual clubbing) --------
def team_red_items() -> list[dict]:
    """All 🔴 overdue items (uncapped, floored, deduped) — the team post lists the
    institutional ones and clubs the individual renewals."""
    raw = [_norm(t) for t in server.getTodos(_admin()).get("items", [])]
    raw += _awaiting_reply() + _uncommitted_grants()
    return _rank([r for r in raw if r["sev"] == 0 and _passes_ask_floor(r)], 999)


def money(amt: float, cur: str) -> str:
    return f"{'₹' if (cur or '').upper() == 'INR' else '$'}{amt:,.0f}"


def pipeline_totals() -> dict:
    """{entity: {committed, pipeline, cur}} — grant $ committed (Approved+Signed)
    and in pipeline (Sent+Renewal due+Final), per entity. Source: server.getPipeline."""
    out = {}
    for ent, e in server.getPipeline(_admin()).items():
        out[ent] = {"committed": sum(e.get(c, 0) or 0 for c in grant_funnel.COMMITTED_COLUMNS),
                    "pipeline": sum(e.get(c, 0) or 0 for c in grant_funnel.PIPELINE_COLUMNS),
                    "cur": e.get("currency", "")}
    return out


def recent_closed(days: int = 7) -> list[dict]:
    """New deals: grants whose status moved into the committed bucket (grant_funnel.bucket:
    Approved, Signed, or a committed status an admin added) in the last `days`, from the
    changelog. Latest event per grant, newest first."""
    import webdb
    fz = grant_funnel.funnel()
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    id2name = {g.get("grant_id"): (g.get("account") or g.get("grant_name") or g.get("grant_id"))
               for g in server._rows("grants")}
    seen, out = set(), []
    for r in sorted(webdb.rows("changelog"), key=lambda x: str(x.get("ts") or ""), reverse=True):
        if (r.get("table_name") or "").lower() not in ("grants", "grant"):
            continue
        if (r.get("field") or "") != "status" or not grant_funnel.is_committed(r.get("new"), fz):
            continue
        if str(r.get("ts") or "")[:10] < cutoff:
            continue
        gid = r.get("row_id")
        if gid in seen:
            continue
        seen.add(gid)
        out.append({"grant": id2name.get(gid, gid), "status": r.get("new")})
    return out


def individual_accounts() -> set:
    return {a.get("account_id") for a in server._rows("accounts") if (a.get("type") or "") == "Individual"}


def person_items(email: str, initials: str) -> list[dict]:
    raw = [_norm(t) for t in server.getMyTasks(email)]
    # Case-insensitive: `initials` may arrive as a team_id (lowercase hex) or a handle
    # (upper-case), and the records being matched carry whichever the writer stamped.
    ini = (initials or "").strip().upper()
    raw += [r for r in _awaiting_reply() + _uncommitted_grants()
            if str(r["owner"] or "").strip().upper() == ini]
    return _rank([r for r in raw if r["sev"] in _MORNING_SEV and _passes_ask_floor(r)], PERSON_CAP)
