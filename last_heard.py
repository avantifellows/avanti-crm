"""The Giving sheet's "Last interaction": the newest real contact with each account.

getGivingHistory (giving_history.py) used to read only the last ten emails per account in the
nightly activity feed and meetings marked held. A call written up as a note, or a WhatsApp
exchange, never counted, so 57 of 121 open-ask accounts read "never", among them accounts the
team had spoken to that month (FR call, 21 Dec 2026). It now takes the newest of:

  email     an email FROM them: activity (direction 'in') and account_events source 'email'
  whatsapp  a WhatsApp message FROM them: account_events source 'whatsapp'
  note      a note a person typed on the account page or on one of its contacts' pages
            (donor_notes, contact_notes): the write-up of a call or a meeting. A job's
            bookkeeping note (its "user" is not an email address) is left out, as
            account_events._is_person does
  meeting   a meeting held (grant_meetings status 'held')

What we sent and nobody answered still does not count: both the email and the WhatsApp slices
of account_events mark our own messages with the author "Avanti (sent)".

Everything here is one aggregate query per table, not webdb.rows(): account_events is tens of
thousands of rows, and the sheet needs only each account's latest date.
"""
from __future__ import annotations

import webdb

SENT = "Avanti (sent)"           # account_events' author on our own email and WhatsApp messages
SOURCES = ("email", "whatsapp")  # account_events sources that are messages from them


def _cols(c, table: str) -> set:
    return {r[1] for r in c.execute(f"PRAGMA table_info({table})")}


def contact_accounts(accounts: list, contacts: list) -> dict:
    """{contact_id: [account ids]}: contacts.account can list several, by id or by name."""
    by_id = {a.get("account_id") or "": a for a in accounts}
    by_name = {a.get("account_name") or "": a for a in accounts}
    out = {}
    for c in contacts:
        hits = (by_id.get(r.strip()) or by_name.get(r.strip()) for r in str(c.get("account") or "").split(","))
        out[c.get("contact_id")] = [a["account_id"] for a in hits if a]
    return out


def latest(aids, contact_account: dict) -> dict:
    """{account_id: (yyyy-mm-dd, source)} for the accounts in `aids`.

    contact_account maps contact_id -> the account ids it sits on (contacts.account can list
    several), for contact notes; the caller already holds the contacts. A later date wins; on
    the same day the first source found keeps it."""
    aids = set(aids or ())
    out: dict = {}

    def hear(aid, ts, src):
        d = str(ts or "")[:10]
        if aid in aids and d and d > out.get(aid, ("",))[0]:
            out[aid] = (d, src)

    with webdb._conn() as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "activity" in tables and {"entity_type", "entity_id", "direction", "ts"} <= _cols(c, "activity"):
            for aid, ts in c.execute("SELECT entity_id, MAX(ts) FROM activity WHERE entity_type='account' "
                                     "AND direction='in' GROUP BY entity_id"):
                hear(aid, ts, "email")
        if "account_events" in tables:
            for aid, src, ts in c.execute(
                    "SELECT account_id, source, MAX(ts) FROM account_events WHERE source IN (?,?) "
                    "AND IFNULL(author,'') <> ? GROUP BY account_id, source", (*SOURCES, SENT)):
                hear(aid, ts, src)
        if "donor_notes" in tables:
            for aid, ts in c.execute("SELECT account_id, MAX(ts) FROM donor_notes "
                                     "WHERE \"user\" LIKE '%@%' GROUP BY account_id"):
                hear(aid, ts, "note")
        if "contact_notes" in tables:
            for cid, ts in c.execute("SELECT contact_id, MAX(ts) FROM contact_notes "
                                     "WHERE \"user\" LIKE '%@%' GROUP BY contact_id"):
                for aid in contact_account.get(cid, ()):
                    hear(aid, ts, "note")
        if "grant_meetings" in tables:
            for aid, ts in c.execute("SELECT account_id, MAX(held_on) FROM grant_meetings "
                                     "WHERE status='held' GROUP BY account_id"):
                hear(aid, ts, "meeting")
    return out


def latest_sent(aids) -> dict:
    """{account_id: yyyy-mm-dd} of the newest email WE sent the account: activity direction 'out'
    and account_events email authored "Avanti (sent)". For next_move's "no reply to our email"."""
    aids = set(aids or ())
    out: dict = {}
    with webdb._conn() as c:
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        found = []
        if "activity" in tables and {"entity_type", "entity_id", "direction", "ts"} <= _cols(c, "activity"):
            found += c.execute("SELECT entity_id, MAX(ts) FROM activity WHERE entity_type='account' "
                               "AND direction='out' GROUP BY entity_id").fetchall()
        if "account_events" in tables:
            found += c.execute("SELECT account_id, MAX(ts) FROM account_events WHERE source='email' "
                               "AND IFNULL(author,'')=? GROUP BY account_id", (SENT,)).fetchall()
    for aid, ts in found:
        d = str(ts or "")[:10]
        if aid in aids and d and d > out.get(aid, ""):
            out[aid] = d
    return out
