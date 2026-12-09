"""Donor comms plan import: sheet → account settings + grant deliverables.

Locks the behaviours that were fiddly to get right against the real sheet:
  • account-level fields aggregate across a donor's grant rows (strongest engagement
    wins — ACME GIC is H on three grants and M on a fourth),
  • deliverables + the donor's ask land on the GRANT,
  • a re-run writes nothing (the import is a re-runnable pull, not a one-shot),
  • a row naming one of OUR people as "Donor POC" leaves comms_poc blank,
  • a restriction typed into the handles column becomes the ask, not a handle, and
  • a row whose grant code isn't in the CRM is skipped, never guessed.
The sheet is stubbed, so the test is offline and deterministic.
"""
import pytest

import comms_plan
import webdb


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """A per-test SQLite file. The repo's shared test DB persists between runs, which
    would make the "a re-run writes nothing" assertion pass for the wrong reason."""
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db)
    webdb.ensure_schema()
    yield db

HANDLE = "https://www.linkedin.com/company/acme-gic/"

_SHEET = [
    # Three rows on one donor: two carry deliverables, engagement disagrees (H vs M).
    {"Name of the Donor": "ACME GIC", "Grant Name": "Assam", "Grant Code": "EXF-A1",
     "Donor POC": "Ravi Test", "Comms Engagement": "H", "Core Donor": "Yes",
     "Official SM Handles\n- Instagram\n- LinkedIn": HANDLE,
     "Q2 Deliverables (Committed + Anticipated)": "Graduation post",
     "Q3 Deliverables (Committed + Anticipated)": "Student story",
     "Comms Collaboration": "", "Notes": ""},
    {"Name of the Donor": "ACME GIC", "Grant Name": "Scholarships", "Grant Code": "EXF-B2",
     "Donor POC": "Ravi Test", "Comms Engagement": "M", "Core Donor": "",
     "Official SM Handles\n- Instagram\n- LinkedIn": "",
     "Q2 Deliverables (Committed + Anticipated)": "Scholar story",
     "Comms Collaboration": "Two posts a year, tag us", "Notes": ""},
    # A donor that forbids comms: the rule sits in the handles column on the real sheet.
    {"Name of the Donor": "Samplecorp", "Grant Name": "Pune", "Grant Code": "SMP-C3",
     "Donor POC": "Lalit Sample", "Comms Engagement": "NA", "Core Donor": "",
     "Official SM Handles\n- Instagram\n- LinkedIn": "As per the MoU, no social media mentions are allowed",
     "Q1 Deliverables (Committed + Anticipated)": "NA", "Comms Collaboration": "", "Notes": ""},
    # Unknown grant → skipped.
    {"Name of the Donor": "Sample Chips", "Grant Name": "Telangana", "Grant Code": "SCH-XYZ",
     "Donor POC": "Pat", "Comms Engagement": "H", "Core Donor": "",
     "Official SM Handles\n- Instagram\n- LinkedIn": "", "Comms Collaboration": "", "Notes": ""},
]


def _seed():
    webdb.ensure_schema()
    for aid, name in (("ACC-ACMEGIC", "ACME GIC"), ("ACC-SAMPLECORP", "Samplecorp")):
        if not webdb.one("accounts", "account_id", aid):
            webdb.insert("accounts", {"account_id": aid, "account_name": name})
    for gid, acct in (("EXF-A1", "ACME GIC"), ("EXF-B2", "ACME GIC"), ("SMP-C3", "Samplecorp")):
        if not webdb.one("grants", "grant_id", gid):
            webdb.insert("grants", {"grant_id": gid, "grant_code": gid, "account": acct,
                                    "grant_name": gid})
    if not webdb.one("contacts", "contact_id", "C-COMMSPOC"):
        webdb.insert("contacts", {"contact_id": "C-COMMSPOC", "full_name": "Lalit Sample",
                                  "account": "Samplecorp"})
    if not webdb.one("team", "initials", "PC"):
        webdb.insert("team", {"initials": "PC", "name": "Ravi Test",
                              "department": "Fundraising"})


def test_import_maps_account_and_grant_sides(monkeypatch):
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    counts = comms_plan.apply_plan()
    assert counts["accounts"] >= 1 and counts["grants"] >= 1

    acct = webdb.one("accounts", "account_id", "ACC-ACMEGIC")
    assert acct["comms_core_donor"] == "1"          # TEXT flag, never 0
    assert acct["comms_engagement"] == "H"          # strongest of H/M wins
    assert acct["sm_handles"] == HANDLE.rstrip("/")  # trailing slash trimmed so dupes collapse
    assert not acct["comms_poc"]                    # "Ravi Test" is OUR FR owner

    kok = webdb.one("grants", "grant_id", "EXF-A1")
    assert kok["comms_q2"] == "Graduation post"
    assert kok["comms_q3"] == "Student story"
    assert not kok["comms_q1"]
    sch = webdb.one("grants", "grant_id", "EXF-B2")
    assert sch["comms_ask"] == "Two posts a year, tag us"


def test_restriction_becomes_the_ask_not_a_handle(monkeypatch):
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    comms_plan.apply_plan()
    frac = webdb.one("accounts", "account_id", "ACC-SAMPLECORP")
    assert not frac["sm_handles"]                   # prose is not a handle
    assert frac["comms_engagement"] == "NA"
    assert frac["comms_poc"] == "C-COMMSPOC"          # a real donor-side contact
    assert "no social media mentions" in webdb.one("grants", "grant_id", "SMP-C3")["comms_ask"]


def test_rerun_is_a_noop(monkeypatch):
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    comms_plan.apply_plan()
    again = comms_plan.apply_plan()
    assert again == {"accounts": 0, "grants": 0, "contacts_created": 0,
                     "contacts_adopted": 0, "contacts_linked": 0, "deliverables": 0}


def test_unknown_grant_code_is_skipped_not_guessed(monkeypatch):
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    plan = comms_plan.build_plan()
    # Sample Chips is in neither table, so both halves of that row are reported as skipped —
    # the grant plan and the account settings — and nothing is guessed into a neighbour.
    assert {s["code"] for s in plan["skipped"]} == {"SCH-XYZ"}
    assert {s["reason"] for s in plan["skipped"]} == {"no CRM grant", "no CRM account"}
    assert "SCH-XYZ" not in plan["grant_writes"]


def test_quarter_cells_become_dated_deliverable_rows(monkeypatch):
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    comms_plan.apply_plan()
    rows = [r for r in webdb.rows("comms_engagements") if r.get("grant_id") == "EXF-A1"]
    assert {r["quarter"] for r in rows} == {"Q2", "Q3"}
    q2 = next(r for r in rows if r["quarter"] == "Q2")
    assert q2["title"] == "Graduation post"
    assert q2["due_date"].endswith("-09-30")      # end of Q2, a real deadline to move
    assert q2["status"] == "Confirmed"            # a commitment, not an AI guess
    assert q2["owner"] == ""                      # EXF-A1 has no fr_poc in the fixture
    assert q2["source"] == "plan" and q2["plan_key"]


def test_a_rewritten_deliverable_arrives_as_a_new_row(monkeypatch):
    """The CRM owns dates/owners once a row exists, so a re-pull must never overwrite one.
    A changed sheet text gets a new plan_key and lands as a new row instead."""
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    comms_plan.apply_plan()
    row = next(r for r in webdb.rows("comms_engagements") if r.get("quarter") == "Q3")
    webdb.update_fields("comms_engagements", "engagement_id", row["engagement_id"],
                        {"due_date": "2026-11-05", "owner": "AS", "status": "Done"})
    edited = dict(_SHEET[0]); edited["Q3 Deliverables (Committed + Anticipated)"] = "Student story, rewritten"
    monkeypatch.setattr(comms_plan, "pull", lambda: [edited] + _SHEET[1:])
    comms_plan.apply_plan()
    kept = webdb.one("comms_engagements", "engagement_id", row["engagement_id"])
    assert (kept["due_date"], kept["owner"], kept["status"]) == ("2026-11-05", "AS", "Done")
    titles = {r["title"] for r in webdb.rows("comms_engagements") if r.get("quarter") == "Q3"}
    assert "Student story, rewritten" in titles


def test_grid_shows_a_blank_row_for_every_committed_grant(monkeypatch):
    _seed()
    webdb.update_fields("grants", "grant_id", "EXF-A1", {"status": "Signed"})
    webdb.update_fields("grants", "grant_id", "EXF-B2", {"status": "Approved"})
    webdb.update_fields("grants", "grant_id", "SMP-C3", {"status": "Approved"})
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    comms_plan.apply_plan()
    g = comms_plan.getCommsGrid(None)
    kinds = {(r["grant_id"], r["kind"]) for r in g["rows"] if r["grant_id"]}
    # Samplecorp's only "deliverable" was a restriction, so it plans nothing — and still appears.
    assert ("SMP-C3", "blank") in kinds
    assert g["blanks"] >= 1 and g["planned"] >= 3
    assert g["owners"], "the owner dropdown's options must ship with the rows"


def test_account_plan_aggregates_grant_deliverables(monkeypatch):
    _seed()
    monkeypatch.setattr(comms_plan, "pull", lambda: _SHEET)
    comms_plan.apply_plan()
    p = comms_plan.account_plan("ACC-ACMEGIC")
    assert p["core_donor"] == "1" and p["engagement"] == "H"
    q2 = {i["grant_id"]: i["text"] for i in p["quarters"]["Q2"]}
    assert q2 == {"EXF-A1": "Graduation post", "EXF-B2": "Scholar story"}
    assert p["grants_with_plan"] == 2
    assert [a["grant_id"] for a in p["asks"]] == ["EXF-B2"]
