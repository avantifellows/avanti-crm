"""A renewal ask is an ordinary ask that weighs more (Akshay, 22 Dec 2026).

"Renewal due" was a grant status for two weeks in Dec 2026. Renewal is a field of its own now
(grant_renewals.py), so the status is retired: its grants moved to In conversation
(webdb._migrate_renewal_due_status), it is gone from the grant_status list, and an open ask that
renews an earlier grant weighs at least grant_funnel.RENEWAL_PROB whatever its stage. Run on a seeded
DB (prod: the Lists admin rows) and an unseeded one (code defaults).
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

    def grant(gid, account, status, fy28, **kw):
        webdb.insert("grants", {"grant_id": gid, "account": account, "grant_name": gid, "entity": "AF India",
                                "status": status, "currency": "INR", "fy28_amount": fy28,
                                "created_by": "t", "created_at": now, **kw})
    grant("G-REN", "Renewing Foundation", "In conversation", "12000000", renews_grant_id="G-OLD")
    grant("G-ASK", "New Funder", "Sent", "1000000")
    grant("G-TALK", "New Funder", "In conversation", "500000")
    yield server
    list_admin._invalidate()


def test_a_renewal_ask_weighs_at_least_70_whatever_its_stage(crm):
    w = lambda st, ren="G-OLD": grant_funnel.ask_weight({"status": st, "renews_grant_id": ren})  # noqa: E731
    assert w("Qualified lead") == w("In conversation") == w("Concept note") == w("Sent") == 0.70
    assert w("Final stages of approval") == 0.80, "never lowered"
    assert w("In conversation", "") == 0.20 and w("Sent", "") == 0.60, "a new ask weighs its stage"
    assert w("Rejected") == 0.0 and w("On hold") == 0.0, "a lost or parked renewal is not a likely one"
    assert w("Signed") == 1.0


def test_next_year_giving_weighs_the_renewal_at_70_everywhere(crm):
    ind = crm.getPipeline(USER, -1)["AF India"]
    assert "Renewal" not in ind and ind["Sent"] == 1000000.0, "In conversation is no proposal"
    assert ind["weighted"] == pytest.approx(12000000 * 0.70 + 1000000 * 0.60 + 500000 * 0.20)
    w = {g["grant_id"]: g["w"] for g in ind["grants"]}
    assert w == pytest.approx({"G-REN": 8400000.0, "G-ASK": 600000.0, "G-TALK": 100000.0})
    # its money is all FY28, so it is not on the current (FY27) view (giving_export.in_view)
    assert "G-REN" not in {g["grant_id"] for g in crm.getPipeline(USER, 0)["AF India"]["grants"]}


def test_the_status_is_gone_from_the_list(crm):
    assert "Renewal due" not in crm.ENUMS["grant_status"] and "Renewal due" not in list_admin.values("grant_status")
    f = crm._funnel()
    assert "renewal due" not in f["pipeline"]
    # an old export that still says it is read as the open ask it was
    assert grant_funnel.bucket("Renewal due") == "pipeline" and crm._grant_phase("renewal due ") == "proposal"
    assert crm._ask_probability("Renewal due") == 0.70


def test_the_grants_at_it_move_to_in_conversation_once(crm):
    import webdb
    now = webdb.now_iso()
    webdb.update_fields("grants", "grant_id", "G-REN", {"status": "Renewal due"})
    if list_admin.values("grant_status"):
        webdb.insert("list_options", {"list_name": "grant_status", "value": "Renewal due", "label": "Renewal due",
                                      "sort_order": 4, "active": "1", "is_system": "", "funnel_bucket": "pipeline",
                                      "probability": 70, "out_label": "", "updated_by": "system", "updated_at": now})
    webdb._migrate_renewal_due_status()
    g = webdb.one("grants", "grant_id", "G-REN")
    assert g["status"] == "In conversation" and g["renews_grant_id"] == "G-OLD" and g["fy28_amount"] == "12000000"
    assert webdb.one("grants", "grant_id", "G-ASK")["status"] == "Sent"
    list_admin.seed(crm.ENUMS)
    assert "Renewal due" not in list_admin.values("grant_status"), "seeding does not bring it back"
    # a later start-up leaves what the team has done since alone
    webdb.update_fields("grants", "grant_id", "G-REN", {"status": "Sent"})
    webdb._migrate_renewal_due_status()
    assert webdb.one("grants", "grant_id", "G-REN")["status"] == "Sent"
    with webdb._conn() as c:
        n = c.execute("SELECT COUNT(*) FROM changelog WHERE row_id='G-REN' AND \"new\" LIKE '%was Renewal due%'").fetchone()[0]
    assert n == 1, "logged once"


def test_daily_brief_counts_sent_and_final_as_pipeline(crm, monkeypatch):
    import priorities
    monkeypatch.setattr(crm, "getPipeline", lambda user, back=0: {
        "AF India": {"Sent": 5, "Final": 11, "Approved": 13, "Signed": 17, "currency": "INR"}})
    t = priorities.pipeline_totals()["AF India"]
    assert t["pipeline"] == 16 and t["committed"] == 30


def test_agreements_and_comms_pipeline_scopes(crm):
    import comms_plan
    import compliance
    withp = {r["grant_id"] for r in compliance.getAgreements(USER, include_pipeline=True)["rows"]}
    assert "G-ASK" in withp and "G-REN" not in withp, "no paperwork before a proposal is out"
    assert "G-REN" not in {r["grant_id"] for r in comms_plan.getCommsGrid(USER)["rows"]}
    assert "G-REN" in {r["grant_id"] for r in comms_plan.getCommsGrid(USER, "pipeline")["rows"]}


def test_client_map_ships_bucket_and_probability(crm):
    m = grant_funnel.client_map()
    assert m["bucket"]["in conversation"] == "cultivation" and m["prob"]["sent"] == 0.60
    assert m["bucket"]["submitted"] == "pipeline" and m["bucket"]["awarded"] == "committed"


def test_admin_added_pipeline_status_lands_in_a_column(crm):
    if not list_admin.values("grant_status"):
        pytest.skip("Lists admin needs a seeded DB")
    list_admin.save_option(USER, "grant_status", "Verbal yes", funnel_bucket="pipeline", probability=75)
    assert grant_funnel.phase_column("Verbal yes") == "Sent"
    assert crm._grant_phase("Verbal yes") == "proposal"


def test_the_grant_page_is_sent_its_renewal_and_what_it_renews(crm):
    import grant_view
    import webdb

    def grant(gid, account, status, fy28, **kw):
        webdb.insert("grants", {"grant_id": gid, "account": account, "grant_name": gid, "entity": "AF India",
                                "status": status, "currency": "INR", "fy28_amount": fy28, "created_by": "t",
                                "created_at": webdb.now_iso(), **kw})
    grant("OLD", "Renewing Foundation", "Signed", "", end_date="2027-03-31")
    grant("NEXT", "Renewing Foundation", "In conversation", "1000", end_date="2028-03-31", renews_grant_id="OLD")
    old, new = grant_view.getGrantPage(USER, "OLD")["renewal"], grant_view.getGrantPage(USER, "NEXT")["renewal"]
    assert old["renews"] is None and new["field"] is None, "an open ask has no Renewal field of its own"
    assert {k: old["field"][k] for k in ("grant_id", "state", "renewal_id", "renewal_name", "renewal_status")} == {
        "grant_id": "OLD", "state": "started", "renewal_id": "NEXT", "renewal_name": "NEXT", "renewal_status": "In conversation"}
    assert new["renews"] == {"grant_id": "OLD", "name": "OLD", "status": "Signed"}
    webdb.update_fields("grants", "grant_id", "NEXT", {"archived": "1"})
    assert grant_view.getGrantPage(USER, "OLD")["renewal"]["field"]["state"] == "not_started"
