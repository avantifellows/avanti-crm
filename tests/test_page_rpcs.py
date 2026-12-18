"""Page-by-page contract tests for every RPC the new shell (Preview.html)
calls. Catches shape drift between server.py and the UI (e.g. getPipeline
returns dict keyed by entity, not by account_id — UI must not treat keys
as account ids).

Each test seeds the throwaway DB with a minimal fixture, calls the RPC,
and asserts the returned payload has the exact keys the UI reads. When
server.py changes its return shape, the test that maps to the affected
page fails — so we know the UI has to update too.
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="crm_pages_test_")
os.environ["AVANTI_SQLITE_PATH"] = os.path.join(_TMP, "crm.sqlite")
os.environ.setdefault("AVANTI_DATASTORE", "sqlite")

import webdb  # noqa: E402
import server  # noqa: E402

USER = "asha@example.org"


def _seed():
    """Fresh DB with two accounts (1 institutional, 1 individual), one grant
    per account, one contact, one donation, one event w/ attendee, one task.

    Uses webdb.DB_PATH (the actual cached path read at module import) — env
    var may differ when this file runs alongside test_web_actions.py which
    sets its own AVANTI_SQLITE_PATH at its own import time."""
    for suffix in ("", "-wal", "-shm"):
        p = webdb.DB_PATH + suffix
        if os.path.exists(p):
            os.remove(p)
    webdb.ensure_schema()
    webdb.insert("team", {"initials": "AS", "name": "Alex Sample", "email": USER,
                          "other_emails": "", "discord_id": ""})
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE",
                              "account_name": "Example Foundation",
                              "type": "Foundation", "fr_poc": "PC",
                              "summary": "**Example Foundation** is a long-time supporter.",
                              "next_steps": "- Confirm FY27 grant",
                              "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("accounts", {"account_id": "ACC-IND-VIVEK",
                              "account_name": "Yamini Example", "type": "Individual",
                              "fr_poc": "VG", "created_by": "test",
                              "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-EXF-FY27",
                            "account": "Example Foundation",
                            "grant_name": "FY27 grant", "status": "Approved",
                            "fy26_amount": "0", "fy27_amount": "250000",
                            "fy28_amount": "100000", "currency": "USD",
                            "entity": "AF USA", "fr_poc": "PC",
                            "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-VIVEK", "account": "Yamini Example",
                            "grant_name": "Flexible", "status": "Proposal Stage",
                            "fy27_amount": "11000", "currency": "INR",
                            "entity": "AF India", "fr_poc": "VG",
                            "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("contacts", {"contact_id": "C-001", "account": "Example Foundation",
                              "full_name": "Leela Nair", "primary_email": "s@exf.example.com",
                              "job_title": "Partner", "organisation": "Example Foundation",
                              "linkedin": "https://linkedin.com/in/steven",
                              "comm_status": "Active", "priority": "P1",
                              "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("donations", {"donation_id": "DON-A1", "platform": "Chase",
                               "date": "2026-04-01", "year": "2026",
                               "currency": "USD", "amount": 50000.0, "amount_usd": 50000.0,
                               "donor_name": "Example Foundation",
                               "account_name": "Example Foundation",
                               "account_id": "ACC-EXAMPLE", "tag_type": "Institution",
                               "entity": "AF USA", "legal_entity": "Example Foundation",
                               "ingested_at": webdb.now_iso()})
    webdb.insert("events", {"event_id": "EV-1", "name": "Annual 2026",
                            "location": "Mumbai", "year": "2026", "entity": "AF India",
                            "raw": "", "created_by": "test", "created_at": webdb.now_iso()})
    webdb.insert("event_attendance", {"event_id": "EV-1", "contact_id": "C-001",
                                      "status": "attended", "name": "Leela Nair"})
    webdb.insert("tasks", {"task_id": "TASK-1", "title": "Confirm FY27",
                           "account": "Example Foundation",
                           "assignee": "PC", "deadline": "2026-06-30",
                           "status": "Open", "created_by": "test",
                           "created_at": webdb.now_iso()})


@pytest.fixture(autouse=True)
def db():
    _seed()
    yield


# ===== Dashboard (#dash) =====
def test_dashboard_pipeline_keyed_by_entity():
    """The UI iterates pipe[entity].grants. Keys MUST be entity strings,
    not account ids — otherwise donor renders as 'AF India'."""
    d = server.getDashboard(USER)
    assert "pipeline" in d and "counts" in d
    pipe = d["pipeline"]
    assert set(pipe.keys()) == {"AF India", "AF USA"}
    for ent, data in pipe.items():
        # Pipeline buckets are the grant funnel stages + the grants/individuals lists.
        assert {"Sent", "Final", "Approved", "Signed", "grants", "currency",
                "individuals"} <= set(data.keys())
        for g in data["grants"]:
            # UI reads these keys on each grant row.
            assert {"grant_name", "account", "account_id", "type", "status", "amount"} <= set(g.keys())
        assert isinstance(data["individuals"], list)
    # Example Foundation's grant lands under AF USA (its account is a Foundation, AF USA entity).
    # Its money is in fy27 = calendar 2027 for AF USA, so it is on the NEXT year's view.
    usa = server.getPipeline(USER, -1)["AF USA"]
    assert any(g["account"] == "Example Foundation" for g in usa["grants"])


def _add_target(status):
    """Give Yamini (an Individual with zero donations) an AF USA target ask."""
    webdb.insert("target_gifts", {
        "target_id": "ACC-IND-VIVEK:AF USA", "account_id": "ACC-IND-VIVEK",
        "contact_id": "", "amount": 5000.0, "currency": "USD", "entity": "AF USA",
        "expected_date": "", "basis_date": "", "basis_amount": 5000.0,
        "status": status, "manual": "1", "owner": "DS",
        "updated_by": USER, "updated_at": webdb.now_iso()})


def test_pipeline_seeds_ask_only_individual():
    """A met-but-never-donated prospect with a LIVE target ask (open/asked)
    must show in the pipeline, even with zero donations — otherwise the
    donation-gated dashboard hides everyone we're cultivating. A skipped/blank
    ask must NOT seed a phantom row."""
    def vivek_in(status):
        _add_target(status)
        inds = server.getPipeline(USER)["AF USA"]["individuals"]
        row = next((i for i in inds if i["account_id"] == "ACC-IND-VIVEK"), None)
        webdb.delete("target_gifts", "target_id", "ACC-IND-VIVEK:AF USA")
        return row

    for st in ("open", "asked"):
        row = vivek_in(st)
        assert row is not None, f"ask-only individual missing for status={st!r}"
        assert row["total"] == 0.0 and row["target_status"] == st
    for st in ("given", "skipped"):
        assert vivek_in(st) is None, f"status={st!r} should not seed a pipeline row"


# ===== Accounts list (#donors) =====
def test_list_donors_shape():
    rows = server.listDonors(USER)
    assert isinstance(rows, list) and len(rows) == 2
    for r in rows:
        assert {"id", "name", "type", "fr_poc", "status", "location",
                "region", "geoname_id", "location_note",   # structured location (PR4)
                "last", "needs", "giving", "giving_usd"} <= set(r.keys())
    exf = next(r for r in rows if r["id"] == "ACC-EXAMPLE")
    # Current-period (CY26) giving = the $50K donation. The grant's fy27/fy28
    # pledges are future-period — AF USA current period reads the fy26 column,
    # which is 0 in the seed — so they don't count toward this number.
    assert exf["giving_usd"] == 50000.0


# ===== Account detail (#donor/<aid>) =====
def test_get_donor_full_shape():
    p = server.getDonorFull(USER, "ACC-EXAMPLE")
    assert {"account", "grants", "contacts", "notes", "todos",
            "activity", "events", "donations"} <= set(p.keys())
    # todos is a DICT with an "items" list the UI iterates.
    assert isinstance(p["todos"], dict)
    assert "items" in p["todos"] and isinstance(p["todos"]["items"], list)
    # donations card needs these
    assert {"rows", "total_rows", "totals_by_currency", "by_year", "grants"} <= set(p["donations"].keys())
    # account carries the Profile + Next steps split (values come from the account
    # overlay, which is empty in a bare seed — assert the keys, not truthiness).
    assert "summary" in p["account"] and "next_steps" in p["account"]


# ===== Contacts list (#contacts) =====
def test_list_contacts_shape():
    rows = server.listContacts(USER)
    assert isinstance(rows, list) and rows
    r = rows[0]
    assert {"id", "name", "account", "email", "status", "org",
            "partner", "role", "location", "region", "geoname_id",   # structured location (PR4)
            "linkedin", "last"} <= set(r.keys())
    assert r["linkedin"] == "https://linkedin.com/in/steven"


# ===== Contact detail (#contact/<cid>) =====
def test_get_contact_full_shape():
    p = server.getContactFull(USER, "C-001")
    assert {"contact", "notes", "activity", "events", "donations"} <= set(p.keys())
    # Parent-account profile + next_steps surface on the contact page (the values
    # come from the account overlay, which may be empty in a bare seed — assert the
    # keys are present so the UI never KeyErrors).
    assert "account_summary" in p and "account_next_steps" in p


# ===== Donations / All (#donations) =====
@pytest.mark.xfail(reason="stale: server.listDonations RPC was removed/renamed; "
                          "no current equivalent returns this facet shape", strict=False)
def test_list_donations_shape():
    d = server.listDonations(USER)
    assert {"rows", "total_rows", "years", "platforms", "entities"} <= set(d.keys())
    # entity filter facet must include both AF India + AF USA when present.
    assert "AF USA" in d["entities"]


# ===== Donations / Reconciliation (#donations/recon) =====
def test_get_reconciliation_shape():
    d = server.getReconciliation(USER)
    assert {"rows", "total_rows", "reconciled", "partial", "untagged"} <= set(d.keys())


def test_get_reconciliation_shows_every_chase_credit():
    """Regression: no top-level Chase credit may be silently dropped from the
    Bank-deposits view. A blank-tag credit must surface as 'untagged'; an
    explicit non-donation (Reconciliation/Reimbursement/Revenue) as
    'non_donation'. (Old _SHOW_TAGS allowlist hid both — a $25k untagged
    credit vanished from the default view.)"""
    webdb.insert("donations", {"donation_id": "DON-BLANK-LIMBO", "platform": "Chase",
                               "date": "2026-05-01", "year": "2026", "currency": "USD",
                               "amount": 25000.0, "amount_usd": 25000.0,
                               "donor_name": "MYSTERY ACH CREDIT", "tag_type": "",
                               "entity": "AF USA", "ingested_at": webdb.now_iso()})
    webdb.insert("donations", {"donation_id": "DON-NOISE-RECON", "platform": "Chase",
                               "date": "2026-05-02", "year": "2026", "currency": "USD",
                               "amount": 1200.0, "amount_usd": 1200.0,
                               "donor_name": "Telephone Transfer (CD)", "tag_type": "Reconciliation",
                               "entity": "AF USA", "ingested_at": webdb.now_iso()})
    d = server.getReconciliation(USER)
    assert "non_donation" in d
    by_id = {r["deposit"]["donation_id"]: r for r in d["rows"]}
    assert by_id["DON-BLANK-LIMBO"]["status"] == "untagged"
    assert by_id["DON-NOISE-RECON"]["status"] == "non_donation"


# ===== Events (#events, #event/<eid>) =====
def test_list_events_shape():
    rows = server.listEvents(USER)
    assert isinstance(rows, list) and rows
    r = rows[0]
    assert {"id", "name", "location", "entity", "year", "invited", "attended"} <= set(r.keys())


def test_get_event_full_shape():
    p = server.getEventFull(USER, "EV-1")
    assert "event" in p and "attendees" in p
    assert p["attendees"]
    a = p["attendees"][0]
    assert {"name", "status"} <= set(a.keys())


# ===== Tasks · needs attention (#needs) =====
def test_get_todos_returns_dict():
    """getTodos returns a dict with an "items" list the UI iterates — not a bare list."""
    d = server.getTodos(USER)
    assert isinstance(d, dict)
    assert "items" in d and isinstance(d["items"], list)


# ===== My tasks (#tasks) =====
def test_get_my_tasks_shape():
    rows = server.getMyTasks(USER)
    assert isinstance(rows, list)


# ===== Edit log (#changelog) =====
def test_get_changelog_and_usage_shape():
    rows = server.getChangelog(USER)
    assert isinstance(rows, list)
    u = server.getUsage(USER)
    assert {"users", "today", "total"} <= set(u.keys())


# ===== Form modal (used by every Edit / Add button) =====
def test_form_config_returns_required_fields():
    cfg = server.getFormConfig(USER, "Grants")
    assert "fields" in cfg
    names = {f["name"] for f in cfg["fields"]}
    # Create-only essentials: account/name/status, current+next FY amounts.
    # Other FY amounts, term dates and links are inline-edited on the grant page
    # (setInlineField), not in this form — so they are intentionally absent here.
    assert {"account", "grant_name", "status", "entity", "currency",
            "fy26_amount", "fy27_amount"} <= names
    assert "fy28_amount" not in names and "period" not in names
    # The FR POC is the ACCOUNT's — a grant never carries its own (server._grant_fr_poc).
    assert "fr_poc" not in names


# ===== Benevity CSV importer =====
BENEVITY_CSV = '''Donations Report,
"#-------------------------------------------",
Charity Name,AVANTI FELLOWS USA
Charity ID,840-273567586
Period Ending,Sat 1 Nov 2025 0:00:00
Currency,USD
Payment Method,EFT
Disbursement ID,TESTDISB123
Note,fixture
"#-------------------------------------------",

Company,Project,Donation Date,Donor First Name,Donor Last Name,Email,Address,City,State/Province,Postal Code,Activity,Comment,Transaction ID,Donation Frequency,Currency,Project Remote ID,Source,Reason,Total Donation to be Acknowledged,Match Amount,Cause Support Fee,Merchant Fee,Fee Comment
Google,AVANTI FELLOWS USA,2025-10-14T21:15:27Z,Ravi,Test,ravik@google.example.com,Not shared by donor,Not shared by donor,Not shared by donor,95121,,,TXN001,Recurring,USD,,Payroll,User Donation,100.00,100.00,0.00,0.00,
Cisco,AVANTI FELLOWS USA,2025-10-26T11:26:34Z,Asha,Example,ravikum@cisco.example.com,Not shared by donor,Not shared by donor,Not shared by donor,95014,,,TXN002,Recurring,USD,,,,20.00,20.00,0.51,0.00,
Google,AVANTI FELLOWS USA,2025-10-27T18:15:11Z,Not shared by donor,Not shared by donor,Not shared by donor,Not shared by donor,Not shared by donor,Not shared by donor,95051,,,TXN003,One Time,USD,,Payroll,User Donation,35.00,35.00,0.00,0.00,
Totals,,,,,,,,,,,,,,,,,,155.00,155.00,0.51,0.00
Total Donations (Gross),"310.00"
Check Fee,0.00
Net Total Payment,"309.49"
'''


def test_benevity_csv_parses_header_and_rows():
    import benevity_csv_import as bci
    parsed = bci.parse_csv(BENEVITY_CSV)
    assert parsed["disbursement_id"] == "TESTDISB123"
    assert parsed["period_end"] == "2025-11-01"
    assert parsed["currency"] == "USD"
    assert len(parsed["rows"]) == 3
    r0 = parsed["rows"][0]
    assert r0["donor_name"] == "Ravi Test"
    assert r0["company"] == "Google"
    assert r0["amount"] == 100.0
    assert r0["match"] == 100.0


def test_benevity_csv_import_inserts_rows_with_source_tag():
    res = server.importBenevityCSV(USER, BENEVITY_CSV, "TESTDISB123.csv")
    assert res["disbursement_id"] == "TESTDISB123"
    assert res["rows_inserted"] >= 4  # 2 named donors w/ donation+match (4) + 1 anon (1) = 5
    # All rows tagged 'csv:TESTDISB123'
    rows = [d for d in webdb.rows("donations") if d.get("source") == "csv:TESTDISB123"]
    assert rows
    # Ravi Test donation row exists
    assert any(d.get("donor_name") == "Ravi Test" and d.get("tag_type") == "Individual"
               for d in rows)
    # Anonymous row exists (third CSV row had blank donor)
    assert any(d.get("account_name") == "Anonymous (AF USA)" for d in rows)
    # Re-importing the same CSV is idempotent (no row count blow-up)
    res2 = server.importBenevityCSV(USER, BENEVITY_CSV, "TESTDISB123.csv")
    rows2 = [d for d in webdb.rows("donations") if d.get("source") == "csv:TESTDISB123"]
    assert len(rows2) == len(rows)


def test_pipeline_institution_donation_without_grant():
    # A Foundation that GAVE but has NO grant must surface in the institutions rollup;
    # one WITH a grant (Example Foundation) must NOT (already in the grants section — no double-count).
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-WAMX", "account_name": "WAMX Foundation",
                              "type": "Foundation", "created_by": "t", "created_at": now})
    webdb.insert("donations", {"donation_id": "DON-WAMX", "platform": "Fidelity",
                               "date": "2026-05-12", "year": "2026", "currency": "USD",
                               "amount": 50000.0, "amount_usd": 50000.0,
                               "donor_name": "WAMX Foundation", "account_name": "WAMX Foundation",
                               "account_id": "ACC-WAMX", "tag_type": "Institution",
                               "entity": "AF USA", "ingested_at": now})
    usa = server.getPipeline(USER)["AF USA"]
    insts = {i["account_id"] for i in usa["institutions"]}
    assert "ACC-WAMX" in insts, "donation-only institution surfaces on Giving"
    assert "ACC-EXAMPLE" not in insts, "an institution with a grant is not double-counted"
    wam = next(i for i in usa["institutions"] if i["account_id"] == "ACC-WAMX")
    assert wam["total"] == 50000.0 and wam["cur_fy"] == 50000.0
    # ...and the account page flags it (gift, no grant) + still has no archived grants.
    full = server.getDonorFull(USER, "ACC-WAMX")
    assert full["needs_grant_record"] is True
    assert full["archived_grants"] == []


def test_pipeline_foreign_currency_gifts_convert_to_the_entity_currency():
    # A USD gift to AF India's Benevity listing used to be added to rupee totals as rupees
    # ($7,000 showed as Rs 7,000). It is AF India money, so it stays on India, converted.
    import fx
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-IND-RAVI", "account_name": "Ravi Test",
                              "type": "Individual", "created_by": "t", "created_at": now})
    webdb.insert("accounts", {"account_id": "ACC-ACMEX", "account_name": "Acme Trust",
                              "type": "Foundation", "created_by": "t", "created_at": now})
    for did, aid, cur, amt in (("DON-FX1", "ACC-IND-RAVI", "USD", 100.0),
                               ("DON-FX2", "ACC-IND-RAVI", "INR", 500.0),
                               ("DON-FX3", "ACC-ACMEX", "GBP", 10.0)):
        webdb.insert("donations", {"donation_id": did, "platform": "Benevity-India",
                                   "date": "2026-05-12", "year": "2026", "currency": cur,
                                   "amount": amt, "account_id": aid, "account_name": "x",
                                   "tag_type": "Individual", "entity": "AF India", "ingested_at": now})
    ind = server.getPipeline(USER)["AF India"]
    ravi = next(i for i in ind["individuals"] if i["account_id"] == "ACC-IND-RAVI")
    assert ravi["currency"] == "INR" and ravi["fx"] == "USD"
    assert ravi["cur_fy"] == 100.0 * fx.RATES_TO_INR["USD"] + 500.0
    acme = next(i for i in ind["institutions"] if i["account_id"] == "ACC-ACMEX")
    assert acme["currency"] == "INR" and acme["fx"] == "GBP"
    assert acme["total"] == 10.0 * fx.RATES_TO_INR["GBP"]


def test_fx_refuses_a_currency_it_has_no_rate_for():
    import fx
    assert fx.convert(5, "", "INR") == 5.0 and fx.note("INR", "INR") == ""
    with pytest.raises(ValueError):
        fx.convert(5, "JPY", "INR")


def test_getdonorfull_archived_grant_surfaces_and_clears_flag():
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-EXC", "account_name": "Example Corp Ltd",
                              "type": "Corporate", "created_by": "t", "created_at": now})
    webdb.insert("donations", {"donation_id": "DON-EXC", "platform": "Bank", "date": "2026-05-01",
                               "year": "2026", "currency": "INR", "amount": 100.0,
                               "account_name": "Example Corp Ltd", "account_id": "ACC-EXC",
                               "tag_type": "Institution", "entity": "AF India", "ingested_at": now})
    webdb.insert("grants", {"grant_id": "GR-dead", "account": "Example Corp Ltd", "grant_name": "old dup",
                            "grant_code": "EXC-JNV", "status": "Sent", "archived": "1",
                            "created_by": "t", "created_at": now})
    full = server.getDonorFull(USER, "ACC-EXC")
    # an archived grant is NOT a live grant record, so the flag still fires...
    assert full["needs_grant_record"] is True
    # ...and the archived grant is surfaced (with its code) for the toggle.
    assert [g["id"] for g in full["archived_grants"]] == ["GR-dead"]
    assert full["archived_grants"][0]["grant_code"] == "EXC-JNV"


def test_search_returns_archived_records_flagged(crm_full):
    """Archived records must be FINDABLE, not hidden. Dropping them from search is how
    someone concludes a record was deleted — they had no route to it but the Bin."""
    for fn, key, id_key in (
        (server.searchAccounts, "accounts", "account_id"),
        (server.searchContacts, "contacts", "contact_id"),
        (server.searchGrants, "grants", "grant_id"),
    ):
        rows = fn(crm_full.user, "")[key]
        assert rows, f"{key}: nothing returned"
        assert all("archived" in r for r in rows), f"{key}: missing the archived flag"
        # live rows sort ahead of archived ones, so a search never leads with a dead record
        flags = [bool(r["archived"]) for r in rows]
        assert flags == sorted(flags), f"{key}: archived rows are not sorted last"


def test_giving_totals_exclude_non_donations(crm_full, monkeypatch):
    """An account's lifetime giving counts GIFTS, not every row tagged to it.

    `donations` holds every movement of money. Six accounts were overstated because the two
    per-account rollups ignored NON_DONATION_TAGS: a reimbursement to a funder read as a
    $2,608 gift, a person was credited with a $2,000 aggregator lump, and YouTube ad revenue
    counted as giving. Each case below is one that was really in the data.
    """
    rows = [
        {"donation_id": "D-GIFT", "account_id": "ACC-X", "tag_type": "Individual",
         "amount": 100.0, "amount_usd": 100.0, "currency": "USD"},
        {"donation_id": "D-REIMB", "account_id": "ACC-X", "tag_type": "Reimbursement",
         "amount": 2608.37, "amount_usd": 2608.37, "currency": "USD"},
        {"donation_id": "D-LUMP", "account_id": "ACC-X", "tag_type": "Bank-Deposit",
         "amount": 2000.0, "amount_usd": 2000.0, "currency": "USD"},
        {"donation_id": "D-REV", "account_id": "ACC-X", "tag_type": "Revenue",
         "amount": 100.69, "amount_usd": 100.69, "currency": "USD"},
        {"donation_id": "D-DEBIT", "account_id": "ACC-X", "tag_type": "Bank-Debit",
         "amount": -5000.0, "amount_usd": -5000.0, "currency": "USD"},
    ]
    monkeypatch.setattr(server.webdb, "rows", lambda t, *a, **k: rows if t == "donations" else [])

    assert server._donations_by_account() == {"ACC-X": 100.0}
    assert server._donations_ccy_by_account() == {"ACC-X": {"USD": 100.0}}
    # the debit is the one that would have gone NEGATIVE, not merely high
    assert server._is_giving(rows[4]) is False
