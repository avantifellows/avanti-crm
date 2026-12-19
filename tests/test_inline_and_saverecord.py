"""PR-2B/2C/2D correctness fixes:
- setInlineField validates ALL enum fields via SCHEMA (bad grant status rejected).
- getCostCentreFunding: AF-USA grants use fy26 (calendar year); Signed = confirmed.
- saveRecord edit of a merged/deleted row errors instead of writing a phantom edit.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import server  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


# --- 2B: inline enum validation -------------------------------------------------
def test_inline_rejects_bad_grant_status(db):
    # A budget line keeps the committed-budget gate quiet (flexibility no longer excuses it)
    _budget_lines_table(["GR-1"])
    webdb.insert("grants", {"grant_id": "GR-1", "grant_code": "GR-1", "account": "X",
                            "grant_name": "FY27", "status": "Sent",
                            "created_by": "t", "created_at": webdb.now_iso()})
    with pytest.raises(ValueError):
        server.setInlineField("u", "grant", "GR-1", "status", "Prospect")   # not in grant_status
    # a valid status goes through
    r = server.setInlineField("u", "grant", "GR-1", "status", "Signed")
    assert r["ok"] and webdb.one("grants", "grant_id", "GR-1")["status"] == "Signed"


def test_inline_rejects_bad_currency_entity_likelihood(db):
    webdb.insert("grants", {"grant_id": "GR-2", "account": "X", "grant_name": "g",
                            "created_by": "t", "created_at": webdb.now_iso()})
    for f, bad in (("currency", "EUR"), ("entity", "AF UK"), ("likelihood", "Maybe")):
        with pytest.raises(ValueError):
            server.setInlineField("u", "grant", "GR-2", f, bad)
    # valid values accepted
    assert server.setInlineField("u", "grant", "GR-2", "likelihood", "High")["ok"]


def test_grant_code_archived_dup_does_not_block_and_is_freed(db):
    """An ARCHIVED grant squatting a human code must not block a live grant from taking
    it; setting it on the live grant frees the archived dup back to its id. (EXC-JNV bug.)"""
    webdb.insert("grants", {"grant_id": "GR-dead", "account": "Example Corp", "grant_name": "old dup",
                            "grant_code": "EXC-JNV", "archived": "1",
                            "created_by": "t", "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-live", "account": "Example Corp", "grant_name": "JNV Lucknow",
                            "grant_code": "GR-live", "status": "Signed",
                            "created_by": "t", "created_at": webdb.now_iso()})
    r = server.setInlineField("u", "grant", "GR-live", "grant_code", "EXC-JNV")
    assert r["ok"] and webdb.one("grants", "grant_id", "GR-live")["grant_code"] == "EXC-JNV"
    assert webdb.one("grants", "grant_id", "GR-dead")["grant_code"] == "GR-dead"  # freed


def test_grant_code_live_dup_still_blocks(db):
    webdb.insert("grants", {"grant_id": "GR-a", "account": "X", "grant_name": "a",
                            "grant_code": "DUP", "created_by": "t", "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-b", "account": "X", "grant_name": "b",
                            "grant_code": "GR-b", "created_by": "t", "created_at": webdb.now_iso()})
    with pytest.raises(Exception):
        server.setInlineField("u", "grant", "GR-b", "grant_code", "DUP")


def test_search_grants_matches_grant_code(db):
    webdb.insert("grants", {"grant_id": "GR-x", "account": "Example Corp", "grant_name": "Lucknow",
                            "grant_code": "EXC-JNV", "status": "Signed",
                            "created_by": "t", "created_at": webdb.now_iso()})
    res = server.searchGrants("u", "exc-jnv")
    ids = [g["grant_id"] for g in res["grants"]]
    assert "GR-x" in ids
    assert res["grants"][ids.index("GR-x")]["grant_code"] == "EXC-JNV"


# --- 2D: saveRecord edit of a missing row --------------------------------------
def test_saverecord_missing_row_errors_no_phantom_log(db):
    r = server.saveRecord("u", {"table": "Accounts", "rowNum": "ACC-GONE",
                                "values": {"account_name": "Ghost", "type": "Foundation"}})
    assert "error" in r and "no longer exists" in r["error"].lower()
    # no phantom changelog row written for the missing id
    logs = [x for x in webdb.rows("changelog") if x.get("row_id") == "ACC-GONE"]
    assert logs == []


# --- enum resolution is per-table (status → grant_status on grants, not comms) ---
def test_inline_owner_poc_reassignment(db):
    """Owner/POC (fr_poc/owner, board_poc) are now inline-editable on accounts+contacts
    (was form-only; a donor reassignment pain). setInlineField must accept them."""
    webdb.insert("accounts", {"account_id": "ACC-D", "account_name": "Dev Example", "type": "Individual", "fr_poc": "SP"})
    r = server.setInlineField("u", "account", "ACC-D", "fr_poc", "AK")
    assert r["ok"] and webdb.one("accounts", "account_id", "ACC-D")["fr_poc"] == "AK"
    assert server.setInlineField("u", "account", "ACC-D", "board_poc", "VG")["ok"]
    webdb.insert("contacts", {"contact_id": "C-9", "full_name": "X", "owner": "SP"})
    assert server.setInlineField("u", "contact", "C-9", "owner", "AK")["ok"]
    assert webdb.one("contacts", "contact_id", "C-9")["owner"] == "AK"
    assert server.setInlineField("u", "contact", "C-9", "board_poc", "VG")["ok"]


def test_webbootstrap_exposes_pickers(db, monkeypatch):
    monkeypatch.setattr(server, "_is_editor", lambda u: True)
    b = server.webBootstrap("u@x")
    assert "all_people" in b and "board_people" in b   # widened owner picker + board picker


def test_inline_enum_key_is_per_table():
    assert server._inline_enum_key("grants", "status") == "grant_status"
    assert server._inline_enum_key("grants", "likelihood") == "likelihood"   # ENUMS-name fallback
    assert server._inline_enum_key("comms_engagements", "status") == "comms_status"
    assert server._inline_enum_key("grants", "grant_name") is None           # free text


# --- 2F: archived flag footgun ("0" must read as NOT archived) -------------------
def test_is_archived_treats_zero_as_false():
    # bare bool("0") is True — the whole point of _is_archived is to not do that.
    assert server._is_archived("0") is False
    assert server._is_archived("") is False
    assert server._is_archived(None) is False
    assert server._is_archived("false") is False
    assert server._is_archived("1") is True
    assert server._is_archived("yes") is True


def test_getformconfig_archived_flag_respects_zero(db):
    webdb.insert("accounts", {"account_id": "ACC-Z", "account_name": "Z", "type": "Foundation",
                              "archived": "0", "created_by": "t", "created_at": webdb.now_iso()})
    cfg = server.getFormConfig("u", "Accounts", "ACC-Z")
    assert cfg["archived"] is False   # "0" is a live record, not archived


# --- grant_code: editable, unique, non-blank, seeded (feature #1 / budget sync) -----
def test_grant_code_unique_and_nonblank(db):
    webdb.insert("grants", {"grant_id": "GR-A", "grant_code": "SMP-ALM", "account": "X",
                            "grant_name": "A", "created_by": "t", "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-B", "grant_code": "SMP-PMU", "account": "Y",
                            "grant_name": "B", "created_by": "t", "created_at": webdb.now_iso()})
    with pytest.raises(ValueError):
        server.setInlineField("u", "grant", "GR-B", "grant_code", "")            # blank rejected
    with pytest.raises(ValueError):
        server.setInlineField("u", "grant", "GR-B", "grant_code", "smp-alm")     # dup (case-insensitive)
    r = server.setInlineField("u", "grant", "GR-B", "grant_code", "EXC-JNV")     # unique ok
    assert r["ok"] and webdb.one("grants", "grant_id", "GR-B")["grant_code"] == "EXC-JNV"


def test_grant_create_requires_a_human_code(db):
    """It used to default to the auto id, which left 13 live grants out of every budget
    join. Creation now refuses a blank code, and refuses the auto id posing as one."""
    with pytest.raises(ValueError):
        server.saveRecord("u", {"table": "Grants", "values": {"grant_name": "New", "entity": "AF USA"}})
    with pytest.raises(ValueError):
        server.saveRecord("u", {"table": "Grants", "values": {
            "grant_name": "New", "entity": "AF USA", "grant_code": "GR-deadbeef"}})
    r = server.saveRecord("u", {"table": "Grants", "values": {
        "grant_name": "New", "entity": "AF USA", "grant_code": "NEW-ORG"}})
    assert webdb.one("grants", "grant_id", r["id"])["grant_code"] == "NEW-ORG"


def test_af_usa_grants_refuse_inr_on_every_write_path(db):
    """An AF USA grant is booked in USD: create, form edit and inline edit (either field) all refuse
    INR, and the inline order trap is covered — entity → AF USA while still INR is refused too."""
    with pytest.raises(ValueError, match="USD"):
        server.saveRecord("u", {"table": "Grants", "values": {
            "grant_name": "Rupees", "entity": "AF USA", "currency": "INR", "grant_code": "RUP-ORG"}})
    r = server.saveRecord("u", {"table": "Grants", "values": {
        "grant_name": "Dollars", "entity": "AF USA", "currency": "USD", "grant_code": "DOL-ORG"}})
    with pytest.raises(ValueError, match="USD"):
        server.saveRecord("u", {"table": "Grants", "rowNum": r["id"], "values": {
            "grant_name": "Dollars", "entity": "AF USA", "currency": "INR", "grant_code": "DOL-ORG"}})
    with pytest.raises(ValueError, match="USD"):
        server.setInlineField("u", "grant", r["id"], "currency", "INR")
    i = server.saveRecord("u", {"table": "Grants", "values": {
        "grant_name": "India", "entity": "AF India", "currency": "INR", "grant_code": "TST-ORG"}})
    with pytest.raises(ValueError, match="USD"):
        server.setInlineField("u", "grant", i["id"], "entity", "AF USA")
    assert webdb.one("grants", "grant_id", r["id"])["currency"] == "USD"
    assert webdb.one("grants", "grant_id", i["id"])["entity"] == "AF India"


def test_grant_edit_keeps_the_stored_code_when_the_form_omits_it(db):
    """saveRecord on edit is full-record; a partial dict must not blank the join key."""
    r = server.saveRecord("u", {"table": "Grants", "values": {
        "grant_name": "Keep", "entity": "AF India", "grant_code": "KEEP-ORG"}})
    _budget_lines_table(["KEEP-ORG"])                      # satisfies the committed-budget gate
    server.saveRecord("u", {"table": "Grants", "rowNum": r["id"],
                            "values": {"grant_name": "Keep", "status": "Approved"}})
    row = webdb.one("grants", "grant_id", r["id"])
    assert row["grant_code"] == "KEEP-ORG" and row["status"] == "Approved"


def test_migration_seeds_grant_code_from_id(db):
    webdb.insert("grants", {"grant_id": "GR-EMPTY", "account": "X", "grant_name": "E",
                            "created_by": "t", "created_at": webdb.now_iso()})
    webdb._migrate_grant_codes()
    assert webdb.one("grants", "grant_id", "GR-EMPTY")["grant_code"] == "GR-EMPTY"


def test_migration_parks_an_archived_dup_whose_id_is_the_code(db):
    """The SMP-COE case: the archived squatter's grant_id WAS the code, so the old
    "reset it to its id" freed nothing and the duplicate survived in prod for weeks."""
    webdb.insert("grants", {"grant_id": "SMP-COE", "grant_code": "SMP-COE", "account": "Sample Corp",
                            "grant_name": "old", "status": "Approved", "archived": "1",
                            "created_by": "t", "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-mic", "grant_code": "SMP-COE", "account": "Sample Corp",
                            "grant_name": "live", "status": "Signed",
                            "created_by": "t", "created_at": webdb.now_iso()})
    webdb._migrate_park_dup_grant_codes()
    assert webdb.one("grants", "grant_id", "GR-mic")["grant_code"] == "SMP-COE"
    assert webdb.one("grants", "grant_id", "SMP-COE")["grant_code"] == "SMP-COE-OLD"
    webdb._migrate_park_dup_grant_codes()          # idempotent
    assert webdb.one("grants", "grant_id", "SMP-COE")["grant_code"] == "SMP-COE-OLD"


def _budget_lines_table(codes):
    """budget_lines is built by the nightly pipeline, not by HUMAN_DDL, so a test that needs
    the budget gate to actually fire has to stand the table up itself."""
    import sqlite3
    c = sqlite3.connect(webdb.DB_PATH)
    c.execute("CREATE TABLE IF NOT EXISTS budget_lines (grant_code TEXT, donor_name TEXT)")
    c.executemany("INSERT INTO budget_lines VALUES (?,?)", [(x, "D") for x in codes])
    c.commit(); c.close()


def test_a_grant_can_be_approved_before_its_budget_and_is_flagged_until_then(db):
    """2026-09-29: approval no longer waits for the Budget app. A grant moves to
    Approved/Signed without line items, and carries the red "No budget" flag until they land —
    the gap is surfaced, not blocked. (Until then the move was REFUSED with BUDGET_REQUIRED.)"""
    import grant_guards as gg
    _budget_lines_table(["HAS-BUDGET"])
    for gid, code, flex in (("GR-nb", "NOB-COE", ""),
                            ("GR-flex", "FLX-ORG", "Flexible"),
                            ("GR-ok", "HAS-BUDGET", "")):
        webdb.insert("grants", {"grant_id": gid, "grant_code": code, "account": "X",
                                "grant_name": gid, "status": "Sent",
                                "cost_centre": "JNV Bundi -  CoE",
                                "grant_flexibility": flex, "entity": "AF India",
                                "created_by": "t", "created_at": webdb.now_iso()})
    # an unbudgeted grant is approved — the write lands
    assert server.setInlineField("u", "grant", "GR-nb", "status", "Approved")["ok"]
    row = webdb.one("grants", "grant_id", "GR-nb")
    assert row["status"] == "Approved"
    # …and is flagged from that moment, until the Budget app holds its line items
    assert "no line items" in gg.budget_gap(row, gg.budget_codes(), server._grant_phase("Approved"))
    # a flexible, unbudgeted grant too — the flag says how cheap the fix is
    assert server.setInlineField("u", "grant", "GR-flex", "status", "Signed")["ok"]
    assert "General Funds" in gg.budget_gap(webdb.one("grants", "grant_id", "GR-flex"), gg.budget_codes(),
                                             server._grant_phase("Signed"))
    # a budgeted grant carries no flag
    assert server.setInlineField("u", "grant", "GR-ok", "status", "Signed")["ok"]
    assert gg.budget_gap(webdb.one("grants", "grant_id", "GR-ok"), gg.budget_codes(),
                         server._grant_phase("Signed")) == ""


def test_bulk_approval_of_unbudgeted_grants_goes_through(db):
    """The bulk path lost its gate with the other two (2026-09-29): unbudgeted grants move to
    Approved together, and each carries the "No budget" flag until the Budget app has them."""
    import grant_guards as gg
    _budget_lines_table([])
    for gid in ("GR-b1", "GR-b2"):
        webdb.insert("grants", {"grant_id": gid, "grant_code": gid.upper() + "-COE", "account": "X",
                                "grant_name": gid, "status": "Sent", "cost_centre": "JNV Bundi -  CoE",
                                "entity": "AF India",
                                "created_by": "t", "created_at": webdb.now_iso()})
    assert server.bulkSetGrantStatus("u", ["GR-b1", "GR-b2"], "Approved")["ok"]
    for gid in ("GR-b1", "GR-b2"):
        row = webdb.one("grants", "grant_id", gid)
        assert row["status"] == "Approved"
        assert gg.budget_gap(row, gg.budget_codes(), server._grant_phase("Approved"))


def test_bulk_gate_ignores_an_id_with_no_grant(db):
    """An id that matches no grant no-ops: a grant deleted in another tab must not break a
    whole bulk move."""
    _budget_lines_table(["OK-COE"])
    webdb.insert("grants", {"grant_id": "GR-ok2", "grant_code": "OK-COE", "account": "X",
                            "grant_name": "ok", "status": "Sent", "entity": "AF India",
                            "cost_centre": "JNV Bundi -  CoE",
                            "created_by": "t", "created_at": webdb.now_iso()})
    r = server.bulkSetGrantStatus("u", ["GR-ok2", "GR-does-not-exist"], "Approved")
    assert r["ok"] and webdb.one("grants", "grant_id", "GR-ok2")["status"] == "Approved"
