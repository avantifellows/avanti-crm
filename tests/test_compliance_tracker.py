"""Compliance Tracker: one row per compliance obligation across the tracked grants.

Locks the rules in docs/compliance-tracker/decisions.md + architecture.md:
  • which grants' obligations appear (committed; ended only while something is still open),
  • account-level rows appear once, not once per grant,
  • frequency comes from the series spacing, else the report type, else One-off,
  • state is derived from status + deadline with the Tasks page's 14-day lead,
  • the Owner is the donor's FR owner (the account's FR POC),
  • proof of submission is validated in setReportingStatus (folder links refused).
"""
import datetime as dt

import pytest

import compliance
import webdb

TODAY = dt.date.today()


def _d(days: int) -> str:
    return (TODAY + dt.timedelta(days=days)).isoformat()


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db)
    webdb.ensure_schema()
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A",
                              "fr_poc": "FR1", "archived": ""})
    yield db


def _grant(**kw):
    g = {"grant_id": "G1", "account": "Donor A", "grant_name": "Grant", "status": "Signed",
         "entity": "AF India", "currency": "INR", "archived": "", "ops_poc": "OPS1"}
    g.update(kw)
    webdb.insert("grants", g)
    return g


_n = [0]


def _report(**kw):
    _n[0] += 1
    r = {"reporting_id": f"R{_n[0]}", "grant_id": "G1", "account_id": "ACC-A",
         "report_type": "Narrative", "deadline": _d(60), "status": "open", "series_id": ""}
    r.update(kw)
    webdb.insert("reporting_timelines", r)
    return r


def _rows():
    return {r["reporting_id"]: r for r in compliance.getComplianceTracker("test")["rows"]}


def test_only_tracked_grants_contribute():
    _grant(grant_id="SIGNED", status="Signed")
    _grant(grant_id="PIPE", status="Sent")
    _grant(grant_id="BIN", status="Signed", archived="1")
    _grant(grant_id="ENDED", status="Grant Complete / Ended")
    a = _report(grant_id="SIGNED")
    b = _report(grant_id="PIPE")
    c = _report(grant_id="BIN")
    open_final = _report(grant_id="ENDED", report_type="Utilization Certificate (Audited)")
    settled = _report(grant_id="ENDED", status="done")
    orphan = _report(grant_id="NO-SUCH-GRANT")
    got = _rows()
    assert a["reporting_id"] in got and open_final["reporting_id"] in got
    for gone in (b, c, settled, orphan):
        assert gone["reporting_id"] not in got


def test_grant_status_matched_loosely_and_old_closed_spelling_counts_as_ended():
    """"closed" is the pre-rename spelling of Grant Complete / Ended; case and stray spaces
    don't matter. An ended grant keeps its open items and drops its done ones."""
    _grant(grant_id="OLD", status="closed")
    _grant(grant_id="LOWER", status=" signed ")
    open_final = _report(grant_id="OLD", report_type="Utilization Certificate (Audited)")
    settled = _report(grant_id="OLD", status="done")
    live = _report(grant_id="LOWER")
    got = _rows()
    assert open_final["reporting_id"] in got and live["reporting_id"] in got
    assert settled["reporting_id"] not in got
    assert got[open_final["reporting_id"]]["grant_status"] == "Grant Complete / Ended"


def test_account_level_row_appears_once_and_flagged():
    _grant(grant_id="G1")
    _grant(grant_id="G2")
    r = _report(grant_id="", account_id="ACC-A")
    got = [x for x in compliance.getComplianceTracker("test")["rows"]
           if x["reporting_id"] == r["reporting_id"]]
    assert len(got) == 1
    assert got[0]["account_level"] is True and got[0]["account"] == "Donor A"


def test_frequency_from_series_spacing_with_occurrence():
    _grant()
    ids = [_report(series_id="S1", deadline=f"2027-0{m}-15")["reporting_id"] for m in (1, 4, 7)]
    got = _rows()
    assert [got[i]["frequency"] for i in ids] == ["Quarterly"] * 3
    assert [got[i]["occurrence"] for i in ids] == ["1 of 3", "2 of 3", "3 of 3"]


def test_frequency_falls_back_to_type_then_one_off():
    _grant()
    q = _report(report_type="Quarterly Company Certified UC")
    m = _report(report_type="Month Program Update")
    h = _report(report_type="Half-yearly report")
    o = _report(report_type="Narrative")
    got = _rows()
    assert got[q["reporting_id"]]["frequency"] == "Quarterly"
    assert got[m["reporting_id"]]["frequency"] == "Monthly"
    assert got[h["reporting_id"]]["frequency"] == "Half-yearly"
    assert got[o["reporting_id"]]["frequency"] == "One-off"


def test_state_is_derived_from_status_and_deadline():
    _grant()
    rows = {
        "overdue": _report(deadline=_d(-1)),
        "due_soon": _report(deadline=_d(compliance.DUE_SOON_DAYS)),
        "open": _report(deadline=_d(compliance.DUE_SOON_DAYS + 1)),
        "done": _report(deadline=_d(-30), status="done"),
        "dismissed": _report(deadline=_d(-30), status="dismissed"),
        "no_date": _report(deadline=""),
    }
    got = _rows()
    for want, r in rows.items():
        assert got[r["reporting_id"]]["state"] == want, want


def test_owner_is_the_donors_fr_owner():
    """The Owner is the account's FR POC — for grant rows (through _grant_fr_poc), for
    account-level rows, and whatever the report type is. No per-item guess any more."""
    _grant()
    webdb.insert("accounts", {"account_id": "ACC-B", "account_name": "Donor B", "fr_poc": "", "archived": ""})
    _grant(grant_id="G2", account="Donor B")
    prog = _report(report_type="Program Update Reports", needs_program="1")
    uc = _report(report_type="Utilization Certificate (Audited)", needs_finance="1")
    acct = _report(grant_id="", report_type="MoU condition")
    orphan_owner = _report(grant_id="G2", account_id="ACC-B")
    got = _rows()
    assert {got[x["reporting_id"]]["owner"] for x in (prog, uc, acct)} == {"FR1"}
    assert got[orphan_owner["reporting_id"]]["owner"] == ""          # donor with no FR owner
    assert compliance.getComplianceTracker("test")["totals"]["unassigned"] == 1
    for k in ("owner_team", "owner_person"):
        assert k not in got[prog["reporting_id"]]


def test_rows_sorted_by_deadline_and_totals():
    _grant()
    late = _report(deadline=_d(90))
    early = _report(deadline=_d(-5))
    d = compliance.getComplianceTracker("test")
    ids = [x["reporting_id"] for x in d["rows"]]
    assert ids.index(early["reporting_id"]) < ids.index(late["reporting_id"])
    assert d["totals"]["overdue"] == 1 and d["totals"]["items"] == 2


# ---- proof of submission (optional for now; compliance.PROOF_REQUIRED flips it) ----

DOC = "https://docs.google.com/document/d/abc123/edit"
FOLDER = "https://drive.google.com/drive/folders/1hUfkRrQwcs"


def test_mark_done_records_proof_and_reopen_clears_it():
    import server
    _grant(reports_link=FOLDER)
    r = _report()
    server.setReportingStatus("test", r["reporting_id"], "done", DOC, _d(-2), "emailed to donor")
    got = _rows()[r["reporting_id"]]
    assert (got["state"], got["proof_link"], got["submitted_on"], got["proof_note"]) == \
        ("done", DOC, _d(-2), "emailed to donor")
    assert got["reports_folder"] == FOLDER            # the grant's folder rides along on the row
    server.setReportingStatus("test", r["reporting_id"], "open")
    got = _rows()[r["reporting_id"]]
    assert got["state"] != "done" and got["proof_link"] == got["submitted_on"] == got["proof_note"] == ""
    # the change log keeps the proof that was cleared
    log = [x for x in webdb.rows("changelog") if x.get("row_id") == r["reporting_id"]]
    assert any(x.get("field") == "proof_link" and x.get("old") == DOC for x in log)


def test_proof_is_mandatory_and_submitted_on_defaults_to_today():
    import server
    _grant()
    a, b = _report(), _report()
    assert compliance.PROOF_REQUIRED is True
    with pytest.raises(ValueError, match="link"):
        server.setReportingStatus("test", a["reporting_id"], "done")       # no proof → refused
    assert _rows()[a["reporting_id"]]["state"] != "done"
    server.setReportingStatus("test", b["reporting_id"], "done", DOC)
    assert _rows()[b["reporting_id"]]["submitted_on"] == TODAY.isoformat()


@pytest.mark.parametrize("link,submitted,msg", [
    (FOLDER, "", "folder"),
    ("https://drive.google.com/drive/u/0/folders/xyz", "", "folder"),
    ("https://drive.google.com/drive/mobile/folders/xyz", "", "folder"),
    ("not a link", "", "web link"),
    (DOC, "13/11/2026", "date"),
    (DOC, (TODAY + dt.timedelta(days=2)).isoformat(), "future"),
])
def test_bad_proof_is_refused_and_nothing_is_written(link, submitted, msg):
    import server
    _grant()
    r = _report()
    with pytest.raises(ValueError, match=msg):
        server.setReportingStatus("test", r["reporting_id"], "done", link, submitted)
    assert _rows()[r["reporting_id"]]["state"] != "done"


@pytest.mark.parametrize("status", ["dismissed", "submitted", "", "not applicable"])
def test_only_open_done_and_cancelled_can_be_set(status):
    """Any other status would close an item with no trace (the "Not applicable" D8 rejected),
    e.g. the Claude connector sending "dismissed". Refused, and nothing is written."""
    import server
    _grant()
    r = _report()
    with pytest.raises(ValueError, match="cancelled \\(with a reason\\)"):
        server.setReportingStatus("test", r["reporting_id"], status)
    assert webdb.one("reporting_timelines", "reporting_id", r["reporting_id"])["status"] == "open"


def test_status_reply_names_the_item_for_the_popup():
    import server
    _grant()
    r = _report(report_type="Quarterly Report 2")
    assert server.setReportingStatus("test", r["reporting_id"], "done", DOC)["item"] == "Quarterly Report 2"
    assert server.setReportingStatus("test", r["reporting_id"], "open")["item"] == "Quarterly Report 2"


def test_reopen_ignores_any_proof_sent_with_it():
    import server
    _grant()
    r = _report()
    server.setReportingStatus("test", r["reporting_id"], "done", DOC)
    server.setReportingStatus("test", r["reporting_id"], "open", DOC, _d(-1), "note")
    row = webdb.one("reporting_timelines", "reporting_id", r["reporting_id"])
    assert row["status"] == "open" and not row["proof_link"] and not row["submitted_on"] \
        and not row["proof_note"] and not row["done_on"]


def test_proof_switch_off_allows_done_without_link(monkeypatch):
    """compliance.PROOF_REQUIRED is the one switch: off, a done needs no link (folders still refused)."""
    import server
    _grant()
    r = _report()
    monkeypatch.setattr(compliance, "PROOF_REQUIRED", False)
    server.setReportingStatus("test", r["reporting_id"], "done")
    assert _rows()[r["reporting_id"]]["state"] == "done"
    server.setReportingStatus("test", r["reporting_id"], "open")          # reopening never needs proof
    assert _rows()[r["reporting_id"]]["state"] != "done"
    with pytest.raises(ValueError, match="folder"):
        server.setReportingStatus("test", r["reporting_id"], "done", FOLDER)


def test_repeat_done_keeps_proof_and_proof_can_be_added_later():
    import server
    _grant()
    r = _report()
    server.setReportingStatus("test", r["reporting_id"], "done", DOC, _d(-1))
    server.setReportingStatus("test", r["reporting_id"], "done")          # a stale second click
    got = _rows()[r["reporting_id"]]
    assert got["proof_link"] == DOC and got["submitted_on"] == _d(-1)

    legacy = _report(status="done", done_on=_d(-30))                       # done before proof existed
    server.setReportingStatus("test", legacy["reporting_id"], "done", DOC)
    got = _rows()[legacy["reporting_id"]]
    assert got["proof_link"] == DOC and got["done_on"] == _d(-30)          # original done date kept


def test_tasks_bulk_done_skips_report_items_but_closes_other_tasks():
    """Bulk "done" on the Tasks page must not close report items: each needs its own proof.
    Other kinds of task still close in bulk, and the skipped count is reported."""
    import server
    _grant()
    r = _report(deadline=_d(5))
    webdb.insert("tasks", {"task_id": "T1", "title": "Call donor", "status": "Open"})
    res = server.bulkTaskAction("test", "done", [{"store": "reporting", "id": r["reporting_id"]},
                                                 {"store": "tasks", "id": "T1"}])
    assert res["n"] == 1 and res["skipped"] == 1
    assert _rows()[r["reporting_id"]]["state"] != "done"
    assert webdb.one("tasks", "task_id", "T1")["status"] == "Done"
