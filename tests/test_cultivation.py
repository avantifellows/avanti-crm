"""The Giving sheet's account history (giving_history.py), the Cultivation account fields
(cultivation.py) and renewals (grant_renewals.py)."""
import datetime as dt

import pytest

import apierrors
import cultivation
import giving_history
import grant_renewals

from tests.conftest import USER  # noqa: E402

TODAY = dt.date.today()


def _d(days):
    return (TODAY + dt.timedelta(days=days)).isoformat()


def _seed(webdb):
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation",
                              "priority": "H", "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-ACME", "account": "Acme Trust", "grant_name": "Science labs",
                            "status": "In conversation", "entity": "AF India", "currency": "INR",
                            "fy28_amount": "700", "created_by": "t", "created_at": "2026-01-10T00:00:00"})
    # an earlier grant, ended: it belongs in the account's history
    webdb.insert("grants", {"grant_id": "GR-OLD", "account": "Acme Trust", "grant_name": "Science labs",
                            "grant_code": "EXF-OLD", "status": "Grant Complete / Ended", "entity": "AF India",
                            "currency": "INR", "start_date": "2024-04-01", "end_date": "2025-03-31",
                            "fy25_amount": "300", "fy26_carry": "20", "created_by": "t", "created_at": now})
    webdb.insert("contacts", {"contact_id": "C-ASHA", "account": "Acme Trust", "full_name": "Asha Example",
                              "created_by": "t", "created_at": now})
    webdb.insert("account_people", {"account_id": "ACC-ACME", "contact_id": "C-ASHA", "role": "decision_maker",
                                    "note": "", "updated_by": "t", "updated_at": now})
    for tid, dl, st in (("T-1", "2027-01-05", "Open"), ("T-2", "", "Open"),   # undated sorts last
                        ("T-3", "2026-11-01", "Done")):                        # closed: ignored
        webdb.insert("tasks", {"task_id": tid, "title": "Step " + tid, "account": "Acme Trust", "grant": "",
                               "assignee": "PC", "deadline": dl, "status": st, "created_by": "t", "created_at": now})
    webdb.insert("grant_meetings", {"meeting_id": "M-1", "grant_id": "GR-ACME", "account_id": "ACC-ACME",
                                    "status": "held", "held_on": "2026-11-20", "created_by": "t", "created_at": now})
    webdb.insert("grant_meetings", {"meeting_id": "M-2", "grant_id": "GR-ACME", "account_id": "ACC-ACME",
                                    "status": "scheduled", "scheduled_on": "2026-12-30", "created_by": "t",
                                    "created_at": now})
    webdb.log_change("grants", "GR-ACME", "edit", USER,
                     [{"field": "status", "old": "Qualified lead", "new": "In conversation"}])


def test_history_lists_every_grant_with_its_money_by_year(crm_full):
    import webdb
    _seed(webdb)
    x = giving_history.getGivingHistory(USER, ["ACC-ACME"])
    a = x["accounts"]["ACC-ACME"]
    by = {g["grant_id"]: g for g in a["grants"]}
    assert set(by) == {"GR-ACME", "GR-OLD"}, "old and ended grants are part of the history"
    assert by["GR-OLD"]["fy"] == {"25": 300.0, "26": 20.0}, "budget plus carry forward, per year"
    assert by["GR-ACME"]["fy"] == {"28": 700.0}
    assert a["next_step"] == {"task_id": "T-1", "title": "Step T-1", "deadline": "2027-01-05", "assignee": "PC"}
    # a held meeting counts as hearing from them; a scheduled one does not
    assert a["last_heard"] == "2026-11-20" and a["last_heard_from"] == "meeting"
    assert a["decision_maker"] == "Asha Example" and a["decision_maker_role"] == "Decision maker"
    assert a["priority"] == "H"
    g = x["grants"]["GR-ACME"]
    assert g["stage_since"] == webdb.now_iso()[:10] and g["in_stage_days"] == 0
    assert "GR-OLD" not in x["grants"], "days in stage are for open asks only"


def test_stage_since_falls_back_to_the_creation_date(crm_full):
    import webdb
    _seed(webdb)
    with webdb._conn() as c:
        c.execute("DELETE FROM changelog WHERE table_name='grants' AND row_id='GR-ACME'")
    webdb.rows_cache_clear()
    assert giving_history.getGivingHistory(USER, ["ACC-ACME"])["grants"]["GR-ACME"]["stage_since"] == "2026-01-10"


def test_giving_till_date_counts_only_real_gifts_in_the_entity_currency(crm_full):
    rows = [{"account_id": "ACC-1", "entity": "AF India", "amount": "1000", "currency": "INR", "date": "2025-05-01"},
            {"account_id": "ACC-1", "entity": "AF India", "amount": "10", "currency": "USD", "date": "2026-02-01"},
            {"account_id": "ACC-1", "entity": "AF USA", "amount": "50", "currency": "USD", "date": "2026-03-01"},
            {"account_id": "ACC-2", "entity": "AF India", "amount": "5", "currency": "INR", "date": "2026-03-01"}]
    g = giving_history.past_giving(rows, {"ACC-1"})
    assert g["ACC-1"]["AF India"]["total"] == 1830.0 and g["ACC-1"]["AF India"]["fx"] == "USD"
    assert g["ACC-1"]["AF India"]["first"] == "2025-05-01" and g["ACC-1"]["AF India"]["n"] == 2
    assert g["ACC-1"]["AF USA"] == {"total": 50.0, "currency": "USD", "fx": "", "n": 1,
                                    "first": "2026-03-01", "last": "2026-03-01", "by_fy": {"26": 50.0}}
    # by year, each entity its own way: India Apr–Mar (May 2025 → FY26, Feb 2026 → FY26), USA calendar
    assert g["ACC-1"]["AF India"]["by_fy"] == {"26": 1830.0}
    assert "ACC-2" not in g


def test_set_account_fields_validates_and_logs(crm_full):
    import webdb
    _seed(webdb)
    cultivation.setAccountCultivation(USER, "ACC-ACME", "priority_reason", "Warm intro")
    cultivation.setAccountCultivation(USER, "ACC-ACME", "introduced_by", "Ravi Test (board)")
    cultivation.setAccountCultivation(USER, "ACC-ACME", "funder_interests", "STEM, girls")
    a = webdb.one("accounts", "account_id", "ACC-ACME")
    assert (a["priority_reason"], a["introduced_by"], a["funder_interests"]) == \
        ("Warm intro", "Ravi Test (board)", "STEM, girls")
    assert a["account_name"] == "Acme Trust" and a["priority"] == "H"   # targeted, nothing else blanked
    x = giving_history.getGivingHistory(USER, ["ACC-ACME"])["accounts"]["ACC-ACME"]
    assert x["priority_reason"] == "Warm intro" and x["funder_interests"] == "STEM, girls"
    with pytest.raises(ValueError):
        cultivation.setAccountCultivation(USER, "ACC-ACME", "priority_reason", "Because")
    with pytest.raises(ValueError):
        cultivation.setAccountCultivation(USER, "ACC-ACME", "priority", "H")   # not this RPC's field
    with webdb._conn() as c:
        n = c.execute("SELECT COUNT(*) FROM changelog WHERE table_name='accounts' AND row_id='ACC-ACME' "
                      "AND field IN ('priority_reason','introduced_by','funder_interests')").fetchone()[0]
    assert n == 3


# ── Renewals ──
def _signed(webdb, gid="GR-SIG", end=None, **kw):
    end = end or _d(60)
    row = {"grant_id": gid, "account": "Acme Trust", "grant_name": "Science labs",
           "grant_code": "EXF-" + gid[-3:], "status": "Signed", "entity": "AF India",
           "currency": "INR", "grant_type": "CSR", "fc_nfc": "FC", "cost_centre": "Centre A",
           "start_date": "2026-04-01", "end_date": end,
           f"fy{grant_renewals.year_of(dt.date.fromisoformat(end), 'AF India')}_amount": "900",
           "created_by": "t", "created_at": webdb.now_iso()}
    row.update(kw)
    webdb.insert("grants", row)


def test_year_of_follows_each_entity_book():
    assert grant_renewals.year_of(dt.date(2027, 3, 31), "AF India") == 27
    assert grant_renewals.year_of(dt.date(2027, 4, 1), "AF India") == 28
    assert grant_renewals.year_of(dt.date(2027, 4, 1), "AF USA") == 27


def test_an_ending_committed_grant_needs_a_renewal_until_one_is_linked(crm_full):
    import webdb
    _seed(webdb)
    _signed(webdb)
    _signed(webdb, "GR-FAR", end=_d(400))                      # ends next year: not yet
    gs = webdb.rows("grants")
    renewed = grant_renewals.renewed_ids(gs)
    need = {g["grant_id"] for g in gs if grant_renewals.needs_renewal(g, renewed)}
    assert need == {"GR-SIG"}, "only committed grants ending within the window"
    grant_renewals.setRenews(USER, "GR-ACME", "GR-SIG")
    gs = webdb.rows("grants")
    assert not [g for g in gs if grant_renewals.needs_renewal(g, grant_renewals.renewed_ids(gs))]


def test_not_renewing_clears_the_flag_and_can_be_undone(crm_full):
    import webdb
    _seed(webdb)
    _signed(webdb)
    grant_renewals.setNoRenewal(USER, "GR-SIG", True)
    assert webdb.one("grants", "grant_id", "GR-SIG")["no_renewal"] == "1"
    gs = webdb.rows("grants")
    assert not [g for g in gs if grant_renewals.needs_renewal(g, grant_renewals.renewed_ids(gs))]
    grant_renewals.setNoRenewal(USER, "GR-SIG", False)
    assert webdb.one("grants", "grant_id", "GR-SIG")["no_renewal"] == ""


def test_the_renewal_field_is_one_write_that_never_contradicts_itself(crm_full):
    """setRenewalStatus: Renewal required, Renewal grant created (made or linked), No renewal needed. The grant's status never moves."""
    import webdb
    _seed(webdb)
    _signed(webdb, end="2027-03-31")
    one = lambda gid: webdb.one("grants", "grant_id", gid)  # noqa: E731
    put = lambda *a: grant_renewals.setRenewalStatus(USER, "GR-SIG", *a)  # noqa: E731
    assert put("not_needed")["state"] == "not_renewing" and one("GR-SIG")["no_renewal"] == "1"
    r = put("created", "GR-ACME")
    assert (r["state"], r["renewal_id"], r["renewal_name"]) == ("started", "GR-ACME", "Science labs")
    assert one("GR-ACME")["renews_grant_id"] == "GR-SIG" and one("GR-SIG")["no_renewal"] == "", "the old mark is cleared"
    with pytest.raises(apierrors.UserError, match="already linked"):
        put("not_needed")
    assert put("required")["state"] == "not_started" and one("GR-ACME")["renews_grant_id"] == ""
    made = put("created")                                    # no grant named: create it
    assert made["renewal_id"] not in ("", "GR-ACME") and one(made["renewal_id"])["renews_grant_id"] == "GR-SIG"
    assert put("created")["renewal_id"] == made["renewal_id"], "asking twice does not create a second"
    put("created", "GR-ACME")
    assert one(made["renewal_id"])["renews_grant_id"] == "", "one renewal per grant: the chosen one"
    assert one("GR-SIG")["status"] == "Signed"
    for bad in (("maybe",), ("created", "GR-SIG")):
        with pytest.raises(ValueError):
            put(*bad)
    with pytest.raises(ValueError):
        grant_renewals.setRenewalStatus(USER, "GR-ACME", "not_needed")      # an ask, not a grant we won
    with pytest.raises(PermissionError):
        grant_renewals.setRenewalStatus("viewer@example.org", "GR-SIG", "required")


def test_set_renews_refuses_another_account_itself_and_a_loop(crm_full):
    import webdb
    _seed(webdb)
    _signed(webdb)
    webdb.insert("accounts", {"account_id": "ACC-SAMPLE", "account_name": "Sample Corp", "created_by": "t",
                              "created_at": webdb.now_iso()})
    webdb.insert("grants", {"grant_id": "GR-OTHER", "account": "Sample Corp", "grant_name": "x", "status": "Signed",
                            "entity": "AF India", "currency": "INR", "created_by": "t", "created_at": webdb.now_iso()})
    with pytest.raises(ValueError):
        grant_renewals.setRenews(USER, "GR-ACME", "GR-OTHER")
    with pytest.raises(ValueError):
        grant_renewals.setRenews(USER, "GR-ACME", "GR-ACME")
    grant_renewals.setRenews(USER, "GR-ACME", "GR-SIG")
    with pytest.raises(ValueError):
        grant_renewals.setRenews(USER, "GR-SIG", "GR-ACME")
    grant_renewals.setRenews(USER, "GR-ACME", "")
    assert webdb.one("grants", "grant_id", "GR-ACME")["renews_grant_id"] == ""


def test_start_renewal_creates_next_years_ask_already_linked(crm_full):
    import webdb
    _seed(webdb)
    _signed(webdb, end="2027-03-31")
    r = grant_renewals.startRenewal(USER, "GR-SIG")
    n = webdb.one("grants", "grant_id", r["id"])
    assert n["renews_grant_id"] == "GR-SIG" and n["status"] == "Renewal due"
    assert (n["start_date"], n["end_date"]) == ("2027-04-01", "2028-03-31")
    assert float(n["fy28_amount"]) == 900 and not n.get("fy27_amount")
    assert (n["account"], n["grant_type"], n["fc_nfc"], n["cost_centre"]) == ("Acme Trust", "CSR", "FC", "Centre A")
    assert n["grant_code"] and n["grant_code"] != "EXF-SIG"
    with pytest.raises(ValueError):
        grant_renewals.startRenewal(USER, "GR-SIG")                     # one renewal per grant


def test_suggested_links_rank_the_same_project_first_and_write_nothing(crm_full):
    import webdb
    _seed(webdb)
    _signed(webdb, "GR-A01", end="2027-03-31", grant_name="North Coaching", cost_centre="Hill Campus")
    _signed(webdb, "GR-B01", end="2027-03-31", grant_name="Girls Scholarship", cost_centre="")
    webdb.insert("grants", {"grant_id": "GR-REN", "account": "Acme Trust", "grant_name": "Scholarships",
                            "status": "Renewal due", "entity": "AF India", "currency": "INR",
                            "created_by": "t", "created_at": webdb.now_iso()})
    before = webdb.one("grants", "grant_id", "GR-REN")
    out = {r["grant_id"]: r for r in grant_renewals.suggestRenewalLinks(USER)["renewals"]}
    assert out["GR-REN"]["best"]["grant_id"] == "GR-B01", "a spelling slip still matches"
    assert webdb.one("grants", "grant_id", "GR-REN") == before


def test_compliance_flags_a_renewal_not_started(crm_full):
    import compliance
    import webdb
    _seed(webdb)
    _signed(webdb)
    g = webdb.one("grants", "grant_id", "GR-SIG")
    assert "Renewal not started" in [f["label"] for f in compliance.flags(g, {}, compliance.health_context())]
    grant_renewals.setNoRenewal(USER, "GR-SIG", True)
    g = webdb.one("grants", "grant_id", "GR-SIG")
    assert "Renewal not started" not in [f["label"] for f in compliance.flags(g, {}, compliance.health_context())]


def test_an_ended_grant_can_be_renewed_starting_next_year(crm_full):
    """A funder whose grant already ended is the renewal most worth chasing (Dec 2026)."""
    import webdb
    _seed(webdb)
    _signed(webdb, "GR-END", end=_d(-200), status="Grant Complete / Ended")
    r = grant_renewals.startRenewal(USER, "GR-END")
    n = webdb.one("grants", "grant_id", r["id"])
    start = dt.date.fromisoformat(n["start_date"])
    assert start > TODAY and (start.month, start.day) == (4, 1), "the next India year not yet begun"
    yy = grant_renewals.year_of(start, "AF India")
    assert float(n[f"fy{yy}_amount"]) == 900 and n["renews_grant_id"] == "GR-END"


def test_only_a_grant_we_won_can_be_renewed(crm_full):
    import webdb
    _seed(webdb)
    with pytest.raises(ValueError):
        grant_renewals.startRenewal(USER, "GR-ACME")       # an open ask, not a grant


def test_decision_maker_moves_to_one_contact_and_can_be_cleared(crm_full):
    import webdb
    _seed(webdb)
    webdb.insert("contacts", {"contact_id": "C-RAVI", "account": "Acme Trust, Sample Corp", "full_name": "Ravi Test",
                              "job_title": "CSR head", "created_by": "t", "created_at": webdb.now_iso()})
    pick = cultivation.getAccountContactsBrief(USER, "ACC-ACME")
    assert [c["contact_id"] for c in pick["contacts"]] == ["C-ASHA", "C-RAVI"], "contacts on the account, by name"
    assert pick["decision_makers"] == ["C-ASHA"]
    cultivation.setDecisionMaker(USER, "ACC-ACME", "C-RAVI")
    assert cultivation.getAccountContactsBrief(USER, "ACC-ACME")["decision_makers"] == ["C-RAVI"], "the tag moves"
    x = giving_history.getGivingHistory(USER, ["ACC-ACME"])["accounts"]["ACC-ACME"]
    assert (x["decision_maker"], x["decision_maker_id"]) == ("Ravi Test", "C-RAVI")
    assert x["next_step"]["task_id"] == "T-1" and x["account_name"] == "Acme Trust"
    cultivation.setDecisionMaker(USER, "ACC-ACME", "")
    assert cultivation.getAccountContactsBrief(USER, "ACC-ACME")["decision_makers"] == []
    with pytest.raises(ValueError):
        cultivation.setDecisionMaker(USER, "ACC-ACME", "C-NOBODY")


def test_history_carries_the_accounts_board_poc(crm_full):
    """The Chases sheet's Board POC column reads the account's board_poc from the history."""
    import webdb
    _seed(webdb)
    with webdb._conn() as c:
        c.execute("UPDATE accounts SET board_poc='Sample Trustee' WHERE account_id='ACC-ACME'")
    assert giving_history.getGivingHistory(USER, ["ACC-ACME"])["accounts"]["ACC-ACME"]["board_poc"] == "Sample Trustee"
