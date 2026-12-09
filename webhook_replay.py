"""Replay protection for signed payment webhooks (today: Razorpay's /give/india/webhook).

A valid signature proves the payment provider wrote the body; it does not stop the same signed
body being delivered again, by the provider (Razorpay delivers at least once and resends any
event it got no 2xx for within 5 seconds) or by anyone who captured one. Processing a gift is
already idempotent (DON-RAZORPAY-<payment> is upserted), but the side effects around it, such
as receipts and the fundraiser organiser's email, should run once. So every delivery is
claimed here before it is processed:

  claim()   -> "new"  : first sight of this event: process it, then done() (or release() on
                        failure, so the provider's retry is processed rather than dropped)
               "done" : already processed: answer 2xx and do nothing, so the provider stops
               "busy" : another delivery of the same event is being processed right now:
                        answer non-2xx, so the provider retries after that one finishes

An event is the same event if EITHER its id (Razorpay's X-Razorpay-Event-Id header) or the
SHA-256 of its body has been seen. The header is not covered by the signature, so the body hash
is what stops a captured body being replayed under a fresh id; the id catches a resend whose
body differs.

too_old() refuses events created more than MAX_AGE ago. Razorpay retries a failed delivery for
24 hours from the event's creation and then disables the webhook, so nothing legitimate arrives
later than that; MAX_AGE leaves a wide margin above it. The money chain's razorpay_pull is the
backstop for anything a webhook misses.

Rows are kept (one small row per event). The table is created on first use, like donation_pan.
"""
from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone

import webdb

DDL = ("CREATE TABLE IF NOT EXISTS webhook_events ("
       "event_key TEXT PRIMARY KEY, source TEXT, body_sha TEXT, event TEXT, status TEXT, "
       "received_at TEXT, done_at TEXT)")
IDX = "CREATE UNIQUE INDEX IF NOT EXISTS webhook_events_body ON webhook_events (source, body_sha)"
MAX_AGE = 72 * 3600        # seconds; Razorpay's retries stop 24 h after the event is created
STALE_CLAIM = 600          # a "processing" claim this old is from a worker that died: take it over


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)
        c.execute(IDX)


def too_old(created_at, now: float | None = None) -> bool:
    """True if the event's created_at (epoch seconds) is older than MAX_AGE. A missing or
    unparseable value is not judged here (the event id / body hash still apply)."""
    try:
        ts = float(created_at)
    except (TypeError, ValueError):
        return False
    return ts > 0 and (now if now is not None else time.time()) - ts > MAX_AGE


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


def claim(source: str, event_id: str, body: bytes, event: str = "") -> tuple[str, str]:
    """(state, key): state is "new", "done" or "busy" (see the module docstring); key is the
    claim to pass to done() / release()."""
    ensure_table()
    sha = hashlib.sha256(body).hexdigest()
    event_id = (event_id or "").strip()
    key = f"{source}:{event_id}" if event_id else f"{source}:sha256:{sha}"
    now = time.time()
    with webdb._conn() as c:
        c.execute("BEGIN IMMEDIATE")   # one writer at a time, so two deliveries cannot both claim
        row = c.execute("SELECT event_key, status, received_at FROM webhook_events "
                        "WHERE event_key = ? OR (source = ? AND body_sha = ?)",
                        (key, source, sha)).fetchone()
        if row is None:
            c.execute("INSERT INTO webhook_events (event_key, source, body_sha, event, status, received_at, "
                      "done_at) VALUES (?,?,?,?,?,?,?)", (key, source, sha, event, "processing", _iso(now), ""))
            return "new", key
        if row["status"] == "done":
            return "done", row["event_key"]
        try:
            age = now - datetime.fromisoformat(row["received_at"]).timestamp()
        except (TypeError, ValueError):
            age = STALE_CLAIM + 1
        if age < STALE_CLAIM:
            return "busy", row["event_key"]
        c.execute("UPDATE webhook_events SET received_at = ? WHERE event_key = ?", (_iso(now), row["event_key"]))
        return "new", row["event_key"]


def done(key: str) -> None:
    with webdb._conn() as c:
        c.execute("UPDATE webhook_events SET status = 'done', done_at = ? WHERE event_key = ?",
                  (_iso(time.time()), key))


def release(key: str) -> None:
    """Processing failed: forget the claim, so the provider's retry is processed."""
    with webdb._conn() as c:
        c.execute("DELETE FROM webhook_events WHERE event_key = ? AND status = 'processing'", (key,))
