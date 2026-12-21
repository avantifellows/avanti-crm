"""getAccountIssues (grant_view.py): the account page's issues, grouped by grant (grant page
redesign, PR 8).

Held here:
  - the counts equal what Giving shows for the account's grants, and the lines listed are exactly
    the flags behind those counts (docs/FLAGS.md, problem 5: the account page counted more);
  - a Cultivation, Rejected or Paused grant with empty fields adds nothing (the old "Missing on
    the grant" rows are gone);
  - each line carries the grant page box it is fixed in;
  - the AI concern and an account-level overdue report show ONCE, in the whole-account group,
    not under each grant;
  - a switched-off flag leaves the counts and the list together, and is reported with its note;
  - the RPC is a read a viewer may make.
Fake data only: Example Foundation, EXF-ORG, Test Donor.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

import grant_view
import flag_engine
import flag_suppressions as fs
from apierrors import UserError
from tests.conftest import USER

LATE = (date.today() - timedelta(days=10)).isoformat()


def _seed(webdb):
    """On Example Foundation (which already holds GR-1, an approved AF USA grant): a signed AF
    India grant with no documents and an overdue report, a second signed grant, an overdue report
    on the account itself, and three grants outside committed with every field empty."""
    now = webdb.now_iso()
    base = {"account": "Example Foundation", "entity": "AF India", "grant_type": "Foundation",
            "currency": "INR", "created_by": "t", "created_at": now}
    webdb.insert("grants", dict(base, grant_id="GR-EXF", grant_code="EXF-ORG", grant_name="Example Labs",
                                status="Signed", fy27_amount="1000000"))
    webdb.insert("grants", dict(base, grant_id="GR-TWO", grant_code="EXF-TWO", grant_name="Example Two",
                                status="Signed", fy27_amount="500000"))
    for gid, st in (("GR-CULT", "Cultivation"), ("GR-REJ", "Rejected"), ("GR-PAUSE", "Paused")):
        webdb.insert("grants", dict(base, grant_id=gid, grant_name="Idea " + gid, status=st))
    webdb.insert("reporting_timelines", {"reporting_id": "RT-LATE", "grant_id": "GR-EXF", "account_id": "ACC-EXAMPLE",
                                         "report_type": "Annual", "report_format": "", "deadline": LATE,
                                         "status": "open"})
    webdb.insert("reporting_timelines", {"reporting_id": "RT-ACCT", "grant_id": "", "account_id": "ACC-EXAMPLE",
                                         "report_type": "Annual letter to Test Donor", "report_format": "",
                                         "deadline": LATE, "status": "open"})


def _giving_rows():
    """Example Foundation's grant rows exactly as the Giving sheet gets them."""
    import server
    out = []
    for ent in server.getDashboard(USER, 0, False)["pipeline"].values():
        out += [r for r in ent.get("grants") or [] if r.get("account") == "Example Foundation"]
    return out


def _listed(res):
    lines = [(g["grant_id"], i["label"], i["detail"]) for g in res["groups"] for i in g["issues"]]
    return lines + [("", i["label"], i["detail"]) for i in res["account"]["issues"]]


def _decorated():
    """Every live grant of the account as getDonations decorates it: compliance.decorate, the same
    call that puts flags on a Giving row (Giving itself shows only the grants in the viewed year)."""
    import server
    return server.getDonations(USER, "ACC-EXAMPLE")["grants"]


def test_counts_equal_giving_and_the_lines_are_what_is_counted(crm_full):
    import webdb
    _seed(webdb)
    res = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    assert res["counts"] == flag_engine.counts(_decorated()), "the three numbers, summed over the grants"
    assert res["total"] == sum(res["counts"].values()) == len(_listed(res)), "every counted flag is listed once"
    assert res["counts"]["overdue"] == 2, "the grant's overdue report and the account's, once"
    # Grant by grant, the lines are the flags the Giving sheet's row carries.
    giving = _giving_rows()
    assert {"GR-EXF", "GR-TWO"} <= {r["grant_id"] for r in giving}
    for row in giving:
        want = sorted((f["label"], f["detail"]) for f in row["flags"] if f["rank"] >= 2
                      and not flag_engine.is_account_wide(f))
        got = sorted((i["label"], i["detail"]) for g in res["groups"] if g["grant_id"] == row["grant_id"]
                     for i in g["issues"])
        assert got == want, row["grant_id"]


def test_grants_outside_committed_add_nothing(crm_full):
    import server
    import webdb
    _seed(webdb)
    codes = server._budget_codes()
    for gid in ("GR-CULT", "GR-REJ", "GR-PAUSE"):
        g = webdb.one("grants", "grant_id", gid)
        assert not server._grant_completeness(g, codes)["ok"], \
            f"{gid} is incomplete: the old page counted it as Missing on the grant"
    res = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    shown = {g["grant_id"] for g in res["groups"]} | {g["grant_id"] for g in res["clear"]}
    assert not shown & {"GR-CULT", "GR-REJ", "GR-PAUSE"}
    assert not any("Missing on the grant" in label for _, label, _ in _listed(res))
    # The account page reads it from getDonorFull, which no longer sends the cleanup rows.
    full = server.getDonorFull(USER, "ACC-EXAMPLE")
    assert "cleanup" not in full and full["issues"]["counts"] == res["counts"]


def test_each_line_names_its_grant_page_box(crm_full):
    import webdb
    _seed(webdb)
    res = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    exf = next(g for g in res["groups"] if g["grant_id"] == "GR-EXF")
    boxes = {i["code"]: i["page_box"] for i in exf["issues"]}
    assert boxes["DOC-MOU"] == boxes["DOC-BUDGET"] == "documents"
    assert boxes["REP-OVERDUE"] == "reporting"
    assert exf["red"] >= 1 and exf["status"] == "Signed" and exf["bucket"] == "committed"
    # Most red first, inside a group and across groups.
    ranks = [i["rank"] for i in exf["issues"]]
    assert ranks == sorted(ranks, reverse=True)
    assert res["groups"][0]["red"] >= res["groups"][-1]["red"]


def test_account_wide_flags_show_once_in_the_whole_account_group(crm_full):
    import webdb
    _seed(webdb)
    ctx = flag_engine.context()
    ctx["concern"] = {"ACC-EXAMPLE": {"headline": "Test Donor asked for an update", "why": "No reply in 3 weeks",
                                      "level": "amber", "about": "gifts", "as_of": "2026-12-20"}}
    acct = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    res = grant_view.account_issues(acct, grant_view.account_grants("Example Foundation"), ctx)
    whole = res["account"]["issues"]
    assert [i["code"] for i in whole].count("CONCERN") == 1, "the AI concern once, not once per grant"
    assert [i["code"] for i in whole].count("REP-OVERDUE-ACCT") == 1
    for g in res["groups"]:
        assert not {"CONCERN", "REP-OVERDUE-ACCT"} & {i["code"] for i in g["issues"]}
    assert whole[0]["page_box"] in ("ai", "reporting")
    assert res["total"] == len(_listed(res))


def test_a_switched_off_flag_leaves_counts_and_list_together(crm_full):
    import webdb
    _seed(webdb)
    before = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "Agreement is a board letter, filed with Test Donor")
    after = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    assert after["counts"]["docs"] == before["counts"]["docs"] - 1
    assert after["total"] == len(_listed(after))
    exf = next(g for g in after["groups"] if g["grant_id"] == "GR-EXF")
    assert "DOC-MOU" not in {i["code"] for i in exf["issues"]}
    off = [s for s in after["switched_off"] if s["code"] == "DOC-MOU"]
    assert off and off[0]["note"].startswith("Agreement is a board letter") and off[0]["grant_id"] == "GR-EXF"
    assert off[0]["by_name"] == "Alex Sample", "the line names who switched it off"
    assert flag_engine.counts(_decorated()) == after["counts"], "Giving drops it at the same moment"


def test_a_grant_with_nothing_open_is_listed_as_clear(crm_full):
    import webdb
    _seed(webdb)
    for code in ("DOC-MOU", "DOC-BUDGET"):
        fs.setNotNeeded(USER, "GR-TWO", code, "", "Test Donor sends no paperwork for this one")
    res = grant_view.getAccountIssues(USER, "ACC-EXAMPLE")
    two_open = [g for g in res["groups"] if g["grant_id"] == "GR-TWO"]
    if two_open:      # another rule (budget, renewal) may still fire on it
        assert not {"DOC-MOU", "DOC-BUDGET"} & {i["code"] for i in two_open[0]["issues"]}
    else:
        assert "GR-TWO" in {g["grant_id"] for g in res["clear"]}


def test_unknown_account_is_a_loud_error(crm_full):
    with pytest.raises(UserError):
        grant_view.getAccountIssues(USER, "ACC-NOPE")


def test_it_is_a_read_rpc():
    import server
    assert server.RPC["getAccountIssues"] is grant_view.getAccountIssues
    assert "getAccountIssues" in server._READ_OK
