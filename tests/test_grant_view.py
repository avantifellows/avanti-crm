"""getGrantPage (grant_view.py), the grant page's one read (grant page redesign, PR 4).

Held here:
  - it returns the same open flags, and the same three counts, that the Giving sheet shows for
    the grant (the server decides once, every page reads it);
  - a switched-off flag shows as a switched-off result with its note and who set it, and drops
    out of the counts, the Needs attention list and the box's red outline together;
  - a switched-off BUDGET flag keeps its grey line (the engine is called directly; through
    compliance.flags it would read as clear);
  - only this grant's tasks come back (FR team, 21 Dec 2026);
  - getGrantFull still answers, from the same code, and the RPC is a read a viewer may make.
Fake data only: Example Foundation, Acme Trust, EXF-ORG, Test Donor.
"""
from __future__ import annotations

import asyncio
import json
from datetime import date, timedelta

import pytest

import flag_engine
import flag_suppressions as fs
import grant_view
from apierrors import UserError
from tests.conftest import USER

SOON = (date.today() + timedelta(days=3)).isoformat()
LATE = (date.today() - timedelta(days=10)).isoformat()


def _seed(webdb):
    """A committed AF India grant on Example Foundation with no MoU, no budget document and an
    overdue report; a second grant on the same account; a manual task on each."""
    now = webdb.now_iso()
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"board_poc": "RV"})
    webdb.insert("grants", {"grant_id": "GR-EXF", "grant_code": "EXF-ORG", "account": "Example Foundation",
                            "grant_name": "Example Labs", "status": "Signed", "entity": "AF India",
                            "grant_type": "Foundation", "currency": "INR", "fy27_amount": "1000000",
                            "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-OTHER", "grant_code": "EXF-TWO", "account": "Example Foundation",
                            "grant_name": "Example Two", "status": "Signed", "entity": "AF India",
                            "grant_type": "Foundation", "currency": "INR", "fy27_amount": "500000",
                            "created_by": "t", "created_at": now})
    webdb.insert("reporting_timelines", {"reporting_id": "RT-LATE", "grant_id": "GR-EXF", "account_id": "ACC-EXAMPLE",
                                         "report_type": "Annual", "report_format": "", "deadline": LATE,
                                         "status": "open"})
    webdb.insert("reporting_timelines", {"reporting_id": "RT-TWO", "grant_id": "GR-OTHER", "account_id": "ACC-EXAMPLE",
                                         "report_type": "Quarterly", "report_format": "", "deadline": SOON,
                                         "status": "open"})
    for tid, title, grant in (("TASK-MINE", "Send Test Donor the report", "Example Labs"),
                              ("TASK-OTHER", "Chase the other grant", "Example Two"),
                              ("TASK-ACCT", "Account-wide follow-up", "")):
        webdb.insert("tasks", {"task_id": tid, "title": title, "account": "Example Foundation", "grant": grant,
                               "assignee": "AS", "deadline": SOON, "status": "Open",
                               "created_by": "t", "created_at": now})


def _giving_row(gid):
    """The grant's row exactly as the Giving sheet gets it."""
    import server
    for ent in server.getDashboard(USER, 0, False)["pipeline"].values():
        for row in ent.get("grants") or []:
            if row.get("grant_id") == gid:
                return row
    raise AssertionError(f"{gid} not on Giving")


def _open(results):
    return sorted((r["code"], r["label"], r["item"]) for r in results if r["open"])


def test_the_page_shows_the_flags_giving_counts(crm_full):
    import webdb
    _seed(webdb)
    page = grant_view.getGrantPage(USER, "GR-EXF")
    row = _giving_row("GR-EXF")
    giving = sorted((f["label"], f.get("detail", "")) for f in row["flags"] if (f.get("rank") or 0) >= 2)
    shown = sorted((r["label"], r["detail"]) for rs in page["flags"].values() for r in rs if r["open"])
    assert shown == giving, "the page and Giving list the same open flags"
    assert page["counts"] == flag_engine.counts([row]), "the three Issues numbers agree with Giving"
    assert sorted((r["label"], r["detail"]) for r in page["attention"]) == shown
    assert page["counts"]["overdue"] == 1 and page["counts"]["docs"] == 2


def test_flags_are_grouped_by_the_page_box(crm_full):
    import webdb
    _seed(webdb)
    page = grant_view.getGrantPage(USER, "GR-EXF")
    assert {r["code"] for r in page["flags"]["documents"] if r["open"]} == {"DOC-MOU", "DOC-BUDGET"}
    assert any(r["code"] == "REP-OVERDUE" and r["open"] for r in page["flags"]["reporting"])
    for box, rs in page["flags"].items():
        assert all(r["page_box"] == box for r in rs)
    # Needs attention: most severe first, open only.
    ranks = [r["rank"] for r in page["attention"]]
    assert ranks == sorted(ranks, reverse=True) and all(r["open"] for r in page["attention"])
    assert page["bucket"] == "committed"
    assert page["board_poc"] == "RV", "Board POC comes from the account"


def test_a_switched_off_flag_leaves_counts_attention_and_the_box_together(crm_full):
    import webdb
    _seed(webdb)
    before = grant_view.getGrantPage(USER, "GR-EXF")
    fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "Agreement is a board letter, filed with Test Donor")
    after = grant_view.getGrantPage(USER, "GR-EXF")
    mou = next(r for r in after["flags"]["documents"] if r["code"] == "DOC-MOU")
    assert mou["open"] is False and mou["switched_off"]["note"].startswith("Agreement is a board letter")
    assert mou["switched_off"]["by_name"] == "Alex Sample", "the grey line names who set it"
    assert after["counts"]["docs"] == before["counts"]["docs"] - 1
    assert "DOC-MOU" not in {r["code"] for r in after["attention"]}
    # The box stays red only for what is still open in it.
    assert [r["code"] for r in after["flags"]["documents"] if r["open"]] == ["DOC-BUDGET"]
    # And Giving drops it at the same moment.
    assert flag_engine.counts([_giving_row("GR-EXF")]) == after["counts"]
    assert after["switch_offs"] and after["switch_offs"][0]["flag_code"] == "DOC-MOU"
    # Undo brings it back.
    fs.liftSuppression(USER, mou["switched_off"]["id"], "Board letter was not the agreement")
    again = grant_view.getGrantPage(USER, "GR-EXF")
    assert again["counts"] == before["counts"]
    assert len(again["switch_offs"]) == 1 and again["switch_offs"][0]["lifted_at"], "history keeps the lifted row"


def test_a_switched_off_budget_flag_keeps_its_grey_line(crm_full, monkeypatch):
    """Through compliance.flags a switched-off BUD flag reads as clear; the page must still draw
    its grey line, so getGrantPage runs the engine directly."""
    import webdb
    _seed(webdb)
    real = flag_engine.context

    def ctx_with_budget(fy=None):
        c = real(fy)
        return dict(c, budget_codes=set(), committed={})     # the Budget app knows no grant: BUD-NONE
    monkeypatch.setattr(flag_engine, "context", ctx_with_budget)
    page = grant_view.getGrantPage(USER, "GR-EXF")
    assert any(r["code"] == "BUD-NONE" and r["open"] for r in page["flags"].get("budget", []))
    fs.dontFlag(USER, "GR-EXF", "BUD-NONE", "", "Budgeted under the umbrella grant")
    page = grant_view.getGrantPage(USER, "GR-EXF")
    bud = [r for r in page["flags"]["budget"] if r["code"] == "BUD-NONE"]
    assert bud and bud[0]["switched_off"]["note"] == "Budgeted under the umbrella grant"
    assert not bud[0]["open"]


def test_only_this_grants_tasks_come_back(crm_full):
    import webdb
    _seed(webdb)
    items = grant_view.getGrantPage(USER, "GR-EXF")["tasks"]["items"]
    ids = {t["task_id"] for t in items}
    assert "TASK-MINE" in ids, "a manual task naming this grant"
    assert "RT-LATE" in ids, "this grant's report"
    assert not ids & {"TASK-OTHER", "RT-TWO"}, "another grant's tasks stay on that grant"
    assert "TASK-ACCT" not in ids, "a task with no grant stays on the account page"
    assert all(t["grant_id"] == "GR-EXF" for t in items)


def test_unknown_grant_is_a_loud_error(crm_full):
    with pytest.raises(UserError, match="Grant not found"):
        grant_view.getGrantPage(USER, "GR-NOPE")


def test_get_grant_full_answers_from_the_same_code(crm_full):
    import server
    import webdb
    _seed(webdb)
    full = server.getGrantFull(USER, "GR-EXF")
    page = server.grant_view.getGrantPage(USER, "GR-EXF")
    for k in ("grant", "account_id", "account_name", "fr_poc", "reporting", "budget", "centres"):
        assert full[k] == page[k], k


def test_get_grant_page_is_a_read_a_viewer_may_make(crm_full):
    import server
    import webdb
    _seed(webdb)
    assert "getGrantPage" in server.RPC and "getGrantPage" in server._READ_OK
    r = asyncio.run(server.run_rpc("getGrantPage", ["GR-EXF"], USER))
    body = r if isinstance(r, dict) else json.loads(r.body)
    assert body["result"]["grant"]["grant_id"] == "GR-EXF"


def test_an_account_level_overdue_report_shows_on_the_account_page_not_the_grant(crm_full):
    """Cleanup PR (Dec 2026): a report tied to the account and no grant is overdue. It rides on
    every committed grant, so it shows once, under Whole account on the account page, and in no
    grant page's boxes or Needs attention. Giving's grant row still counts it, and so does the
    page's (undrawn) `counts`, which stays equal to Giving's."""
    import webdb
    _seed(webdb)
    webdb.insert("reporting_timelines", {"reporting_id": "RT-ACCT", "grant_id": "", "account_id": "ACC-EXAMPLE",
                                         "report_type": "Board update", "report_format": "", "deadline": LATE,
                                         "status": "open"})
    page = grant_view.getGrantPage(USER, "GR-OTHER")
    every = [r for rs in page["flags"].values() for r in rs]
    assert "REP-OVERDUE-ACCT" not in {r["code"] for r in every}
    assert "REP-OVERDUE-ACCT" not in {r["code"] for r in page["attention"]}
    assert page["counts"] == flag_engine.counts([_giving_row("GR-OTHER")])
    assert page["counts"]["overdue"] == 1
    acct = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    assert [i["code"] for i in acct["account"]["issues"]].count("REP-OVERDUE-ACCT") == 1
