"""Compliance → Agreements: the CFO's one row per committed grant.

Locks the decisions that make the page trustworthy rather than merely populated:
  • only committed grants appear (pipeline and archived stay out),
  • a missing document is named, not silently blank,
  • an account-level reporting row counts against every live grant of that account,
  • "nothing scheduled" is distinguishable from "nothing due yet", and
  • the current-year amount follows each entity's book (AF USA calendar, AF India fiscal).
"""
import datetime as dt

import pytest

import compliance
import webdb


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db)
    webdb.ensure_schema()
    yield db


def _grant(**kw):
    g = {"grant_id": "G1", "account": "Donor A", "grant_name": "Grant", "status": "Signed",
         "entity": "AF India", "currency": "INR", "archived": ""}
    g.update(kw)
    webdb.insert("grants", g)
    return g


def _rows(**kw):
    return {r["grant_id"]: r for r in compliance.getAgreements("test", **kw)["rows"]}


def test_only_committed_grants_appear():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="SIGNED", status="Signed")
    _grant(grant_id="APPROVED", status="Approved")
    _grant(grant_id="PIPELINE", status="Sent")
    _grant(grant_id="BINNED", status="Signed", archived="1")
    got = _rows()
    assert set(got) == {"SIGNED", "APPROVED"}
    # …unless you ask for the pipeline explicitly.
    assert "PIPELINE" in _rows(include_pipeline=True)
    assert "BINNED" not in _rows(include_pipeline=True)   # archived is archived


def test_missing_documents_are_named_not_just_counted():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="G1", mou_link="https://drive/mou", proposal_link="https://drive/prop")
    r = _rows()["G1"]
    assert r["missing"] == ["Budget", "Reports"]
    assert r["n_missing"] == 2 and r["complete"] is False
    assert r["mou_link"] == "https://drive/mou"


def test_all_four_documents_means_complete():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="G1", mou_link="u", proposal_link="u", budget_link="u", reports_link="u")
    r = _rows()["G1"]
    assert r["missing"] == [] and r["complete"] is True


def test_account_level_reporting_shows_against_each_live_grant():
    """A timeline row filed on the donor rather than a grant is still owed — it must not
    vanish just because nobody tied it to a grant."""
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="G1")
    _grant(grant_id="G2", grant_name="Second")
    soon = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    webdb.insert("reporting_timelines", {"reporting_id": "R1", "grant_id": "", "account_id": "ACC-A",
                                         "report_type": "Annual Report", "deadline": soon,
                                         "status": "open"})
    got = _rows()
    for gid in ("G1", "G2"):
        assert got[gid]["next_due"] == soon
        assert got[gid]["next_type"] == "Annual Report"
        assert got[gid]["next_account_level"] is True
        assert got[gid]["no_schedule"] is False


def test_grant_level_row_is_not_marked_account_level():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="G1")
    soon = (dt.date.today() + dt.timedelta(days=10)).isoformat()
    webdb.insert("reporting_timelines", {"reporting_id": "R1", "grant_id": "G1", "account_id": "ACC-A",
                                         "report_type": "Progress Report", "deadline": soon,
                                         "status": "open"})
    r = _rows()["G1"]
    assert r["next_account_level"] is False and r["next_type"] == "Progress Report"


def test_no_schedule_is_distinct_from_nothing_due():
    """An overdue-only grant has a schedule; a grant with no timeline row at all doesn't.
    Both show a blank 'next due', so the flag is the only thing separating them."""
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="NONE")
    _grant(grant_id="LATE", grant_name="Late")
    past = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    webdb.insert("reporting_timelines", {"reporting_id": "R1", "grant_id": "LATE", "account_id": "ACC-A",
                                         "report_type": "Q1", "deadline": past, "status": "open"})
    got = _rows()
    assert got["NONE"]["no_schedule"] is True and got["NONE"]["n_overdue"] == 0
    assert got["LATE"]["no_schedule"] is False and got["LATE"]["n_overdue"] == 1
    assert got["LATE"]["next_due"] == ""      # overdue, nothing upcoming


def test_done_reports_are_ignored():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="G1")
    past = (dt.date.today() - dt.timedelta(days=5)).isoformat()
    webdb.insert("reporting_timelines", {"reporting_id": "R1", "grant_id": "G1", "account_id": "ACC-A",
                                         "report_type": "Q1", "deadline": past, "status": "done",
                                         "done_on": past})
    r = _rows()["G1"]
    assert r["n_overdue"] == 0 and r["no_schedule"] is True


def test_amount_follows_each_entity_book():
    """AF USA books on the calendar year (fy26_amount = CY2026); AF India on the fiscal
    year (fy27_amount = FY26-27). Reading the wrong column shows the wrong money."""
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    today = dt.date.today()
    usa_col = f"fy{today.year % 100}_amount"
    fy_end = today.year + 1 if today.month >= 4 else today.year
    ind_col = f"fy{fy_end % 100}_amount"
    _grant(grant_id="USA", entity="AF USA", currency="USD", **{usa_col: "100000"})
    _grant(grant_id="IND", entity="AF India", **{ind_col: "5000000"})
    got = _rows()
    assert got["USA"]["amount"] == "100000" and got["USA"]["amount_label"].startswith("CY")
    assert got["IND"]["amount"] == "5000000" and got["IND"]["amount_label"].startswith("FY")


def test_cadence_falls_back_to_the_report_dates():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="EXPLICIT", reporting_frequency="Quarterly Report")
    _grant(grant_id="DERIVED", grant_name="Derived", monthly_report_date="2026-04-30",
           annual_report_date="2027-03-31")
    got = _rows()
    assert got["EXPLICIT"]["cadence"] == "Quarterly Report"
    assert got["DERIVED"]["cadence"] == "Monthly + Annual"


def test_totals_summarise_the_book():
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="OK", mou_link="u", proposal_link="u", budget_link="u", reports_link="u")
    _grant(grant_id="GAP", grant_name="Gap")
    t = compliance.getAgreements("test")["totals"]
    assert t == {"grants": 2, "complete": 1, "no_mou": 1, "overdue": 0, "no_schedule": 2}


def test_write_grant_fields_is_change_logged():
    """A link committed by the doc-dig proposer, doc_sweep or a backfill used to land on a real
    grant with nothing in the Edit log saying who put it there — writeGrantFields updated the row
    but, unlike setInlineField, never logged. One row per field written."""
    import grant_fields
    webdb.insert("accounts", {"account_id": "ACC-A", "account_name": "Donor A"})
    _grant(grant_id="G1")
    res = grant_fields.writeGrantFields("owner", "G1",
                                  {"mou_link": "https://drive/mou", "proposal_link": "https://drive/prop"})
    assert res["ok"] and sorted(res["wrote"]) == ["mou_link", "proposal_link"]
    # Per-field structured rows now: field name + the value in `new` (was a flat "k=v" in `new`
    # with an empty field, which lost the old value — item 6).
    logged = {(c.get("field"), c.get("new")) for c in webdb.rows("changelog")
              if c.get("row_id") == "G1" and c.get("action") == "inline-edit"}
    assert logged == {("mou_link", "https://drive/mou"), ("proposal_link", "https://drive/prop")}
    assert all(c.get("user") == "owner" for c in webdb.rows("changelog")
               if c.get("row_id") == "G1")


def test_write_grant_fields_logs_nothing_when_it_writes_nothing():
    import grant_fields
    _grant(grant_id="G1")
    res = grant_fields.writeGrantFields("owner", "G1", {"not_a_field": "x"})
    assert res["ok"] is False
    assert [c for c in webdb.rows("changelog") if c.get("row_id") == "G1"] == []
