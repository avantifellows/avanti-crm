"""Grant update-meeting lane + RPCs (Part II §2).

Seeds meetings relative to today via the crm_full fixture (which stands up the
grant_meetings table) and pins: prep task (≤7d out), review/"did it happen" task
(overdue, un-logged), held meetings drop off, and saveMeeting/setMeetingStatus.
"""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
import webdb

TODAY = date.today()


def _meet(mid, days, status="scheduled"):
    webdb.insert("grant_meetings", {
        "meeting_id": mid, "grant_id": "GR-1", "account_id": "ACC-EXAMPLE",
        "scheduled_on": (TODAY + timedelta(days=days)).isoformat(), "status": status,
        "held_on": "", "owner": "AS", "source": "manual", "title": "Q review",
        "notes": "", "created_by": "test", "created_at": webdb.now_iso()})


def test_meeting_lane_prep_and_review(crm_full):
    _meet("MTG-prep", 3)            # 3 days out → prep
    _meet("MTG-review", -2)         # 2 days ago, still scheduled → review
    _meet("MTG-future", 60)         # far out → in the list, but not near-term
    _meet("MTG-held", -5, "held")   # logged → never surfaces
    items = server._meeting_items(None)
    by_id = {i["task_id"]: i for i in items}
    assert "MTG-MTG-prep" in by_id and "Prep + send invite" in by_id["MTG-MTG-prep"]["text"]
    assert "MTG-MTG-review" in by_id and "Did the" in by_id["MTG-MTG-review"]["text"]
    assert by_id["MTG-MTG-prep"]["near_term"] and by_id["MTG-MTG-review"]["near_term"]
    # A meeting past its prep window is RETURNED and flagged, not dropped: the Tasks page
    # is meant to be the one place every pending task is visible, and it hides these
    # behind "Later dates too" rather than never receiving them (it used to show only on
    # the account page). The badge still counts near-term only.
    assert "MTG-MTG-future" in by_id and by_id["MTG-MTG-future"]["near_term"] is False
    assert "Upcoming" in by_id["MTG-MTG-future"]["text"]
    assert "MTG-MTG-held" not in by_id        # held never surfaces
    assert all(i["owner"] == "AS" for i in items)   # ops_poc fallback to fr_poc


def test_meeting_lane_account_page_shows_future(crm_full):
    _meet("MTG-future", 60)
    items = server._meeting_items("ACC-EXAMPLE")     # the grant/account page
    assert any("Upcoming" in i["text"] for i in items)   # future shown on the page


def test_a_far_off_meeting_does_not_light_the_needs_badge(crm_full):
    """It is visible on Tasks (behind the toggle) and on the account page, but "there is
    something to do here" must stay false — otherwise a badge lights for months."""
    before = server.getNeedsCounts(crm_full.user).get("ACC-EXAMPLE", 0)
    _meet("MTG-future", 60)
    assert server.getNeedsCounts(crm_full.user).get("ACC-EXAMPLE", 0) == before, \
        "a meeting two months out is not something to do today"
    _meet("MTG-soon", 2)
    assert server.getNeedsCounts(crm_full.user).get("ACC-EXAMPLE", 0) == before + 1
    listed = {t["task_id"] for t in server.getTodos(crm_full.user, "ACC-EXAMPLE")["items"]}
    assert {"MTG-MTG-future", "MTG-MTG-soon"} <= listed, "both are still listed"


def test_meetings_flow_into_get_todos(crm_full):
    _meet("MTG-prep", 2)
    stores = {t.get("store") for t in server.getTodos(crm_full.user)["items"]}
    assert "meeting" in stores


def test_save_and_set_status(crm_full):
    res = server.saveMeeting(crm_full.user, {"grant_id": "GR-1",
                                             "scheduled_on": (TODAY + timedelta(days=4)).isoformat(),
                                             "title": "Kickoff"})
    assert res["ok"]
    mid = res["meeting_id"]
    got = server.getGrantMeetings(crm_full.user, "GR-1")
    assert any(m["meeting_id"] == mid and m["title"] == "Kickoff" for m in got)
    assert server.setMeetingStatus(crm_full.user, mid, "held")["ok"]
    held = next(m for m in server.getGrantMeetings(crm_full.user, "GR-1") if m["meeting_id"] == mid)
    assert held["status"] == "held" and held["held_on"]


def test_grantless_meeting_attaches_to_account(crm_full):
    """A 1:1 with an individual who has no grant (e.g. an HNI we've just met) saves
    against the account directly and surfaces in that account's Meetings list."""
    res = server.saveMeeting(crm_full.user, {"account_id": "ACC-IND-VIVEK",
                                             "scheduled_on": (TODAY + timedelta(days=1)).isoformat(),
                                             "title": "Coffee with Vivek", "notes": "Warm."})
    assert res["ok"]
    mid = res["meeting_id"]
    row = webdb.one("grant_meetings", "meeting_id", mid)
    assert row["grant_id"] == "" and row["account_id"] == "ACC-IND-VIVEK"
    assert row["owner"] == "AS"                       # falls back to the editor's initials
    mtgs = server.getDonorFull(crm_full.user, "ACC-IND-VIVEK")["meetings"]
    assert any(m["meeting_id"] == mid and m["title"] == "Coffee with Vivek" for m in mtgs)


def test_meeting_requires_grant_or_account(crm_full):
    """Neither grant_id nor account_id → refuse, don't create an orphan row."""
    import pytest
    with pytest.raises(ValueError):
        server.saveMeeting(crm_full.user, {"scheduled_on": TODAY.isoformat(), "title": "orphan"})


def test_meeting_dismiss_hides_and_survives_calendar_repull(crm_full):
    _meet("MTG-gcal", 5)
    # appears on the account page meetings list before dismissal
    pre = server.getDonorFull("u@x.example.org", "ACC-EXAMPLE")["meetings"]
    assert any(m["meeting_id"] == "MTG-gcal" for m in pre)
    # dismiss it → hidden from the account page
    server.setMeetingDismissed("u@x.example.org", "MTG-gcal", True)
    post = server.getDonorFull("u@x.example.org", "ACC-EXAMPLE")["meetings"]
    assert not any(m["meeting_id"] == "MTG-gcal" for m in post)
    # a calendar re-pull updates status/title/dates but NOT the dismissed flag → stays hidden
    webdb.update_fields("grant_meetings", "meeting_id", "MTG-gcal",
                        {"status": "scheduled", "title": "Q review (updated)", "scheduled_on": "2026-09-01"})
    again = server.getDonorFull("u@x.example.org", "ACC-EXAMPLE")["meetings"]
    assert not any(m["meeting_id"] == "MTG-gcal" for m in again)
    assert webdb.one("grant_meetings", "meeting_id", "MTG-gcal")["dismissed"] == "1"


def test_a_dismissed_meeting_is_not_a_task(crm_full):
    """setMeetingDismissed promised to stick across the nightly re-pull, and the account page
    honoured it — but the task builder never read the flag, so a dismissed Town Hall came
    back as a task every night (the AF USA ops lead, 2026-10-05)."""
    _meet("MTG-dismissed", -2)
    server.setMeetingDismissed(crm_full.user, "MTG-dismissed")
    assert "MTG-MTG-dismissed" not in {i["task_id"] for i in server._meeting_items(None)}
    server.setMeetingDismissed(crm_full.user, "MTG-dismissed", False)      # un-dismiss restores it
    assert "MTG-MTG-dismissed" in {i["task_id"] for i in server._meeting_items(None)}


def test_the_meeting_lane_reads_accounts_once_not_per_meeting(crm_full, monkeypatch):
    """Profiled on prod (Nov 2026): every meeting rebuilt the account→owner map, 24 reads of
    the accounts table, 0.74 s of the Giving badges' 1.9 s."""
    for i in range(5):
        _meet(f"MTG-n{i}", i)
    real, reads = server._rows, []
    monkeypatch.setattr(server, "_rows", lambda t: reads.append(t) or real(t))
    items = server._meeting_items(None)
    assert len(items) >= 5 and all(i["owner"] == "AS" for i in items)
    assert reads.count("accounts") == 1
