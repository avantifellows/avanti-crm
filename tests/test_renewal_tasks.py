"""A renewal falls due 180 days before the grant ends, and its FR POC gets one task (Akshay,
22 Dec 2026). renewal_tasks.py; dates are relative to today, so the tests hold on any day."""
from __future__ import annotations

import datetime as dt
import pathlib
import re

import pytest

import flag_tasks
import giving_stages
import grant_renewals
import renewal_tasks

from tests.conftest import USER

TODAY = dt.date.today()
ROOT = pathlib.Path(__file__).parent.parent


def _d(days):
    return (TODAY + dt.timedelta(days=days)).isoformat()


@pytest.fixture
def db(crm_full):
    import webdb
    now = webdb.now_iso()
    webdb.insert("team", {"team_id": "TM-FR", "name": "Asha Example", "initials": "AE", "email": "asha@example.org",
                          "active": "1"})
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation",
                              "fr_poc": "TM-FR", "created_by": "t", "created_at": now})
    return webdb


def _grant(webdb, gid, days, name="Science labs", **kw):
    webdb.insert("grants", {"grant_id": gid, "account": "Acme Trust", "grant_name": name, "status": "Signed",
                            "entity": "AF India", "currency": "INR", "start_date": _d(days - 365), "end_date": _d(days),
                            "created_by": "t", "created_at": webdb.now_iso(), **kw})


def _mine(webdb):
    return [t for t in webdb.rows("tasks") if t.get("created_by") == renewal_tasks.USER]


def test_the_window_is_180_days_everywhere():
    assert grant_renewals.RENEW_WINDOW_DAYS == 180
    end = dt.date(2027, 3, 31)
    assert grant_renewals.in_window(end, dt.date(2026, 10, 2)) and not grant_renewals.in_window(end, dt.date(2026, 10, 1))
    js = (ROOT / "apps_script" / "modules" / "committed_renewal.js").read_text()
    assert int(re.search(r"var _CR_DAYS=(\d+);", js).group(1)) == grant_renewals.RENEW_WINDOW_DAYS


def test_a_grant_joins_the_renewals_list_180_days_before_it_ends():
    g = {"grant_id": "G", "grant_name": "Labs", "status": "Signed", "entity": "AF India", "account": "Acme Trust",
         "end_date": "2027-03-31"}
    acct = [{"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation"}]
    for day, there in ((dt.date(2026, 10, 1), False), (dt.date(2026, 10, 2), True)):
        out = {"AF India": {"grants": []}}
        real = giving_stages.giving_export.year_of
        giving_stages.giving_export.year_of = lambda ent, back: 27
        try:
            giving_stages.grant_stages(out, [g], acct, 0, today=day)
        finally:
            giving_stages.giving_export.year_of = real
        assert bool(out["AF India"]["renewals"]) is there, day


def test_one_task_for_the_fr_poc_when_the_renewal_falls_due(db):
    _grant(db, "GR-DUE", 60)
    _grant(db, "GR-FAR", 300, name="Later")
    dry = renewal_tasks.create(dry_run=True)
    assert [r["grant_id"] for r in dry["made"]] == ["GR-DUE"] and not _mine(db), "a dry run writes nothing"
    renewal_tasks.run()
    [t] = _mine(db)
    assert (t["assignee"], t["account"], t["grant"], t["status"]) == ("TM-FR", "Acme Trust", "Science labs", "Open")
    assert t["title"].startswith("Renew Science labs: ends ") and t["deadline"] == _d(60)
    assert t["flag_code"] == renewal_tasks.CODE and "GR-DUE" in t["notes"]
    assert renewal_tasks.run()["made"] == 0 and len(_mine(db)) == 1, "the next night makes no second one"


def test_a_started_renewal_is_on_the_list_but_gets_no_task(db):
    _grant(db, "GR-DUE", 60)
    _grant(db, "GR-NEXT", 425, name="Labs next year", status="In conversation", renews_grant_id="GR-DUE")
    assert "GR-DUE" not in renewal_tasks.due_grants()
    assert renewal_tasks.run()["made"] == 0 and not _mine(db)


def test_setting_the_renewal_field_closes_the_task_and_undo_reopens_it(db):
    _grant(db, "GR-DUE", 60)
    renewal_tasks.run()
    task = lambda: _mine(db)[0]  # noqa: E731
    made = grant_renewals.setRenewalStatus(USER, "GR-DUE", "created")
    assert task()["status"] == "Done" and "Renewal grant created" in task()["close_note"]
    assert renewal_tasks.run()["made"] == 0
    grant_renewals.setRenewalStatus(USER, "GR-DUE", "required")
    assert task()["status"] == "Open" and not task()["close_note"]
    grant_renewals.setRenews(USER, made["renewal_id"], "GR-DUE")          # linked from the new grant's side
    renewal_tasks.settle()
    assert task()["status"] == "Done", "the nightly step catches it"
    grant_renewals.setRenewalStatus(USER, "GR-DUE", "required")
    grant_renewals.setRenewalStatus(USER, "GR-DUE", "not_needed")
    assert task()["status"] == "Cancelled" and task()["close_note"] == "No renewal needed"


def test_a_task_a_person_closed_stays_closed(db):
    _grant(db, "GR-DUE", 60)
    renewal_tasks.run()
    flag_tasks.closeTask(USER, _mine(db)[0]["task_id"], "done_elsewhere", "Spoke to them")
    assert renewal_tasks.run() == {"made": 0, "settled": 0, "had": 1, "covered": 0, "off": 0, "no_owner": []}
    assert _mine(db)[0]["status"] == "Done"


def test_no_task_when_someone_is_already_on_it_or_the_flag_is_off(db):
    import flag_suppressions
    _grant(db, "GR-A", 60, name="Labs")
    _grant(db, "GR-B", 60, name="Scholarships")
    db.insert("tasks", {"task_id": "T-1", "title": "Send the renewal proposal", "account": "Acme Trust", "grant": "Labs",
                        "status": "Open", "created_by": "t", "created_at": db.now_iso()})
    flag_suppressions.dontFlag(USER, "GR-B", renewal_tasks.CODE, note="Agreed on the call")
    out = renewal_tasks.create()
    assert not out["made"] and (out["covered"], out["off"]) == (1, 1)


def test_the_renewal_grants_own_renewal_gets_its_own_task(db):
    """startRenewal copies the grant's name, and a task names its grant by name: next year's grant
    must not be read as having had this year's task."""
    _grant(db, "GR-OLD", 20)
    renewal_tasks.run()
    _grant(db, "GR-NEW", 90, renews_grant_id="GR-OLD")
    out = renewal_tasks.run()
    assert out["made"] == 1 and out["settled"] == 1
    assert sorted((re.search(r"Grant (\S+)\.", t["notes"]).group(1), t["status"]) for t in _mine(db)) == \
        [("GR-NEW", "Open"), ("GR-OLD", "Done")]


def test_the_nightly_chain_runs_it():
    import housekeeping
    assert "renewal_tasks" in housekeeping.STEPS
    chain = (ROOT / "vm" / "cron" / "chains" / "nightly.sh").read_text()
    assert chain.count("renewal_tasks") == 2, "in the step list, and as a housekeeping step"
