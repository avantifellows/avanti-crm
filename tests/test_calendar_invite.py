"""Invites sent from the calendar: attendee resolution (team initials → emails, pass-through
emails, dedup) and the graceful no-token path. The Google API call itself isn't
unit-tested (needs a live per-user token with calendar.events)."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_cal_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
webdb.ensure_schema()
import server  # noqa: E402


def test_resolve_attendees():
    webdb.insert("team", {"initials": "VG", "name": "Asha",
                          "email": "asha@avantifellows.org", "active": "1"})
    webdb.insert("team", {"initials": "SP", "name": "Ravi",
                          "email": "ravi@avantifellows.org", "active": "1"})
    out = server._resolve_attendee_emails(["VG", "sp", "extern@xcom.test", "VG", "ZZ", ""])
    assert out == ["asha@avantifellows.org", "ravi@avantifellows.org", "extern@xcom.test"], \
        "initials map (case-insensitive), emails pass through, deduped, unknown/blank dropped"


def test_invite_without_token_is_graceful(monkeypatch):
    # No token file for this user → a clear error, never a crash.
    monkeypatch.setattr(server, "_token_slug", lambda e: "nobody-xyz")
    r = server.sendCalendarInvite("nobody@avantifellows.org",
                                  {"title": "x", "start": "2026-07-01T10:00:00", "attendees": ["VG"]})
    assert "error" in r and "Connect" in r["error"]


def test_calendar_write_scope_in_oauth():
    assert server.CALENDAR_WRITE_SCOPE in server.GMAIL_SCOPES
