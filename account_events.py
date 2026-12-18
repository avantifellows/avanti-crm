"""L3 — unified account-level event timeline.

Merges the per-source raw stores into one account-keyed, timestamp-sorted parquet:
account_events. Four sources:

  * discord   — per-channel message stores, resolved to an account by channel.
  * email     — emails.parquet rows already matched to accounts by link_profiles.
  * web       — notes typed on an account or contact page (donor_notes, contact_notes),
                including the call write-ups and WhatsApp logs Claude records there.
  * whatsapp  — chats with CRM contacts, pushed from a team member's Mac
                (whatsapp_events.py; the export itself is scripts/whatsapp_export.py).

Until Dec 2026 only discord and email were built. A next step that lived only in a
note (a call write-up) reached the AI summary, which reads notes, but never the task
step, which reads only this timeline: the summary showed the step as open and no task
was ever made for anyone.

This is the substrate the reconcile step (reconcile.py) reads to judge what got
done vs. what is still open. One row per source message, resolved to an account.

  account_events columns:
    event_id    f"{source}:{ref_id}"  — stable dedup key
    account_id
    ts          ISO8601
    source      discord | email | web | whatsapp
    channel     channel/thread label
    author
    content
    ref_id      source message id
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

import channel_links
import datastore
import live_db
import whatsapp_events

PATH = datastore.path("account_events")
CHANNEL_DIR = Path(datastore.TABLES_DIR) / "discord_channels"

EVENT_COLS = ["event_id", "account_id", "ts", "source", "channel", "author", "content", "ref_id", "mailbox"]


# One email that reached several team mailboxes is stored once per mailbox (event_id
# email:<account>:<that mailbox's message id>), because reconcile uses `mailbox` to say whose inbox
# a task came from. Anything that READS the timeline as a list of messages must collapse those
# copies first: on 2 Dec 2026, 12,803 email events were 5,391 emails (up to 10 copies of one), so
# an AI summary read the same email ten times and a 15-item activity feed could be one email.
DEDUP_KEY = ["account_id", "source", "ts", "content"]


def collapse(ev: pd.DataFrame) -> pd.DataFrame:
    """One row per message per account. Keeps the copy with the smallest (mailbox, event_id), so
    the same copy wins every night and a summary's citations stay stable."""
    if ev is None or ev.empty:
        return ev
    return ev.sort_values(["mailbox", "event_id"]).drop_duplicates(DEDUP_KEY, keep="first")


def collapse_rows(rows: list[dict]) -> list[dict]:
    """collapse() for a list of rows (the web app reads account_events from SQLite)."""
    best: dict = {}
    for r in rows:
        k = tuple(str(r.get(c) or "") for c in DEDUP_KEY)
        if k not in best or (str(r.get("mailbox") or ""), str(r.get("event_id") or "")) < \
                (str(best[k].get("mailbox") or ""), str(best[k].get("event_id") or "")):
            best[k] = r
    return list(best.values())


def _resolve_channel(channel_name: str, accounts: pd.DataFrame,
                     live_ids: set | None = None) -> str | None:
    """Channel → account_id: explicit human tag first, then the channel-NAME
    matcher. Returns None for a channel that doesn't resolve (a team/shared
    channel), and the caller drops it — guessing an account from the text of a
    channel that discusses many donors is what mis-filed 18% of the Discord
    timeline onto one donor (see discord_in.match_account).

    An explicit tag is honoured only if it points at an account that still
    EXISTS. `channel_links.json` is keyed by channel name and never revalidated,
    so a tag survives the account being merged or renamed: `acme-fr-ds` still
    pointed at `ACC-ACME`, an id absent from `accounts` (the live ones are
    ACC-ACMECAPITAL and USA-ACMEFOUNDATION — two different donors), and
    28 events plus 63 of 493 existing tasks were filed against the dead id where
    no view would ever show them. A stale tag returns None rather than falling
    through to the fuzzy matcher: a human tag that is wrong must not silently
    become a guess."""
    aid = channel_links.account_for(channel_name)
    if aid:
        if live_ids is None or aid in live_ids:
            return aid
        print(f"[account_events] STALE channel_links tag: {channel_name!r} → {aid!r}, "
              f"which is not a live account — messages dropped. Re-tag the channel "
              f"in the web app.")
        return None
    if channel_links.is_ignored(channel_name):
        return None
    try:
        import discord_in
        return discord_in.match_account(accounts, channel_name)
    except Exception as e:  # noqa: BLE001
        # Loud: a matcher that silently returns None drops a whole channel's
        # history from every donor timeline, which is invisible downstream.
        print(f"[account_events] channel→account match failed for {channel_name!r}: "
              f"{type(e).__name__}: {e}")
        return None


def _discord_events(accounts: pd.DataFrame) -> pd.DataFrame:
    if not CHANNEL_DIR.exists():
        return pd.DataFrame(columns=EVENT_COLS)
    rows = []
    unresolved: list[str] = []
    live_ids = set(accounts["account_id"]) if "account_id" in accounts.columns else set()
    for p in sorted(CHANNEL_DIR.glob("*.parquet")):
        df = pd.read_parquet(p)
        if df.empty:
            continue
        ch_name = str(df["channel_name"].iloc[0])
        aid = _resolve_channel(ch_name, accounts, live_ids)
        if not aid:
            unresolved.append(ch_name)
            continue
        for _, m in df.iterrows():
            rows.append({
                "event_id": f"discord:{m['message_id']}",
                "account_id": aid,
                "ts": m["ts"],
                "source": "discord",
                "channel": ch_name,
                "author": m.get("author", ""),
                "content": m.get("content", ""),
                "ref_id": str(m["message_id"]),
                "mailbox": "",                       # Discord has no inbox owner
            })
    if unresolved:
        # Say it plainly: these channels' messages reach no donor timeline at all.
        print(f"[account_events] {len(unresolved)} channel(s) not resolved to an account "
              f"(messages dropped): {', '.join(sorted(unresolved)[:12])}"
              + (" …" if len(unresolved) > 12 else ""))
    return pd.DataFrame(rows, columns=EVENT_COLS)


def _email_events() -> pd.DataFrame:
    """Email rows already carry matched_account_ids (set by link_profiles). One
    timeline event per (message, matched account)."""
    try:
        em = pd.read_parquet(datastore.path("emails"))
    except FileNotFoundError:
        return pd.DataFrame(columns=EVENT_COLS)
    rows = []
    for _, m in em.iterrows():
        aids = [a.strip() for a in str(m.get("matched_account_ids") or "").split(",") if a.strip()]
        if not aids:
            continue
        ts = pd.to_datetime(m.get("ts"), utc=True, errors="coerce")
        if pd.isna(ts):
            continue
        is_sent = bool(m.get("is_sent"))
        author = "Avanti (sent)" if is_sent else (str(m.get("sender_name") or "").strip()
                                                  or str(m.get("sender") or ""))
        subj = str(m.get("subject") or "").strip()
        snip = str(m.get("snippet") or "").strip()
        content = f"{subj} — {snip}".strip(" —")
        mid = str(m.get("message_id"))
        for aid in aids:
            rows.append({
                "event_id": f"email:{aid}:{mid}",
                "account_id": aid,
                "ts": ts.isoformat(),
                "source": "email",
                "channel": f"thread:{m.get('thread_id')}",
                "author": author,
                "content": content,
                "ref_id": mid,
                "mailbox": str(m.get("viewing_user") or ""),   # whose inbox this email arrived in
            })
    return pd.DataFrame(rows, columns=EVENT_COLS)


# Notes older than this never reach reconcile (its window is 90 days); keeping a little
# more costs nothing and lets the window slide without a rebuild gap.
NOTE_DAYS = 180
# One note can be a long pasted WhatsApp log. Reconcile keeps the newest 16k characters of
# an account's whole timeline, so one unbounded note could push every other source out.
NOTE_MAX_CHARS = 2000
REBUILT_SOURCES = ["discord", "email", "web", "whatsapp"]


def _is_person(user) -> bool:
    """A note typed by a person (an email address) rather than written by a job. The
    jobs' notes ('email-scan': "Last email 2026-08-10 (staff inbox)") are bookkeeping
    with no action in them, and there are many."""
    return "@" in str(user or "")


def _account_index(accounts: pd.DataFrame) -> tuple[set, dict]:
    """(live account ids, lower-cased account name -> id)."""
    if accounts is None or accounts.empty or "account_id" not in accounts.columns:
        return set(), {}
    live = set(accounts["account_id"].astype(str))
    by_name = {str(n).strip().lower(): str(a)
               for a, n in zip(accounts["account_id"], accounts.get("account_name", accounts["account_id"]))
               if str(n).strip()}
    return live, by_name


def contact_accounts(accounts: pd.DataFrame) -> dict:
    """contact_id -> (account_id, full_name) for live contacts on a live account.
    `contacts.account` holds the account NAME (it is a ref to accounts.account_name);
    an id there is accepted too. A contact on no account, or a dead one, is left out:
    the timeline is per account, so their notes and chats have nowhere to go.
    Read from the live database (live_db): the pipeline's own SQLite is an empty mirror."""
    live, by_name = _account_index(accounts)
    out = {}
    for c in live_db.rows("contacts"):
        if str(c.get("archived") or "") == "1":
            continue
        ref = str(c.get("account") or "").strip()
        aid = ref if ref in live else by_name.get(ref.lower())
        if aid:
            out[str(c["contact_id"])] = (aid, str(c.get("full_name") or "").strip())
    return out


def _note_events(accounts: pd.DataFrame, contacts: dict | None = None) -> pd.DataFrame:
    """Notes typed on account and contact pages, as timeline events (source=web).
    A contact note goes on its contact's account, prefixed with the contact's name so the
    model knows whom it concerns."""
    live, _ = _account_index(accounts)
    if contacts is None:
        contacts = contact_accounts(accounts)
    cut = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=NOTE_DAYS)
    rows = []

    def _add(aid, ts_raw, user, note, ref, label, prefix=""):
        text = str(note or "").strip()
        if not text or not _is_person(user):
            return
        ts = pd.to_datetime(ts_raw, utc=True, errors="coerce")
        if pd.isna(ts) or ts < cut:
            return
        rows.append({
            "event_id": f"web:{aid}:{ref}:{ts_raw}",
            "account_id": aid,
            "ts": ts.isoformat(),
            "source": "web",
            "channel": label,
            "author": str(user),
            "content": (prefix + text)[:NOTE_MAX_CHARS],
            "ref_id": f"{ref}:{ts_raw}",
            "mailbox": "",
        })

    for n in live_db.rows("donor_notes"):
        aid = str(n.get("account_id") or "")
        if aid in live:
            _add(aid, n.get("ts"), n.get("user"), n.get("note"), "account", "account note")
    for n in live_db.rows("contact_notes"):
        hit = contacts.get(str(n.get("contact_id") or ""))
        if hit:
            aid, full = hit
            _add(aid, n.get("ts"), n.get("user"), n.get("note"), str(n["contact_id"]),
                 f"contact note: {full}", f"[note on {full}] " if full else "")
    return pd.DataFrame(rows, columns=EVENT_COLS)


def run_build() -> None:
    """Rebuild every slice of account_events (Discord, email, notes, WhatsApp) and merge.
    Any other source a later step adds is kept as it was."""
    accounts = pd.read_parquet(datastore.path("accounts"))
    contacts = contact_accounts(accounts)
    disc = _discord_events(accounts)
    mail = _email_events()
    notes = _note_events(accounts, contacts)
    whatsapp_events.write_targets(contacts)
    wa = whatsapp_events.events(contacts)
    fresh = pd.concat([disc, mail, notes, wa], ignore_index=True)

    if Path(PATH).exists():
        prior = pd.read_parquet(PATH)
        kept = prior[~prior["source"].isin(REBUILT_SOURCES)]
        merged = pd.concat([kept, fresh], ignore_index=True)
    else:
        merged = fresh

    merged = merged.drop_duplicates(subset=["event_id"], keep="last")
    merged = merged.sort_values("ts").reset_index(drop=True)
    merged.to_parquet(PATH, index=False)
    n_acct = merged["account_id"].nunique() if not merged.empty else 0
    print(f"[account_events] {len(merged)} events across {n_acct} accounts "
          f"({len(disc)} discord, {len(mail)} email, {len(notes)} notes, {len(wa)} whatsapp)")


if __name__ == "__main__":
    run_build()
