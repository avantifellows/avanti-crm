"""Per-mailbox Gmail sync health: is each connected inbox actually syncing?

A token file existing is not the same as a mailbox syncing. From 18 to 31 Oct 2026, 16 of the 18
connected mailboxes failed every nightly pull (the OAuth client secret had been rotated on 17 Oct)
while the CRM still showed them as connected, and nobody was told. The nightly connector check saw
it, but its alert email was sent from one of the broken mailboxes.

So this records, per stored token, whether it works, when it last worked and when its mail was last
pulled, and tells the owner once per breakage: a Discord DM, a banner in the CRM, and (through the
read-only `email_sync_status` table) a warning in the Avanti Claude connector.

Statuses:
  ok            the token refreshes and Gmail answers
  needs_reauth  Google refused the user's grant (revoked, expired, scope removed). Only the owner can
                fix it, by reconnecting at /auth: they get the DM and the banner.
  config_error  Google refused the CRM's own OAuth client (`invalid_client`). Reconnecting will not
                help; an admin fixes the client config. Shown to admins only.
  error         anything else (network, quota). Retried next run; admins only.
  stale         the token works but no Gmail pull has succeeded for STALE_DAYS: the pipeline is
                skipping this mailbox. Admins only.

Runs daily from connector_health (02:30 UTC, after the nightly 21:30 Gmail pull). /auth/callback marks a
mailbox ok the moment its owner reconnects, so the banner clears at once.

    ./venv/bin/python email_sync.py          # check every mailbox, record, notify
"""
from __future__ import annotations

import json
import os
import re
import traceback
from datetime import datetime, timezone

import requests

import email_common
import webdb
from connector_health import _token_slug as token_slug

AUTH_URL = os.environ.get("AVANTI_WEB_BASE_URL", "https://crm.avantifellows.org").rstrip("/") + "/auth"
STALE_DAYS = float(os.environ.get("AVANTI_EMAIL_STALE_DAYS", "3"))
DISCORD_API = "https://discord.com/api/v10"

DDL = ("CREATE TABLE IF NOT EXISTS email_sync_status ("
       "slug TEXT PRIMARY KEY, email TEXT, status TEXT, error TEXT, checked_at TEXT, "
       "last_ok_at TEXT, last_pull_at TEXT, broken_since TEXT, notified_at TEXT)")


def _ensure() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


def classify(exc: Exception) -> str:
    """Map a token/Gmail failure to a status. Only `needs_reauth` is the owner's to fix."""
    s = f"{type(exc).__name__}: {exc}"
    if "invalid_client" in s or "unauthorized_client" in s:
        return "config_error"
    if ("invalid_grant" in s or "invalid_scope" in s or "not refreshable" in s
            or "insufficientPermissions" in s or "ACCESS_TOKEN_SCOPE_INSUFFICIENT" in s):
        return "needs_reauth"
    return "error"


def _probe(token_path: str) -> str:
    """Refresh the token and ask Gmail who it is. Returns the mailbox address; raises on failure."""
    from googleapiclient.discovery import build
    svc = build("gmail", "v1", credentials=email_common.load_user_credentials(token_path),
                cache_discovery=False)
    return (svc.users().getProfile(userId="me").execute().get("emailAddress") or "").lower()


def _last_pull(slug: str) -> str:
    """End time of the last successful Gmail pull for this mailbox (the pull's watermark)."""
    try:
        with open(email_common._watermark_path(slug, "gmail")) as f:
            return f.read().strip()
    except OSError:
        return ""


def _age_days(iso: str, now: datetime) -> float | None:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (now - dt).total_seconds() / 86400.0


def _members_by_slug() -> dict:
    """token slug → team row, over every email on every team row."""
    out = {}
    for t in webdb.rows("team"):
        for e in re.split(r"[,\s]+", f"{t.get('email') or ''} {t.get('other_emails') or ''}"):
            if "@" in e:
                out.setdefault(token_slug(e.strip().lower()), dict(t, _email=e.strip().lower()))
    return out


def _row(slug: str) -> dict:
    with webdb._conn() as c:
        r = c.execute("SELECT * FROM email_sync_status WHERE slug=?", (slug,)).fetchone()
    return dict(r) if r else {}


def _save(r: dict) -> None:
    cols = ["slug", "email", "status", "error", "checked_at", "last_ok_at", "last_pull_at",
            "broken_since", "notified_at"]
    with webdb._conn() as c:
        c.execute(f"INSERT OR REPLACE INTO email_sync_status ({','.join(cols)}) "
                  f"VALUES ({','.join('?' * len(cols))})", [r.get(k) or "" for k in cols])


def dm_text(row: dict) -> str:
    since = (row.get("broken_since") or "")[:10]
    return (f"Your Gmail connection to the Avanti CRM ({row.get('email') or row['slug']}) stopped "
            f"working{' on ' + since if since else ''}, so the CRM can't see your donor email. "
            f"Reconnect in one click: {AUTH_URL}")


def send_dm(discord_id: str, text: str) -> bool:
    """DM one Discord user from the CRM's bot. Never posts from tests or staging (they share the
    prod bot token). Raises on a Discord error so the caller can log it and retry next run."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AVANTI_ENV") in ("staging", "test"):
        print(f"[email-sync] non-prod: not DMing {discord_id}: {text[:80]}")
        return False
    token = os.environ.get("AVANTI_DM_BOT_TOKEN") or os.environ.get("DISCORD_BOT_TOKEN")
    if not token:
        raise RuntimeError("no Discord bot token (AVANTI_DM_BOT_TOKEN / DISCORD_BOT_TOKEN)")
    h = {"Authorization": f"Bot {token}"}
    r = requests.post(f"{DISCORD_API}/users/@me/channels", json={"recipient_id": str(discord_id)},
                      headers=h, timeout=20)
    r.raise_for_status()
    r = requests.post(f"{DISCORD_API}/channels/{r.json()['id']}/messages", json={"content": text},
                      headers=h, timeout=20)
    r.raise_for_status()
    return True


def check_all(probe=_probe, now: datetime | None = None) -> list[dict]:
    """Check every stored token, record the result, and DM each owner whose mailbox newly needs
    reconnecting. Returns the recorded rows (plus `dm` = what happened to the notification)."""
    _ensure()
    now = now or datetime.now(timezone.utc)
    stamp = now.strftime("%Y-%m-%d %H:%M")
    members = _members_by_slug()
    out = []
    for path, slug in email_common.discover_user_tokens("token"):
        prev, member = _row(slug), members.get(slug) or {}
        r = dict(prev, slug=slug, checked_at=stamp, last_pull_at=_last_pull(slug))
        r["email"] = member.get("_email") or prev.get("email") or ""
        try:
            r["email"] = probe(path) or r["email"]
            r["status"], r["error"], r["last_ok_at"] = "ok", "", stamp
            age = _age_days(r["last_pull_at"], now) if r["last_pull_at"] else None
            if age is not None and age > STALE_DAYS:
                r["status"] = "stale"
                r["error"] = f"no successful Gmail pull for {age:.0f} days"
        except Exception as e:  # noqa: BLE001 — a failing mailbox is what we record
            r["status"], r["error"] = classify(e), f"{type(e).__name__}: {e}"[:300]
        if r["status"] == "ok":
            r["broken_since"] = r["notified_at"] = ""      # recovered: a later breakage notifies again
        elif not prev.get("broken_since") or prev.get("status") == "ok":
            r["broken_since"] = stamp
        if r["status"] == "needs_reauth" and not r.get("notified_at"):
            r["dm"] = "no discord id"
            if member.get("discord_id"):
                try:
                    if send_dm(member["discord_id"], dm_text(r)):
                        r["notified_at"], r["dm"] = stamp, "sent"
                    else:
                        r["dm"] = "skipped (non-prod)"
                except Exception as e:  # noqa: BLE001 — logged loud; retried next run
                    traceback.print_exc()
                    r["dm"] = f"failed: {type(e).__name__}: {str(e)[:120]}"
        _save(r)
        out.append(r)
        print(f"  {r['status']:13} {slug:28} last pull {r['last_pull_at'][:16] or '—':16} "
              f"{r['error'][:90]} {('DM ' + r['dm']) if r.get('dm') else ''}")
    return out


def save_token(email: str, creds) -> str:
    """Store the token /auth just got for `email` in GCS (the copy every puller reads) and mark the
    mailbox ok. Raises rather than letting the user believe they are connected when they are not.
    Returns the token slug."""
    if not creds.refresh_token:
        raise RuntimeError("Google returned no refresh token")
    from google.cloud import storage
    slug = token_slug(email)
    info = json.loads(creds.to_json())
    granted = creds.granted_scopes
    if granted:   # what the user ticked on Google's screen, not everything we asked for
        info["scopes"] = granted.split() if isinstance(granted, str) else list(granted)
    storage.Client().bucket(os.environ["AVANTI_GCS_BUCKET"]).blob(
        f"tokens/token_{slug}.json").upload_from_string(json.dumps(info), content_type="application/json")
    mark_ok(email)
    return slug


def mark_ok(email: str) -> None:
    """The owner just reconnected at /auth: clear their breakage so the banner goes at once."""
    _ensure()
    slug, stamp = token_slug(email), webdb.now_iso()
    r = dict(_row(slug), slug=slug, email=email.lower(), status="ok", error="", checked_at=stamp,
             last_ok_at=stamp, broken_since="", notified_at="")
    _save(r)


def banner_for(emails) -> dict | None:
    """The signed-in member's broken mailbox, if any, for the CRM banner. Only `needs_reauth`:
    the other statuses are not something reconnecting fixes."""
    if not webdb.has_table("email_sync_status"):
        return None
    slugs = sorted({token_slug(e) for e in emails if e})
    if not slugs:
        return None
    with webdb._conn() as c:
        r = c.execute(f"SELECT email, slug, broken_since, error FROM email_sync_status WHERE "
                      f"status='needs_reauth' AND slug IN ({','.join('?' * len(slugs))}) "
                      f"ORDER BY broken_since LIMIT 1", slugs).fetchone()
    return dict(r, auth_url=AUTH_URL) if r else None


def emailSyncStatus(user):
    """Admin: every connected mailbox — status, last successful check, last pull, the error."""
    import contact_phones
    contact_phones._require_admin(user)
    _ensure()
    names = {s: m.get("name") or "" for s, m in _members_by_slug().items()}
    with webdb._conn() as c:
        rows = [dict(r, name=names.get(r["slug"], "")) for r in c.execute(
            "SELECT * FROM email_sync_status ORDER BY CASE status WHEN 'ok' THEN 1 ELSE 0 END, slug")]
    return {"rows": rows, "stale_days": STALE_DAYS}


if __name__ == "__main__":
    print(json.dumps(check_all(), indent=2, default=str))
