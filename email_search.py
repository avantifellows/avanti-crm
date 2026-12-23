"""Email search: the donor emails already in the CRM, and nothing else.

It never opens anyone's Gmail. It reads the `emails` table (subject and Gmail's preview, about the
last 90 days; cleanup.EMAIL_RETENTION_DAYS) and only the messages the nightly run matched to a live
account, which are the ones that account's page already lists under Activity. Private mail stays out
twice over: gmail_pull does not store a one-to-one unless an outside organisation or a shared team
mailbox is on it, and a stored message that matched no account is not searched or counted here.

Until Dec 2026 this ran a live search of every connected inbox, one-to-one mail included.
Who may call it is admin_rpcs.ADMIN_ONLY.
"""
from __future__ import annotations

import html
import re

import discovery_owner
import webdb
from apierrors import UserError

LIMIT = 200
_COLS = ("subject", "snippet", "sender", "sender_name", "to_recipients", "cc_recipients")


def _terms(query) -> list[str]:
    """Words, and "quoted phrases" kept whole. Every one must be in the email."""
    return [t for t in ((a or b).strip() for a, b in re.findall(r'"([^"]*)"|([^\s"]+)', str(query or ""))) if t]


def _like(term: str) -> str:
    return "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"


def searchEmails(user, query):
    """Stored donor emails holding every word of `query` in the subject, preview or addresses, newest
    first: {query, total, emails: [{ts, sent, sender, to, subject, snippet, accounts, link}]}, at most
    LIMIT of them. One email that reached several inboxes is one result, and `link` (Gmail) is set
    only when the caller's own inbox has it."""
    query = str(query or "").strip()
    terms = _terms(query)
    if not terms or max(map(len, terms)) < 2:
        raise UserError("Type at least two letters: a word, a name or an email address.")
    if not webdb.has_table("emails"):
        return {"query": query, "total": 0, "emails": []}
    text = " || ' ' || ".join(f"IFNULL({c},'')" for c in _COLS)
    with webdb._conn() as c:
        live = dict(c.execute("SELECT account_id, account_name FROM accounts WHERE IFNULL(archived,'')=''").fetchall())
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM emails WHERE IFNULL(matched_account_ids,'')<>'' AND "
            + " AND ".join([f"({text}) LIKE ? ESCAPE '\\'"] * len(terms)) + " ORDER BY ts DESC", [_like(t) for t in terms])]
    mine, found = discovery_owner.mailbox_slug(user), {}
    for r in rows:
        accounts = [{"id": a, "name": live[a]} for a in str(r["matched_account_ids"]).split(",") if a in live]
        if not accounts:
            continue
        own = bool(mine) and str(r.get("viewing_user") or "").lower() == mine
        key = (r["ts"], r["subject"], r["snippet"])
        e = found.setdefault(key, {
            "ts": str(r["ts"] or ""), "sent": str(r.get("is_sent") or "").lower() in ("1", "true"),
            "sender": r.get("sender_name") or r.get("sender") or "", "to": r.get("to_recipients") or "",
            "subject": r.get("subject") or "", "snippet": html.unescape(r.get("snippet") or ""), "accounts": accounts, "link": ""})
        if own:
            e["link"] = f"https://mail.google.com/mail/u/0/#all/{r['message_id']}"
    return {"query": query, "total": len(found), "emails": list(found.values())[:LIMIT]}
