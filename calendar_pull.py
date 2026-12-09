"""Pull each authorised user's Google Calendar events to data/calendar_*.json.

Twin of gmail_pull.py: same per-user OAuth tokens (token_<slug>.json — the calendar
scope rides the bundled Google connect), same EmailEngine registry shape. Writes a
JSON dump of events (with attendees + responseStatus) that calendar_match + the
web-process ingest turn into grant_meetings rows. Network only — no DB writes here.

CLI:
  --days N            window length if --start not given (default 60; looks back AND
                      ~30 days forward to catch upcoming meetings)
  --start YYYY-MM-DD  inclusive
  --end   YYYY-MM-DD  exclusive
  --since-last-run    start from the latest existing dump per user
"""

import argparse
import glob
import json
import os
import sys
from datetime import datetime, timedelta, timezone

from googleapiclient.discovery import build

from email_common import slug
from email_common import discover_user_tokens as _discover_user_tokens
from email_common import load_user_credentials
from email_common import latest_pull_date_for as _latest_pull_date_for

DATA_DIR = "data"
FILE_PREFIX = "calendar"


def discover_user_tokens() -> list[tuple[str, str]]:
    """The bundled Google token (token_<slug>.json) — calendar rides the same token."""
    return _discover_user_tokens("token")


def connect(token_path: str):
    """Calendar API client from a stored token. A token without the calendar scope
    builds fine but its API calls 403 — the caller treats that as a per-user error."""
    return build("calendar", "v3", credentials=load_user_credentials(token_path))


def _simplify(ev: dict) -> dict:
    start = ev.get("start", {}) or {}
    end = ev.get("end", {}) or {}
    return {
        "id": ev.get("id", ""),
        "summary": ev.get("summary", ""),
        "description": (ev.get("description", "") or "")[:2000],
        "status": ev.get("status", ""),
        "start": start.get("dateTime") or start.get("date") or "",
        "end": end.get("dateTime") or end.get("date") or "",
        "organizer": (ev.get("organizer", {}) or {}).get("email", ""),
        "attendees": [{"email": a.get("email", ""), "name": a.get("displayName", ""),
                       "responseStatus": a.get("responseStatus", "")}
                      for a in (ev.get("attendees") or []) if a.get("email")],
        "updated": ev.get("updated", ""),
    }


def pull(svc, label: str, start: datetime, end: datetime) -> int:
    """Fetch events in [start, end) from the user's primary calendar, write one JSON
    dump, return the event count. singleEvents expands recurring meetings."""
    events, page_token = [], None
    while True:
        resp = svc.events().list(
            calendarId="primary", timeMin=start.isoformat(), timeMax=end.isoformat(),
            singleEvents=True, orderBy="startTime", maxResults=2500,
            pageToken=page_token).execute()
        events.extend(_simplify(e) for e in resp.get("items", []))
        page_token = resp.get("nextPageToken")
        if not page_token:
            break
    os.makedirs(DATA_DIR, exist_ok=True)
    stamp = start.strftime("%Y%m%d")
    path = os.path.join(DATA_DIR, f"{FILE_PREFIX}_{label}_{stamp}.json")
    with open(path, "w") as f:
        json.dump({"user": label, "events": events}, f)
    return len(events)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--since-last-run", action="store_true")
    args = ap.parse_args(argv)

    now = datetime.now(timezone.utc)
    # default window: look back `days` and ~30 days ahead (upcoming meetings to nudge)
    default_start = now - timedelta(days=args.days)
    end = (datetime.fromisoformat(args.end).replace(tzinfo=timezone.utc)
           if args.end else now + timedelta(days=30))

    tokens = discover_user_tokens()
    if not tokens:
        print("[calendar_pull] no tokens found", file=sys.stderr)
        return 0
    total = 0
    for token_path, label in tokens:
        if args.start:
            start = datetime.fromisoformat(args.start).replace(tzinfo=timezone.utc)
        elif args.since_last_run:
            last = _latest_pull_date_for(label, FILE_PREFIX)
            start = (datetime.fromisoformat(last).replace(tzinfo=timezone.utc)
                     if last else default_start)
        else:
            start = default_start
        try:
            n = pull(connect(token_path), label, start, end)
            total += n
            print(f"[calendar_pull] {label}: {n} events")
        except Exception as e:  # noqa: BLE001
            print(f"[calendar_pull] {label} skipped: {e}", file=sys.stderr)
    return total


if __name__ == "__main__":
    raise SystemExit(0 if main() is not None else 1)
