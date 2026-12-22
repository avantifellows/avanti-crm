"""grant_money.py: the four figures, the interleaved rows, and that every figure that overlaps an
existing number (the Giving sheet, the disbursement schedule, the account's own giving) agrees
with it. Fake data only."""
import grant_disbursements as gd
import grant_money as gm

from tests.conftest import USER  # noqa: E402

TODAY = "2026-12-18"


def _seed(webdb, **amounts):
    now = webdb.now_iso()   # crm_full already holds the Example Foundation account (ACC-EXAMPLE)
    webdb.insert("grants", {"grant_id": "GR-EXF", "grant_code": "EXF-ORG", "account": "Example Foundation",
                            "grant_name": "Example Labs", "status": "Signed",
                            "entity": "AF India", "currency": "INR", "created_by": "t", "created_at": now,
                            **(amounts or {"fy27_amount": "1000000"})})


def _gift(webdb, did, amount, dt, currency="INR", source="", grant="GR-EXF", link=""):
    webdb.insert("donations", {"donation_id": did, "account_id": "ACC-EXAMPLE", "entity": "AF India",
                               "currency": currency, "amount": amount, "date": dt, "platform": "Bank transfer",
                               "tag_type": "Institution", "grant_id": grant, "source": source,
                               "receipt_link": link})


def test_committed_counts_carry_only_before_any_budgeted_year():
    g = {"fy26_amount": "500000", "fy27_amount": "600000", "fy27_carry": "100000"}
    assert gm.committed(g) == 1100000, "FY27's carry is FY26 money: counted once"
    g = {"fy27_carry": "300000", "fy28_amount": "200000"}
    assert gm.committed(g) == 500000, "money committed before the CRM's years has only its carry"
    assert gm.committed({}) == 0


def test_four_figures_and_rows(crm_full):
    import webdb
    _seed(webdb)
    gd.addGrantDisbursement(USER, "GR-EXF", "2026-04-15", "400000", "on signing")
    gd.addGrantDisbursement(USER, "GR-EXF", "2026-10-15", "400000", "after the Q2 report")
    gd.addGrantDisbursement(USER, "GR-EXF", "", "200000", "on the final report")
    _gift(webdb, "DON-EXF-1", 400000, "2026-04-20", link="https://drive.google.com/file/d/" + "a" * 25 + "/view")
    _gift(webdb, "DON-EXF-2", 1000, "2026-11-01", currency="USD")
    v = gm.view("GR-EXF", today=TODAY)
    s = v["summary"]
    assert s["committed"] == 1000000 and s["scheduled"] == 1000000 and s["payouts"] == 3
    assert s["received"] == 400000 + 83000 and s["approx"] is True
    assert s["received_by_currency"] == {"INR": 400000, "USD": 1000}
    assert s["pending"] == 1000000 - 483000
    # Q2 payout is part paid (83,000 of 4,00,000) and past due: the rest is overdue.
    assert s["overdue"] == 400000 - 83000
    assert s["unscheduled"] == 0
    gap = round(s["committed"] - s["scheduled"], 2)
    assert (s["no_payout"], s["over_scheduled"]) == (max(gap, 0), max(-gap, 0))
    kinds = [(r["kind"], r["date"]) for r in v["rows"]]
    assert kinds == [("payout", "2026-04-15"), ("gift", "2026-04-20"), ("payout", "2026-10-15"),
                     ("gift", "2026-11-01"), ("payout", "")], "date order, undated payouts last"
    g1 = next(r for r in v["rows"] if r.get("donation_id") == "DON-EXF-1")
    assert g1["has_receipt"] and not next(r for r in v["rows"] if r.get("donation_id") == "DON-EXF-2")["has_receipt"]


def test_pending_gift_is_on_its_way_not_received(crm_full):
    import webdb
    _seed(webdb)
    _gift(webdb, "DON-EXF-P", 250000, "2026-12-01", source="vo-pending")
    s = gm.summary("GR-EXF", today=TODAY)
    assert s["received"] == 0 and s["on_way"] == 250000 and s["pending"] == 1000000


def test_received_and_scheduled_agree_with_the_schedule(crm_full):
    import webdb
    _seed(webdb)
    gd.addGrantDisbursement(USER, "GR-EXF", "2026-06-01", "500000")
    _gift(webdb, "DON-EXF-1", 500000, "2026-06-03")
    _gift(webdb, "DON-EXF-2", 100, "2026-09-03", currency="GBP")
    s = gm.summary("GR-EXF", today=TODAY)
    sch = gd.schedule("GR-EXF", today=TODAY)
    assert s["received"] == sch["received_linked"]
    assert s["scheduled"] == sch["scheduled_total"]
    assert s["approx"] == sch["approx"]


def test_current_year_matches_the_giving_sheet(crm_full):
    import server
    import webdb
    g = {"entity": "AF India"}
    cy = gm.current_year(g)
    _seed(webdb, **{f"fy{cy}_amount": "700000", f"fy{cy}_carry": "50000", f"fy{cy - 1}_amount": "300000"})
    s = gm.summary("GR-EXF")
    row = {r["grant_id"]: r for r in server.getPipeline(USER, 0)["AF India"]["grants"]}["GR-EXF"]
    assert s["current_year_funds"] == row["amount"] == 750000
    assert s["committed"] == 1000000, "the carry is last year's money, not a second commitment"


def test_linked_gift_moves_from_account_giving_to_the_grant(crm_full):
    """A gift counts once: on the account's own giving until it is linked, then on the grant."""
    import donation_grants
    import giving_history
    import webdb
    _seed(webdb)
    _gift(webdb, "DON-EXF-1", 300000, "2026-07-01", grant="")
    before = giving_history.past_giving(webdb.rows("donations"), {"ACC-EXAMPLE"})["ACC-EXAMPLE"]["AF India"]["total"]
    assert before == 300000 and gm.summary("GR-EXF")["received"] == 0
    donation_grants.setDonationGrant(USER, "DON-EXF-1", "GR-EXF")
    after = giving_history.past_giving(webdb.rows("donations"), {"ACC-EXAMPLE"}).get("ACC-EXAMPLE", {})
    assert not after.get("AF India") and gm.summary("GR-EXF")["received"] == before


def test_rpc_is_read_only(crm_full):
    import webdb
    _seed(webdb)
    n = len(webdb.rows("changelog"))
    out = gm.getGrantMoney(USER, "GR-EXF")
    assert out["summary"]["committed"] == 1000000 and len(webdb.rows("changelog")) == n


def test_unlinked_gifts_lists_what_could_pay_a_committed_grant(crm_full):
    import donation_grants
    import unlinked_gifts
    import webdb
    _seed(webdb, fy27_amount="1000000", start_date="2026-04-01", end_date="2027-03-31")
    _gift(webdb, "DON-IN-TERM", 300000, "2026-07-01", grant="")
    _gift(webdb, "DON-BEFORE", 300000, "2025-07-01", grant="")
    _gift(webdb, "DON-CLEARING", 300000, "2026-08-01", grant="", source="vo-pending")
    _gift(webdb, "DON-LINKED", 300000, "2026-09-01")
    out = unlinked_gifts.listUnlinkedGifts(USER)
    rows = {r["donation_id"]: r for r in out["rows"]}
    # crm_full's DON-1 is AF USA money from the same account, and its AF USA grant has no term.
    assert set(rows) == {"DON-IN-TERM", "DON-1"}, "in term, in the bank, unlinked, same entity"
    assert [g["grant_id"] for g in rows["DON-IN-TERM"]["grants"]] == ["GR-EXF"]
    assert [g["grant_id"] for g in rows["DON-1"]["grants"]] == ["GR-1"]
    assert out["committed_grants"] == 2 and out["with_linked_gift"] == 1
    donation_grants.setDonationGrant(USER, "DON-1", "GR-1")
    after = unlinked_gifts.listUnlinkedGifts(USER)
    assert [r["donation_id"] for r in after["rows"]] == ["DON-IN-TERM"] and after["with_linked_gift"] == 2
