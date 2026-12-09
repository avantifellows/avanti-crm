"""Flexible-funding cost-centre classes.

A grant whose money isn't tied to one physical centre carries a `Flexible — <class>` tag in
`cost_centre`. getCostCentreFunding routes it into a separate `flexible` pool (never spread onto
physical centres, so the funded/unfunded picture stays honest) and does NOT count it as an
unmatched/unknown tag. A one-shot migration reclassifies the legacy 'COE' and BCG
'Product - School to Work' tags. These tests pin both without needing the prod snapshot.
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server


# --- flexible pool routing in getCostCentreFunding ------------------------------------

@pytest.fixture
def funding(monkeypatch):
    budgets = [{"cost_centre": "JNV Bundi - CoE", "business_unit": "Program",
                "department": "PMU", "owner": "Asha", "budget": 1000000},
               {"cost_centre": "Career Services", "business_unit": "Product",
                "department": "S2W", "owner": "Ravi", "budget": 500000}]
    grants = [
        # physical → matches its centre, out of the pool
        {"grant_id": "G-PHYS", "grant_name": "P", "account": "Acme", "status": "Approved",
         "cost_centre": "JNV Bundi - CoE", "entity": "AF India", "currency": "INR", "fy27_amount": 200000},
        # proposal on the same physical centre → counted as proposal, not confirmed
        {"grant_id": "G-PROP", "grant_name": "PR", "account": "Beta", "status": "Proposal Stage",
         "cost_centre": "JNV Bundi - CoE", "entity": "AF India", "currency": "INR", "fy27_amount": 100000},
        # rejected grant tagged to the centre → neither funded nor proposal (excluded)
        {"grant_id": "G-REJ", "grant_name": "RJ", "account": "Gamma", "status": "Rejected",
         "cost_centre": "JNV Bundi - CoE", "entity": "AF India", "currency": "INR", "fy27_amount": 999999},
        # flexible class → pool, not unmatched
        {"grant_id": "G-FLEX", "grant_name": "F", "account": "Acme Corp", "status": "Approved",
         "cost_centre": "Flexible — CoEs", "entity": "AF India", "currency": "INR", "fy27_amount": 300000},
        # legacy free-text org-wide label → normalises onto 'Flexible — Org Wide'
        {"grant_id": "G-ORG", "grant_name": "O", "account": "AFU", "status": "Approved",
         "cost_centre": "Flexible org wide", "entity": "AF India", "currency": "INR", "fy27_amount": 400000},
        # genuinely unknown tag → still unmatched
        {"grant_id": "G-BAD", "grant_name": "B", "account": "X", "status": "Sent",
         "cost_centre": "Flexible", "entity": "AF India", "currency": "INR", "fy27_amount": 50000},
    ]
    monkeypatch.setattr(server, "_cost_centre_budgets", lambda: budgets)
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])
    return server.getCostCentreFunding("u")


def test_flex_grant_goes_to_pool_not_unmatched(funding):
    pool = {f["sub_type"]: f for f in funding["flexible"]}
    assert pool["Flexible — CoEs"]["total"] == 300000
    assert pool["Flexible — CoEs"]["grants"][0]["grant_id"] == "G-FLEX"
    # a flex grant is never in the unmatched warning
    assert "Flexible — CoEs" not in {u["tag"] for u in funding["unmatched"]}


def test_legacy_orgwide_label_normalises_onto_canonical(funding):
    pool = {f["sub_type"]: f for f in funding["flexible"]}
    # 'Flexible org wide' collapses to 'Flexible — Org Wide' via _cc_norm (spaces/punct stripped)
    assert pool["Flexible — Org Wide"]["total"] == 400000


def test_unknown_tag_still_unmatched(funding):
    assert {u["tag"] for u in funding["unmatched"]} == {"Flexible"}


def test_physical_grant_not_in_pool(funding):
    cc = {c["cost_centre"]: c for c in funding["cost_centres"]}
    ids = {g["grant_id"] for g in cc["JNV Bundi - CoE"]["grants"]}
    assert "G-PHYS" in ids
    assert "G-PHYS" not in {g["grant_id"] for f in funding["flexible"] for g in f["grants"]}


def test_phase_split_mirrors_giving(funding):
    cc = {c["cost_centre"]: c for c in funding["cost_centres"]}
    grants = {g["grant_id"]: g for g in cc["JNV Bundi - CoE"]["grants"]}
    # confirmed vs proposal, exactly like the Giving funnel
    assert grants["G-PHYS"]["phase"] == "committed" and grants["G-PHYS"]["confirmed"] is True
    assert grants["G-PROP"]["phase"] == "proposal" and grants["G-PROP"]["confirmed"] is False
    # a Rejected grant is neither — never appears in the funding picture
    assert "G-REJ" not in grants
    assert "G-REJ" not in {g["grant_id"] for f in funding["flexible"] for g in f["grants"]}


# --- giving-page CSV export -----------------------------------------------------------

def test_export_giving_grants(monkeypatch):
    grants = [
        {"grant_id": "G1", "account": "Acme", "grant_name": "A", "entity": "AF India",
         "status": "Approved", "currency": "INR", "fy26_amount": "0", "fy27_amount": "100",
         "cost_centre": "JNV Bundi - CoE"},
        {"grant_id": "G2", "account": "Beta", "grant_name": "B", "entity": "AF India",
         "status": "Sent", "currency": "inr", "fy26_amount": "", "fy27_amount": "50",
         "cost_centre": "Flexible — CoEs"},
        {"grant_id": "G3", "account": "Gamma", "grant_name": "C", "entity": "AF USA",
         "status": "Rejected", "currency": "USD", "fy26_amount": "9", "fy27_amount": "0",
         "cost_centre": ""},
        {"grant_id": "G4", "account": "Zed", "grant_name": "Z", "entity": "AF India",
         "status": "Approved", "archived": "1", "fy27_amount": "999", "cost_centre": ""},
    ]
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])

    # AF India, current period → only live AF India grants (G3 is AF USA, G4 archived)
    india = server.exportGivingView("u", "AF India", 0)
    byid = {r["grant_id"]: r for r in india["grants"]}
    assert set(byid) == {"G1", "G2"}
    assert india["currency"] == "INR" and india["period"].startswith("FY")
    assert byid["G1"]["_phase"] == "Committed" and byid["G1"]["_funds_fy27"] == 100.0
    assert byid["G2"]["_phase"] == "Pipeline"   # the page's word for an open ask
    # full record is present — every CRM field incl the cost-centre tag
    assert byid["G1"]["cost_centre"] == "JNV Bundi - CoE"
    assert "_phase" in india["columns"] and "cost_centre" in india["columns"]

    # AF USA current period → its own grants only (keeps Rejected — view dump, not funnel-filtered)
    usa = server.exportGivingView("u", "AF USA", 0)
    assert {r["grant_id"] for r in usa["grants"]} == {"G3"}
    assert usa["currency"] == "USD" and usa["grants"][0]["_phase"] == "Other"

    # a past year (fy22 column) — nothing carried money then → empty
    assert server.exportGivingView("u", "AF India", 5)["grants"] == []


# --- the reclassification migration ---------------------------------------------------

def test_migrate_reclassifies_legacy_tags(tmp_path, monkeypatch):
    import webdb
    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE grants (grant_id TEXT, cost_centre TEXT, grant_name TEXT)")
        c.executemany("INSERT INTO grants(grant_id,cost_centre,grant_name) VALUES(?,?,?)", [
            ("G1", "COE", "keeps name"),
            ("G2", "Product - School to Work", "bcg"),
            ("G3", "JNV Bundi - CoE", "physical untouched"),
            ("G4", "Flexible — Org Wide", "already canonical"),
        ])
    webdb._migrate_flex_cost_centre_tags()
    with sqlite3.connect(db) as c:
        got = dict(c.execute("SELECT grant_id, cost_centre FROM grants").fetchall())
        # grant_name preserved (single-column UPDATE, not a full-record write)
        assert c.execute("SELECT grant_name FROM grants WHERE grant_id='G1'").fetchone()[0] == "keeps name"
    assert got == {"G1": "Flexible — CoEs", "G2": "Career Services",
                   "G3": "JNV Bundi - CoE", "G4": "Flexible — Org Wide"}
    # idempotent: a second run changes nothing
    webdb._migrate_flex_cost_centre_tags()
    with sqlite3.connect(db) as c:
        assert dict(c.execute("SELECT grant_id, cost_centre FROM grants").fetchall()) == got


def test_export_giving_funds_available(monkeypatch):
    """The CSV's Funds available columns = Budgeted (fyNN_amount) + Carry (fyNN_carry),
    one per year from the viewed one forward, blank where the grant has neither half."""
    grants = [
        # both halves for FY27, carry only for FY28, nothing after
        {"grant_id": "G1", "account": "Acme", "grant_name": "A", "entity": "AF India",
         "status": "Approved", "currency": "INR",
         "fy27_amount": "100", "fy27_carry": "25", "fy28_carry": "7"},
        # AF USA books on the calendar year — its current column is fy26
        {"grant_id": "G2", "account": "Gamma", "grant_name": "C", "entity": "AF USA",
         "status": "Signed", "currency": "USD", "fy26_amount": "9", "fy26_carry": "1"},
    ]
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])

    india = server.exportGivingView("u", "AF India", 0)
    g1 = india["grants"][0]
    assert g1["_funds_fy27"] == 125.0          # 100 budgeted + 25 carried
    assert g1["_funds_fy28"] == 7.0            # carry with no budget still shows
    assert g1["_funds_fy29"] == ""             # neither half → blank, not a fake 0
    # columns run from the viewed year forward, in order, right after the period amount
    # the viewed year reads as its three named halves, in order
    _c = india["columns"]
    assert _c[_c.index("fy27_amount"):_c.index("fy27_amount") + 3] == [
        "fy27_amount", "fy27_carry", "_funds_fy27"]
    assert "_period_amount" not in _c          # retired: a duplicate of fy27_amount
    assert "_funds_fy26" not in india["columns"]          # past year — history, not a plan
    assert "_funds_fy32" in india["columns"]   # out to the schema horizon
    assert india["labels"]["_funds_fy27"] == "Funds available FY27 (INR)"

    # AF USA starts one column earlier and names its years as calendar years
    usa = server.exportGivingView("u", "AF USA", 0)
    assert usa["grants"][0]["_funds_fy26"] == 10.0
    assert usa["labels"]["_funds_fy26"] == "Funds available 2026 (USD)"


def test_export_giving_carry_only_grant(monkeypatch):
    """A grant whose year is entirely CARRY FORWARD is real money. It must survive a
    past-year view and rank by that money — scoping/sorting on the budgeted half alone
    dropped six live AF India grants (Rs 3.82 cr) and buried the rest."""
    grants = [
        # fy26: budgeted nothing, carrying 500 — the shape of two live grants
        {"grant_id": "CARRY", "account": "Zeta", "grant_name": "Carry only", "entity": "AF India",
         "status": "Approved", "currency": "INR", "fy26_amount": "", "fy26_carry": "500"},
        # fy26: budgeted 100, no carry — less money, so it must sort BELOW the carry-only one
        {"grant_id": "SMALL", "account": "Alpha", "grant_name": "Small", "entity": "AF India",
         "status": "Approved", "currency": "INR", "fy26_amount": "100"},
        # nothing in fy26 at all — the only row a past-year view should drop
        {"grant_id": "NONE", "account": "Beta", "grant_name": "Later", "entity": "AF India",
         "status": "Sent", "currency": "INR", "fy27_amount": "999"},
    ]
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])

    past = server.exportGivingView("u", "AF India", 1)      # back=1 → fy26
    ids = [r["grant_id"] for r in past["grants"]]
    assert "CARRY" in ids                    # kept: 500 of carry is money, budgeted 0 is not "empty"
    assert "NONE" not in ids                 # genuinely nothing that year
    assert ids == ["CARRY", "SMALL"]         # ranked by funds available, not by budgeted
    carry = past["grants"][0]
    assert carry["fy26_amount"] == "" and carry["_funds_fy26"] == 500.0
    # and the budgeted half says so on the header, instead of the bare "Amount"
    assert past["labels"]["fy26_amount"] == "Budgeted FY26 (INR)"
    assert past["labels"]["fy26_carry"] == "Carry forward FY26 (INR)"
    assert past["labels"]["_funds_fy26"] == "Funds available FY26 (INR)"


def test_export_giving_scoped_to_ids(monkeypatch):
    """`grant_ids` narrows the dump to the tab on screen; omitted, it stays the full view."""
    grants = [
        {"grant_id": "C1", "account": "Acme", "grant_name": "Cult", "entity": "AF India",
         "status": "Qualified lead", "currency": "INR"},
        {"grant_id": "P1", "account": "Beta", "grant_name": "Pipe", "entity": "AF India",
         "status": "Sent", "currency": "INR", "fy27_amount": "50"},
        {"grant_id": "K1", "account": "Gamma", "grant_name": "Committed", "entity": "AF India",
         "status": "Signed", "currency": "INR", "fy27_amount": "100"},
    ]
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])

    both = server.exportGivingView("u", "AF India", 0, ["K1", "P1"])
    assert [r["grant_id"] for r in both["grants"]] == ["K1", "P1"]   # still funds-available order
    assert [r["grant_id"] for r in server.exportGivingView("u", "AF India", 0, ["C1"])["grants"]] == ["C1"]
    # the entity/period scope still applies on top of the ids — an id from the other entity
    # or with no money in a past year does not sneak in
    assert server.exportGivingView("u", "AF USA", 0, ["K1"])["grants"] == []
    # omitted / empty ⇒ the whole view, unchanged
    for arg in (None, []):
        assert len(server.exportGivingView("u", "AF India", 0, arg)["grants"]) == 3


def test_export_giving_phase_is_the_tile(monkeypatch):
    """`_phase` names the TILE the rows came from, so the column agrees with the page.
    Derived from status alone it cannot: a Cultivation grant and an ended-but-funded one
    both fall outside _grant_phase and would read "Other" against two different tiles."""
    grants = [
        {"grant_id": "C1", "account": "Acme", "grant_name": "Cult", "entity": "AF India",
         "status": "Qualified lead", "currency": "INR"},
        {"grant_id": "E1", "account": "Beta", "grant_name": "Ended", "entity": "AF India",
         "status": "Grant Complete / Ended", "currency": "INR", "fy27_amount": "100"},
        {"grant_id": "S1", "account": "Gamma", "grant_name": "Signed", "entity": "AF India",
         "status": "Signed", "currency": "INR", "fy27_amount": "200"},
    ]
    monkeypatch.setattr(server, "_rows", lambda t: grants if t == "grants" else [])

    cult = server.exportGivingView("u", "AF India", 0, ["C1"], "cultivation")
    assert cult["grants"][0]["_phase"] == "Cultivation"     # not "Other"
    cmt = server.exportGivingView("u", "AF India", 0, ["E1", "S1"], "committed")
    assert {r["_phase"] for r in cmt["grants"]} == {"Committed"}   # the ended one too
    # no tile ⇒ the best status alone can say, in the page's vocabulary
    plain = {r["grant_id"]: r["_phase"] for r in server.exportGivingView("u", "AF India", 0)["grants"]}
    assert plain == {"C1": "Other", "E1": "Other", "S1": "Committed"}
    assert "Proposal" not in plain.values()      # the old word for Pipeline is gone
