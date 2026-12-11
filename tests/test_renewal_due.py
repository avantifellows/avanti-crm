""""Renewal due" — an existing donor whose current grant ends and whose next grant we still need
to initiate (Dec 2026, FY28 planning). High-probability, so it is PIPELINE at 70%, not
cultivation, and it has its own phase column on the Giving page so next year's renewals show.

The status lives in the grant_status list; grant_funnel is the one map every caller reads. These
tests pin that the status counts the same everywhere that used to keep its own hardcoded copy of
"Sent / Final stages": the funnel, _grant_phase, getPipeline (next-year view), the account stage,
the daily brief (priorities), Agreements (compliance) and the comms grid — both on a seeded DB
(prod: the Lists admin rows) and an unseeded one (code defaults).
"""
import pytest

import grant_funnel
import list_admin

USER = "asha@example.org"


@pytest.fixture(params=["seeded", "unseeded"])
def crm(request, tmp_path, monkeypatch):
    import datastore
    import server
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    list_admin._invalidate()
    if request.param == "seeded":
        list_admin.seed(server.ENUMS)
    now = webdb.now_iso()
    for aid, name in (("ACC-REN", "Renewing Foundation"), ("ACC-NEW", "New Funder")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": "Foundation",
                                  "created_by": "t", "created_at": now})
    # FY27 money ended/closing, FY28 renewal logged as Renewal due with an FY28 amount.
    webdb.insert("grants", {"grant_id": "G-REN", "account": "Renewing Foundation",
                            "grant_name": "FY28 renewal",
                            "entity": "AF India", "status": "Renewal due", "currency": "INR",
                            "fy28_amount": "12000000", "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "G-ASK", "account": "New Funder",
                            "grant_name": "FY28 ask", "entity": "AF India", "status": "Sent",
                            "currency": "INR", "fy28_amount": "1000000",
                            "created_by": "t", "created_at": now})
    yield server
    list_admin._invalidate()


def test_list_seed_maps_renewal_due_to_pipeline_at_70(crm):
    if not list_admin.values("grant_status"):
        pytest.skip("unseeded DB has no list rows")
    row = next(r for r in list_admin.admin_view() if r["name"] == "grant_status")
    opt = next(o for o in row["options"] if o["value"] == "Renewal due")
    assert opt["funnel_bucket"] == "pipeline" and opt["probability"] == 70
    order = list_admin.values("grant_status")
    assert order.index("Concept note") < order.index("Renewal due") < order.index("Final stages of approval")


def test_funnel_counts_it_as_pipeline_at_70(crm):
    f = crm._funnel()
    assert "renewal due" in f["pipeline"] and "renewal due" not in f["cultivation"]
    assert crm._ask_probability("Renewal due") == 0.70
    # existing rungs keep their probabilities
    assert crm._ask_probability("Sent") == 0.60
    assert crm._ask_probability("Final stages of approval") == 0.80
    assert grant_funnel.bucket("Renewal due") == "pipeline"


def test_grant_phase_reads_proposal(crm):
    assert crm._grant_phase("Renewal due") == "proposal"
    assert crm._grant_phase("renewal due ") == "proposal"
    assert crm._grant_phase("Sent") == "proposal" and crm._grant_phase("Signed") == "committed"
    assert crm._grant_phase("Concept note") == ""


def test_next_year_giving_has_its_own_renewal_column_weighted_at_70(crm):
    ind = crm.getPipeline(USER, -1)["AF India"]
    assert ind["Renewal"] == 12000000.0
    assert ind["Sent"] == 1000000.0               # not folded into Sent
    assert {g["grant_id"] for g in ind["grants"]} == {"G-REN", "G-ASK"}
    assert ind["weighted"] == pytest.approx(12000000 * 0.70 + 1000000 * 0.60)
    # its money is all FY28, so it is not on the current (FY27) view (giving_export.in_view)
    cur = crm.getPipeline(USER, 0)["AF India"]
    assert "G-REN" not in {g["grant_id"] for g in cur["grants"]} and cur["Renewal"] == 0


def test_account_stage_is_pipeline(crm):
    assert crm._account_stage({"type": "Foundation"}, [{"status": "Renewal due"}],
                              today="2026-12-09") == "Pipeline"
    # outranks a past, ended committed grant (which alone would read Lapsed)
    ended = {"status": "Signed", "end_date": "2026-03-31"}
    assert crm._account_stage({"type": "Foundation"}, [ended], today="2026-12-09") == "Lapsed"
    assert crm._account_stage({"type": "Foundation"}, [ended, {"status": "Renewal due"}],
                              today="2026-12-09") == "Pipeline"


def test_open_asks_float_renewal_due(crm):
    assert grant_funnel.is_open_ask("Renewal due")
    assert not grant_funnel.is_open_ask("Rejected")


def test_daily_brief_counts_it_in_pipeline(crm, monkeypatch):
    import priorities
    monkeypatch.setattr(crm, "getPipeline", lambda user, back=0: {
        "AF India": {"Sent": 5, "Renewal": 7, "Final": 11, "Approved": 13, "Signed": 17,
                     "currency": "INR"}})
    t = priorities.pipeline_totals()["AF India"]
    assert t["pipeline"] == 23 and t["committed"] == 30


def test_daily_brief_surfaces_a_big_renewal_due(crm):
    import priorities
    import webdb
    webdb.update_fields("grants", "grant_id", "G-REN", {"fy27_amount": "20000000"})
    assert any("Renewing Foundation" in (r.get("text") or "") for r in priorities._uncommitted_grants())


def test_agreements_pipeline_view_includes_it(crm):
    import compliance
    plain = {r["grant_id"] for r in compliance.getAgreements(USER)["rows"]}
    withp = {r["grant_id"] for r in compliance.getAgreements(USER, include_pipeline=True)["rows"]}
    assert "G-REN" not in plain and {"G-REN", "G-ASK"} <= withp


def test_comms_grid_pipeline_scope_includes_it(crm):
    import comms_plan
    assert "G-REN" not in {r["grant_id"] for r in comms_plan.getCommsGrid(USER)["rows"]}
    assert "G-REN" in {r["grant_id"] for r in comms_plan.getCommsGrid(USER, "pipeline")["rows"]}


def test_client_map_ships_bucket_and_probability(crm):
    m = grant_funnel.client_map()
    assert m["bucket"]["renewal due"] == "pipeline" and m["prob"]["renewal due"] == 0.70
    assert m["bucket"]["submitted"] == "pipeline" and m["bucket"]["awarded"] == "committed"


def test_admin_added_pipeline_status_lands_in_a_column(crm):
    if not list_admin.values("grant_status"):
        pytest.skip("Lists admin needs a seeded DB")
    list_admin.save_option(USER, "grant_status", "Verbal yes", funnel_bucket="pipeline", probability=75)
    assert grant_funnel.phase_column("Verbal yes") == "Sent"
    assert crm._grant_phase("Verbal yes") == "proposal"
