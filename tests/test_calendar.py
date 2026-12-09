"""GCal capture: event→grant matcher, ingest → grant_meetings, and the connect/decline."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import os
from datetime import datetime, timedelta, timezone

import pytest

import calendar_match
import server
import webdb

# Dates relative to now, so "future/past" assertions never rot on a fixed calendar date.
_FUT = (datetime.now(timezone.utc) + timedelta(days=30))
_PAST = (datetime.now(timezone.utc) - timedelta(days=30))
FUT_START, FUT_END = _FUT.strftime("%Y-%m-%dT10:00:00+00:00"), _FUT.strftime("%Y-%m-%dT11:00:00+00:00")
PAST_START, PAST_END = _PAST.strftime("%Y-%m-%dT10:00:00+00:00"), _PAST.strftime("%Y-%m-%dT11:00:00+00:00")


# ---- pure matcher ----
DOM = {"example.org": "ACC-A"}
POC = {"ravi@avantifellows.org": "RV"}


def test_match_requires_both_funder_and_poc():
    grants = {"ACC-A": [{"grant_id": "G1", "ops_poc": "RV", "fr_poc": "AS"}]}
    ev = {"organizer": "steve@example.org",
          "attendees": [{"email": "steve@example.org"}, {"email": "ravi@avantifellows.org"}]}
    assert calendar_match.match_event(ev, DOM, grants, POC) == {"account_id": "ACC-A", "grant_id": "G1"}
    assert calendar_match.match_event({"attendees": [{"email": "steve@example.org"}]}, DOM, grants, POC) is None      # funder only
    assert calendar_match.match_event({"attendees": [{"email": "ravi@avantifellows.org"}]}, DOM, grants, POC) is None  # poc only


def test_match_prefers_grant_whose_poc_is_on_the_invite():
    grants = {"ACC-A": [{"grant_id": "G1", "ops_poc": "ZZ", "fr_poc": "ZZ"},
                        {"grant_id": "G2", "ops_poc": "RV", "fr_poc": "AS"}]}
    ev = {"attendees": [{"email": "s@example.org"}, {"email": "ravi@avantifellows.org"}]}
    assert calendar_match.match_event(ev, DOM, grants, POC)["grant_id"] == "G2"


def test_avanti_staff_never_count_as_the_funder():
    """ACC-AFUSA owns avantifellowsusa.org, so an AF USA staff address was both the funder and
    the PoC: every internal AF USA meeting matched an AF USA grant and became a task."""
    dom = {**DOM, "avantifellowsusa.org": "ACC-AFUSA"}
    poc = {**POC, "meera@avantifellowsusa.org": "DV"}
    grants = {"ACC-AFUSA": [{"grant_id": "AFU-1", "ops_poc": "DV", "fr_poc": "DV"}],
              "ACC-A": [{"grant_id": "G1", "ops_poc": "RV", "fr_poc": "AS"}]}
    town_hall = {"summary": "HR | Townhall", "organizer": "meera@avantifellowsusa.org",
                 "attendees": [{"email": "meera@avantifellowsusa.org"}, {"email": "ravi@avantifellows.org"}]}
    assert calendar_match.match_event(town_hall, dom, grants, poc) is None
    # a real funder on the same invite still matches the funder, not AF USA
    with_funder = {**town_hall, "attendees": town_hall["attendees"] + [{"email": "s@example.org"}]}
    assert calendar_match.match_event(with_funder, dom, grants, poc) == {"account_id": "ACC-A", "grant_id": "G1"}


# ---- ingest → grant_meetings (crm_full: ACC-EXAMPLE + grant GR-1 fr_poc AS + team AS) ----
def _ev(eid, start, end, accepted=True):
    return {"id": eid, "summary": "Example review", "description": "agenda",
            "start": start, "end": end, "organizer": "steve@example.org",
            "attendees": [{"email": "steve@example.org", "responseStatus": "accepted" if accepted else "needsAction"},
                          {"email": "owner@avantifellows.org", "responseStatus": "accepted"}]}


def test_ingest_creates_and_updates_gcal_meeting(crm_full):
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"domain": "example.org"})
    res = server._ingest_events("system", [_ev("E1", FUT_START, FUT_END)])
    assert res["upserted"] == 1
    m = webdb.one("grant_meetings", "meeting_id", "gcal:E1")
    assert m["grant_id"] == "GR-1" and m["source"] == "gcal" and m["status"] == "scheduled"   # future
    # re-run updates, doesn't duplicate
    server._ingest_events("system", [_ev("E1", FUT_START, FUT_END)])
    assert len([x for x in webdb.rows("grant_meetings") if x["meeting_id"] == "gcal:E1"]) == 1


def test_ingest_marks_past_accepted_as_held(crm_full):
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"domain": "example.org"})
    server._ingest_events("system", [_ev("E2", PAST_START, PAST_END)])
    assert webdb.one("grant_meetings", "meeting_id", "gcal:E2")["status"] == "held"


def test_ingest_skips_unmatched(crm_full):
    # attendees from a domain no account owns → no funder signal → nothing ingested
    ev = {"id": "E3", "start": "2026-07-01T10:00:00+00:00", "end": "2026-07-01T11:00:00+00:00",
          "attendees": [{"email": "x@randomvendor.example"}, {"email": "owner@avantifellows.org"}]}
    assert server._ingest_events("system", [ev])["upserted"] == 0


# ---- connect / decline ----
def test_revoke_gmail_admin_only_and_removes_local(crm_full):
    with pytest.raises(PermissionError):
        server.revokeGmail("viewer@avantifellows.org", "x@gmail.com")
    os.makedirs("tokens", exist_ok=True)
    slug = server._token_slug("test.revoke@gmail.com")
    p = f"tokens/token_{slug}.json"
    open(p, "w").write("{}")
    res = server.revokeGmail(crm_full.user, "test.revoke@gmail.com")
    assert res["ok"] and "local" in res["removed"] and not os.path.exists(p)


def test_decline_calendar_remembers_and_stops_prompt(crm_full):
    u = crm_full.user
    assert server._gcal_decided(u) is False
    assert server.webBootstrap(u)["calendar_prompt"] is True       # undecided + not connected → prompt
    server.declineCalendar(u)
    assert server._gcal_decided(u) is True
    assert server.webBootstrap(u)["calendar_prompt"] is False      # decided → no nag
