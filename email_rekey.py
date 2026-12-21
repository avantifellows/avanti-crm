"""A contact's email history follows them onto an account as soon as they are linked.

Email reaches an account through the nightly chain: pipeline step 3 exports contacts, then
link_profiles.run_process_emails re-matches every pulled message and account_events is rebuilt
from that. So when someone linked a contact to an account (assignContact, or the contact form),
the account page showed none of that person's email until the next night: a one-night gap that
58 contacts hit in the 30 days before the FR call of 21 Dec 2026, which is where it was raised.

rekey(contact_id) does the nightly `email:` pass for one contact, now, on the web host's copy of
the two derived tables:
  * which account the contact's addresses belong to is link_profiles.build_email_map's own rule
    (the contact's account_id, else its first account name that resolves), so tonight's run
    files the mail exactly where this did and nothing flips back;
  * an address of ours or a bank's never matches (link_profiles.counterparties);
  * each email from, to or copied to one of those addresses gains the account in
    matched_account_ids / matched_account_names / match_reasons / n_matches;
  * each of those emails gets its account_events row (event_id email:<account>:<message id>, the
    shape account_events._email_events builds), which is what the account page's timeline and
    Last interaction read.

It only adds. Unlinking a contact still clears its mail at night, and the domain and name passes
stay nightly. Both tables are derived: the next pipeline run rebuilds them whole.
"""
from __future__ import annotations

from email.utils import getaddresses

import pandas as pd

import webdb

SENT_AUTHOR = "Avanti (sent)"     # account_events' author for an email we sent


def _addresses(row: dict) -> set:
    cols = ("sender", "to_recipients", "cc_recipients")
    return {a.strip().lower() for _, a in getaddresses([str(row.get(c) or "") for c in cols]) if "@" in a}


def _event(aid: str, e: dict) -> dict | None:
    """The account_events row account_events._email_events would build for this email."""
    ts = pd.to_datetime(e.get("ts"), utc=True, errors="coerce")
    if pd.isna(ts):
        return None
    sent = str(e.get("is_sent") or "").strip().lower() in ("1", "true")
    author = SENT_AUTHOR if sent else (str(e.get("sender_name") or "").strip() or str(e.get("sender") or ""))
    content = f"{str(e.get('subject') or '').strip()} — {str(e.get('snippet') or '').strip()}".strip(" —")
    mid = str(e.get("message_id"))
    return {"event_id": f"email:{aid}:{mid}", "account_id": aid, "ts": ts.isoformat(), "source": "email",
            "channel": f"thread:{e.get('thread_id')}", "author": author, "content": content,
            "ref_id": mid, "mailbox": str(e.get("viewing_user") or "")}


def rekey(contact_id: str) -> int:
    """File the contact's emails under its account now. Returns how many emails gained it."""
    import link_profiles
    c = webdb.one("contacts", "contact_id", str(contact_id or ""))
    if not c or str(c.get("archived") or "") == "1" or not webdb.has_table("emails"):
        return 0
    accounts = webdb.rows("accounts")
    contact = pd.DataFrame([{**c, "primary_email": c.get("primary_email") or None,
                             "other_emails": c.get("other_emails") or None}])
    emap = link_profiles.build_email_map(pd.DataFrame(accounts), contact)
    emap = {a: aid for a, aid in emap.items() if link_profiles.counterparties(a, [], [])}
    if not emap:
        return 0
    names = {a.get("account_id"): a.get("account_name") or a.get("account_id") for a in accounts}
    like = " OR ".join("(sender LIKE ? OR to_recipients LIKE ? OR cc_recipients LIKE ?)" for _ in emap)
    params = [f"%{a}%" for a in emap for _ in range(3)]
    n, events = 0, webdb.has_table("account_events")
    with webdb._conn() as con:
        hits = [dict(r) for r in con.execute(f"SELECT rowid AS _rid, * FROM emails WHERE {like}", params)]
        for e in hits:
            mine = _addresses(e)
            for addr, aid in emap.items():
                if addr not in mine:
                    continue
                ids = [x.strip() for x in str(e.get("matched_account_ids") or "").split(",") if x.strip()]
                if aid not in ids:
                    ids = sorted(ids + [aid])
                    reasons = "; ".join(r for r in (str(e.get("match_reasons") or ""), f"email:{addr}") if r)
                    con.execute("UPDATE emails SET matched_account_ids=?, matched_account_names=?, match_reasons=?, "
                                "n_matches=? WHERE rowid=?",
                                (",".join(ids), ", ".join(names.get(x, x) for x in ids), reasons, len(ids), e["_rid"]))
                    e["matched_account_ids"], e["match_reasons"] = ",".join(ids), reasons
                    n += 1
                ev = _event(aid, e) if events else None
                if ev and not con.execute("SELECT 1 FROM account_events WHERE event_id=?", (ev["event_id"],)).fetchone():
                    cols = list(ev)
                    con.execute(f"INSERT INTO account_events ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                                [ev[k] for k in cols])
    if n:   # (webdb's row cache keys on the file stamp, so readers see the change at once)
        print(f"[email_rekey] {contact_id}: {n} email(s) filed under their account now, not at night")
    return n


WATCHED = ("account", "primary_email", "other_emails")   # what decides where a contact's mail goes


def on_contact_saved(contact_id: str, fields: dict, old: dict | None = None) -> int:
    """Re-key after a contact is linked (assignContact) or saved with a new account or address.
    The link itself is already saved, so a failure here must not undo it: it is logged with its
    stack trace and returns -1, and tonight's run files the mail as before."""
    if old is not None and not any(k in fields and str(fields[k] or "") != str(old.get(k) or "") for k in WATCHED):
        return 0
    try:
        return rekey(contact_id)
    except Exception:
        import traceback
        print(f"[email_rekey] FAILED for {contact_id}; the nightly run will file its mail\n{traceback.format_exc()}")
        return -1
