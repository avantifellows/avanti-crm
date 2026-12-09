"""Funder type (CSR / Corporate / Individual / Foundation / Award) — surfaced on Giving + at account level.

It already existed as a column on `grants` and a filter on the Giving page, but was blank on
176 of 275 grants, which is why it was never readable off a row. Three things now hold it up
and each is pinned here:

  * one owner for the vocabulary and the account→grant mapping (`funder_type`),
  * a one-shot backfill of the blanks (`webdb._migrate_grant_type_from_account`) that does
    NOT re-fill a type an editor later clears on purpose,
  * the three accounts the backfill cannot get right, corrected absolutely,
  * inheritance on create, so the blanks don't come back grant by grant.
"""
import sqlite3

import pytest

import funder_type
import org_config

# The asserted list is Avanti's private config; the tests carry their own.
FIXES = {"Asha Example": "Individual", "Avanti Fellows USA (AF USA)": "Foundation",
         "Ravi Test": "Individual", "Example Corp Foundation": "CSR"}


@pytest.fixture(autouse=True)
def _fixes():
    with org_config.override(funder_type_account_fixes=FIXES):
        yield


USER = "owner@example.org"


# ---------------------------------------------------------------- the pure rules

def test_a_corporate_account_gives_corporate_never_csr():
    """CSR is a finance classification (Section 135 money), not something the account type can
    tell: a foreign company's gift and every AF USA company gift are corporate but not CSR.
    So a Corporate account implies `Corporate`, and only a person sets CSR (2026-11-19)."""
    assert funder_type.from_account_type("Corporate") == "Corporate"
    assert "CSR" not in funder_type.FROM_ACCOUNT_TYPE.values()
    assert funder_type.from_account_type("Foundation") == "Foundation"
    assert funder_type.from_account_type("Individual") == "Individual"


def test_platform_and_revenue_are_their_own_funder_type():
    """Platform (a giving conduit AF disaggregates) and Revenue (earned income) are real
    funder types, not variants of Individual — they roll up as themselves (item 7)."""
    assert funder_type.from_account_type("Platform") == "Platform"
    assert funder_type.from_account_type("Revenue") == "Revenue"


def test_an_account_type_that_implies_nothing_stays_blank():
    """`Other` / untyped is not a funder type. A dash beats a guess written into canonical.
    `AF USA Donor` used to leak in here — item 7 retyped those accounts to a real kind."""
    for t in ("Other", "", None, "AF USA Donor"):
        assert funder_type.from_account_type(t) == ""


def test_award_is_never_inherited():
    """An award is a competition we entered, not a property of the funder — only a human sets it."""
    assert "Award" not in funder_type.FROM_ACCOUNT_TYPE.values()


def test_corporate_is_a_grant_type_not_an_alias_for_csr():
    """`Corporate` once folded to CSR on every boot. It is its own grant type now, so the fold
    would silently re-stamp CSR on every non-CSR company grant."""
    assert funder_type.normalize("Corporate") == "Corporate"
    assert funder_type.normalize(" corporate ") == "Corporate"
    assert funder_type.normalize(" csr ") == "CSR"
    assert funder_type.normalize("") == ""


def test_a_grant_uses_its_own_type_over_the_accounts():
    assert funder_type.for_grant({"grant_type": "Award"}, "Corporate") == "Award"
    assert funder_type.for_grant({"grant_type": ""}, "Corporate") == "Corporate"
    assert funder_type.for_grant({}, "Other") == ""


def test_an_account_rolls_up_its_grants():
    assert funder_type.for_account(["CSR", "CSR"], "Corporate") == "CSR"
    # blanks among typed grants don't make it Mixed
    assert funder_type.for_account(["", "Foundation"], "Corporate") == "Foundation"


def test_an_account_whose_grants_disagree_is_mixed():
    """Post-backfill only three accounts did this, and all three turned out to be data to
    fix, not a split to display (funder_type.account_fixes()) — but the rule still has to
    hold for the next one."""
    assert funder_type.for_account(["Individual", "Foundation"], "Foundation") == funder_type.MIXED


def test_an_account_with_no_typed_grant_falls_back_to_its_own_type():
    """A donor who gave without a grant record still classifies — that panel has the column too."""
    assert funder_type.for_account([], "Corporate") == "Corporate"
    assert funder_type.for_account(["", ""], "Individual") == "Individual"


# ---------------------------------------------------------------- the backfill

@pytest.fixture
def crm(tmp_path, monkeypatch):
    """Four accounts covering every mapping outcome, and the grant shapes the backfill meets."""
    import datastore
    import server
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    for aid, name, typ in (("ACC-CO", "Northwind Industries", "Corporate"),
                           ("ACC-FDN", "Example Foundation", "Foundation"),
                           ("ACC-IND", "Priya Rao", "Individual"),
                           ("ACC-OTH", "Odd One", "Other"),
                           # the three whose account type infers the WRONG funder type
                           ("ACC-ASD", "Asha Example", "Foundation"),
                           ("ACC-AFUSA", "Avanti Fellows USA (AF USA)", "Foundation"),
                           ("ACC-RAVITEST", "Ravi Test", "Corporate")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": typ,
                                  "fc_nfc": "NFC", "archived": ""})
    for gid, acct, gtype, arch in (("G-CO", "Northwind Industries", "", ""),            # blank → Corporate
                                   ("G-FDN", "Example Foundation", "", ""),  # blank → Foundation
                                   ("G-IND", "Priya Rao", "", ""),          # blank → Individual
                                   ("G-OTH", "Odd One", "", ""),            # implies nothing
                                   ("G-SET", "Northwind Industries", "Award", ""),       # a human's pick
                                   ("G-LEAK", "Northwind Industries", "corporate", ""),  # wrong case
                                   ("G-ARCH", "Northwind Industries", "", "1"),          # archived, still a fact
                                   # account_fixes(): the account type infers the wrong answer
                                   ("G-AEX-CORPINT", "Asha Example", "Foundation", ""),
                                   ("G-AEX-CORPUS", "Asha Example", "Foundation", "1"),
                                   ("G-AEX-GIS", "Asha Example", "Individual", ""),
                                   ("G-AFU-ORG", "Avanti Fellows USA (AF USA)", "Foundation", ""),
                                   ("G-AFU-NTS", "Avanti Fellows USA (AF USA)", "Individual", ""),
                                   ("G-AFU-FY24", "Avanti Fellows USA (AF USA)", "", ""),
                                   ("G-RVT-ASK", "Ravi Test", "Individual", ""),
                                   ("G-RVT-CULT", "Ravi Test", "", "")):
        webdb.insert("grants", {"grant_id": gid, "grant_code": gid, "account": acct,
                                "grant_name": gid, "status": "Approved", "grant_type": gtype,
                                "entity": "AF India", "currency": "INR",
                                "fy27_amount": "1000000", "archived": arch})
    _clear_flag(db)
    return server, webdb, db


def _clear_flag(db, *keys):
    """ensure_schema() already ran every migration, so re-arm the run-once flags."""
    with sqlite3.connect(db) as c:
        if keys:
            for k in keys:
                c.execute("DELETE FROM app_config WHERE key=?", (k,))
        else:
            c.execute("DELETE FROM app_config WHERE key LIKE 'grant_type_%'")


def _types(webdb):
    return {g["grant_id"]: (g.get("grant_type") or "") for g in webdb.rows("grants")}


def test_the_backfill_inherits_the_account_type(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    t = _types(webdb)
    assert t["G-CO"] == "Corporate"
    assert t["G-FDN"] == "Foundation"
    assert t["G-IND"] == "Individual"


def test_it_leaves_a_type_it_cannot_infer_blank(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-OTH"] == ""


def test_it_never_overwrites_a_type_someone_set(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-SET"] == "Award"


def test_it_folds_the_case_onto_the_enum(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-LEAK"] == "Corporate"


def test_an_archived_grant_is_typed_too(crm):
    """The archived-grants table on the account page renders the same pill."""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-ARCH"] == "Corporate"


def test_a_second_run_changes_nothing(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    before = _types(webdb)
    webdb._migrate_grant_type_from_account()
    assert _types(webdb) == before


def test_a_type_cleared_on_purpose_stays_cleared(crm):
    """The run-once flag is the point: without it, every restart would undo an editor's
    deliberate blank. (The alias fold has no such flag — that value is never right.)"""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    webdb.update_fields("grants", "grant_id", "G-CO", {"grant_type": ""})
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-CO"] == ""


def test_a_corporate_grant_is_not_folded_back_to_csr_on_boot(crm):
    """The boot-time fold runs every start. It must leave `Corporate` alone, or a Corporate grant
    goes back to CSR within the hour (startup migrations re-run on every cron job)."""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()          # sets the flag
    webdb.update_fields("grants", "grant_id", "G-SET", {"grant_type": "Corporate"})
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-SET"] == "Corporate"


def test_the_case_fold_still_runs_after_the_flag_is_set(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()          # sets the flag
    webdb.update_fields("grants", "grant_id", "G-SET", {"grant_type": "csr"})
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-SET"] == "CSR"


# ---------------------------------------------------------------- the three hand-fixed accounts

def test_the_individual_with_many_grants_reads_individual(crm):
    """Asha Example is an individual who holds several grants (2026-09-10). The
    ACCOUNT stays typed Foundation on purpose — a one-shot reparenting set it because the account
    holds a corpus, and it drives receipting — so only the funder type is corrected."""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    t = _types(webdb)
    assert t["G-AEX-CORPINT"] == "Individual"
    assert t["G-AEX-GIS"] == "Individual"
    assert webdb.one("accounts", "account_id", "ACC-ASD")["type"] == "Foundation"


def test_af_usa_is_a_foundation_to_af_india(crm):
    """Whoever's gift AF USA is passing through, from AF India's books it is a foundation —
    including the grants named after the individual behind them."""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    t = _types(webdb)
    assert t["G-AFU-NTS"] == "Foundation"      # was Individual
    assert t["G-AFU-FY24"] == "Foundation"     # was blank
    assert t["G-AFU-ORG"] == "Foundation"


def test_kuldip_is_the_individual_his_grant_says(crm):
    """The account is typed Corporate, which would infer Corporate for its blank cultivation
    grant — the ask is personal, as the other grant already said."""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    t = _types(webdb)
    assert t["G-RVT-ASK"] == "Individual"
    assert t["G-RVT-CULT"] == "Individual"     # NOT Corporate from the account type


def test_the_fixes_reach_archived_grants_too(crm):
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-AEX-CORPUS"] == "Individual"


def test_none_of_the_three_is_mixed_afterwards(crm):
    """The whole point: they were the only three accounts that split on Giving."""
    server, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    by = {a["name"]: a["funder_type"] for a in server.listDonors(USER)}
    assert by["Asha Example"] == "Individual"
    assert by["Avanti Fellows USA (AF USA)"] == "Foundation"
    assert by["Ravi Test"] == "Individual"


def test_the_fixes_apply_even_when_the_backfill_already_ran(crm):
    """Its own run-once flag — a staging/dev database that booted the earlier build has the
    backfill flag set, and must still pick these up."""
    _, webdb, db = crm
    import funder_type as ft
    key = "grant_type_account_fixes_" + ft.fixes_version()
    webdb._migrate_grant_type_from_account()             # sets BOTH keys
    webdb.update_fields("grants", "grant_id", "G-RVT-CULT", {"grant_type": "CSR"})
    _clear_flag(db, key)                                  # only the fixes key re-armed
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-RVT-CULT"] == "Individual"


def test_a_second_run_leaves_the_fixes_alone(crm):
    """Absolute SETs behind a flag: an editor who retypes one of these afterwards keeps it."""
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    webdb.update_fields("grants", "grant_id", "G-RVT-ASK", {"grant_type": "CSR"})
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-RVT-ASK"] == "CSR"


def test_the_csr_list_overrides_a_foundation_typed_grant(crm):
    """The CSR funders were read off the live list (2026-09-10). The ones that needed the
    fix were typed Foundation — a company foundation or a
    plain mis-type — and the account type could not have
    inferred it, since a Foundation account infers Foundation."""
    _, webdb, _ = crm
    webdb.insert("accounts", {"account_id": "ACC-EXC", "account_name": "Example Corp Foundation",
                              "type": "Foundation", "archived": ""})
    webdb.insert("grants", {"grant_id": "G-EXC", "grant_code": "EXC-COE",
                            "account": "Example Corp Foundation", "grant_name": "CoE",
                            "status": "Approved", "grant_type": "Foundation",
                            "entity": "AF India", "currency": "INR", "archived": ""})
    webdb._migrate_grant_type_from_account()
    assert _types(webdb)["G-EXC"] == "CSR"


def test_a_philanthropic_trust_is_not_on_the_csr_list():
    """A philanthropic trust, not a company's statutory spend — the distinction the list keeps."""
    assert "Example Trust" not in funder_type.account_fixes()


def test_every_listed_type_is_a_real_grant_type():
    """A typo in the list would write a value the form's enum rejects."""
    for acct, t in funder_type.account_fixes().items():
        assert t in funder_type.GRANT_TYPES, acct


def test_adding_to_the_list_re_applies_it(crm):
    """The failure this guards: append an account, deploy, and nothing happens because the
    run-once flag was set by the previous release. The key carries a digest of the list."""
    import funder_type as ft
    _, webdb, _ = crm
    webdb._migrate_grant_type_from_account()
    before = ft.fixes_version()
    webdb.update_fields("grants", "grant_id", "G-FDN", {"grant_type": "Foundation"})
    with org_config.override(funder_type_account_fixes={**FIXES, "Example Foundation": "CSR"}):
        assert ft.fixes_version() != before          # the list changes ⇒ a new key
        webdb._migrate_grant_type_from_account()
        assert _types(webdb)["G-FDN"] == "CSR"


# ---------------------------------------------------------------- what the pages get

def test_giving_rows_carry_the_effective_type(crm):
    """The Giving Type column reads `grant_type` off the row, so getPipeline must send the
    effective value — not a blank for a grant created after the backfill."""
    server, webdb, _ = crm
    rows = {g["grant_name"]: g for g in server.getPipeline(USER, 0)["AF India"]["grants"]}
    assert rows["G-CO"]["grant_type"] == "Corporate"  # never backfilled in this test
    assert rows["G-LEAK"]["grant_type"] == "Corporate"  # folded on read
    assert rows["G-SET"]["grant_type"] == "Award"
    assert rows["G-OTH"]["grant_type"] == ""


def test_the_accounts_list_carries_the_rolled_up_type(crm):
    server, webdb, _ = crm
    by = {a["name"]: a for a in server.listDonors(USER)}
    assert by["Example Foundation"]["funder_type"] == "Foundation"
    assert by["Odd One"]["funder_type"] == ""
    # Northwind holds Award + Corporate + a blank (→Corporate) → genuinely two types
    assert by["Northwind Industries"]["funder_type"] == funder_type.MIXED


def test_a_new_grant_inherits_its_accounts_type(crm):
    """Quick-create doesn't ask for a type at all, so the server has to fill it — otherwise
    the backfill would need re-running for every grant created after it."""
    server, webdb, _ = crm
    res = server.saveRecord(USER, {"table": "Grants", "values": {
        "account": "Example Foundation", "grant_name": "New ask", "grant_code": "EXF-NEW",
        "status": "Sent", "entity": "AF India", "currency": "INR"}})
    assert webdb.one("grants", "grant_id", res["id"])["grant_type"] == "Foundation"


def test_an_explicit_pick_on_create_wins(crm):
    server, webdb, _ = crm
    res = server.saveRecord(USER, {"table": "Grants", "values": {
        "account": "Example Foundation", "grant_name": "A prize", "grant_code": "EXF-AWD",
        "grant_type": "Award", "status": "Sent", "entity": "AF India", "currency": "INR"}})
    assert webdb.one("grants", "grant_id", res["id"])["grant_type"] == "Award"


def test_create_against_an_untyped_account_stays_blank(crm):
    server, webdb, _ = crm
    res = server.saveRecord(USER, {"table": "Grants", "values": {
        "account": "Odd One", "grant_name": "Unclassifiable", "grant_code": "ODD-1",
        "status": "Sent", "entity": "AF India", "currency": "INR"}})
    assert webdb.one("grants", "grant_id", res["id"])["grant_type"] == ""
