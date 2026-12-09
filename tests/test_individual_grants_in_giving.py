"""Individual donors sign grants too, and Giving has to count them.

`getPipeline` used to add a grant to the Sent/Final/Approved/Signed totals only when the
account type was NOT Individual, on the theory that individuals roll up by gift instead.
Measured against live prod on 15 Sep 2026, that quietly cost the FY27 Committed headline
₹2.37 cr across six grants — Asha Example ₹1 cr, Test Donor ₹80 L, Sam Sample ₹35 L,
Asha Example ₹10 L, Ravi Test ₹8.14 L, Jane Doe ₹4 L — and understated the same
figure in the daily brief (`priorities.pipeline_totals`, which reads these totals).

The reason the guard existed is real, though: an individual with a grant AND a gift must not
be counted twice. So the rule is grant-first per donor — the grant is the commitment, the
gift is payment against it — which is exactly what the institutions rollup already does by
excluding accounts that have a grant.
"""
import pytest

USER = "asha@example.org"
FY27 = "2026-07-01"          # inside AF India FY27 (Apr 2026 – Mar 2027)


@pytest.fixture()
def giving(tmp_path, monkeypatch):
    import datastore
    import server
    import webdb

    db = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", db)
    monkeypatch.setattr(webdb, "DB_PATH", db, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    for aid, name, typ in (("ACC-IND", "Asha Example", "Individual"),
                           ("ACC-ORG", "Acme Corp", "Corporate")):
        webdb.insert("accounts", {"account_id": aid, "account_name": name, "type": typ,
                                  "created_by": "t", "created_at": webdb.now_iso()})
    return server, webdb


def _grant(webdb, gid, code, account, amount, status="Approved"):
    webdb.insert("grants", {"grant_id": gid, "grant_code": code, "account": account,
                            "grant_name": code, "status": status, "entity": "AF India",
                            "currency": "INR", "fy27_amount": str(amount),
                            "grant_flexibility": "Flexible",      # keeps the budget gate quiet
                            "created_by": "t", "created_at": webdb.now_iso()})


def test_a_grant_on_an_individual_account_counts_in_the_committed_total(giving):
    server, webdb = giving
    _grant(webdb, "GR-i", "EXF-COE", "Asha Example", 10000000)
    _grant(webdb, "GR-o", "ACM-ORG", "Acme Corp", 50000000)
    ent = server.getPipeline(USER, 0)["AF India"]
    assert ent["Approved"] == 60000000, "the individual's ₹1 cr belongs in the headline"


def test_an_open_ask_on_an_individual_is_weighted_like_any_other(giving):
    server, webdb = giving
    _grant(webdb, "GR-i", "DMO-ORG", "Asha Example", 400000, status="Sent")
    ent = server.getPipeline(USER, 0)["AF India"]
    assert ent["Sent"] == 400000
    assert ent["weighted"] > 0, "an individual's open ask carries stage probability too"


def test_the_grant_rides_on_the_individuals_card_not_the_grants_table(giving):
    """The grants table is by donor type and stays institutional; the money still has to be
    reachable, so it comes down on the individual's own rollup row."""
    server, webdb = giving
    _grant(webdb, "GR-i", "EXF-COE", "Asha Example", 10000000)
    ent = server.getPipeline(USER, 0)["AF India"]
    ind = {i["account_id"]: i for i in ent["individuals"]}
    assert "ACC-IND" in ind, "an individual with a grant and no gift still needs a row"
    assert ind["ACC-IND"]["grant_cur"] == 10000000
    assert ind["ACC-IND"]["grant_open"] == 0


def test_a_gift_against_the_grant_is_not_a_second_commitment(giving):
    """Grant-first per donor. The gift still shows as a gift (cur_fy) — it just doesn't add
    to the commitment, which is what the old Individual guard was really protecting."""
    server, webdb = giving
    _grant(webdb, "GR-i", "EXF-COE", "Asha Example", 10000000)
    webdb.insert("donations", {"donation_id": "DON-1", "account_id": "ACC-IND",
                               "entity": "AF India", "amount": "10000000", "date": FY27,
                               "currency": "INR"})
    ent = server.getPipeline(USER, 0)["AF India"]
    ind = {i["account_id"]: i for i in ent["individuals"]}["ACC-IND"]
    assert ind["grant_cur"] == 10000000 and ind["cur_fy"] == 10000000, \
        "both are reported; the SPA takes the grant and ignores the gift for this donor"
    assert ent["Approved"] == 10000000, "counted once, in the phase total"


def test_an_individual_with_no_grant_is_untouched(giving):
    server, webdb = giving
    webdb.insert("donations", {"donation_id": "DON-1", "account_id": "ACC-IND",
                               "entity": "AF India", "amount": "250000", "date": FY27,
                               "currency": "INR"})
    ent = server.getPipeline(USER, 0)["AF India"]
    ind = {i["account_id"]: i for i in ent["individuals"]}["ACC-IND"]
    assert ind["grant_cur"] == 0 and ind["cur_fy"] == 250000
    assert ent["Approved"] == 0


# ── An ask that has been met leaves Pipeline (the AF USA ops lead, 12 Nov 2026) ─────────────────────────────
# Omar Example showed in AF USA Committed AND Pipeline: a hand-made $10k ask dated 18 Dec
# 2026 was met by her $10k gift on 23 Oct. The nightly recompute rolls an AUTO ask a year forward
# after a gift, but never touches a manual one, and `ask_due` read only the date — so the met ask
# stayed due, and even "Mark given" could not take her off Pipeline.

def _ask(webdb, status="open", date="2027-01-15"):
    webdb.insert("target_gifts", {"target_id": "ACC-IND:AF India", "account_id": "ACC-IND",
                                  "entity": "AF India", "amount": "250000", "currency": "INR",
                                  "expected_date": date, "status": status, "manual": "1"})


def _ind(server):
    return {i["account_id"]: i for i in server.getPipeline(USER, 0)["AF India"]["individuals"]}["ACC-IND"]


def test_a_due_ask_with_no_gift_this_year_is_in_pipeline(giving):
    server, webdb = giving
    _ask(webdb)
    assert _ind(server)["ask_due"] is True


def test_a_gift_this_year_takes_the_donor_off_pipeline(giving):
    server, webdb = giving
    _ask(webdb)
    webdb.insert("donations", {"donation_id": "DON-1", "account_id": "ACC-IND",
                               "entity": "AF India", "amount": "250000", "date": FY27,
                               "currency": "INR"})
    ind = _ind(server)
    assert ind["cur_fy"] == 250000, "still Committed"
    assert ind["ask_due"] is False, "a donor who already gave this year is not also a renewal due"


@pytest.mark.parametrize("status", ["given", "skipped"])
def test_an_ask_marked_given_or_skipped_is_not_due(giving, status):
    server, webdb = giving
    _ask(webdb, status=status)
    # last year's gift gives the donor a row; with no gift at all a closed ask has none to show
    webdb.insert("donations", {"donation_id": "DON-0", "account_id": "ACC-IND",
                               "entity": "AF India", "amount": "250000", "date": "2025-06-01",
                               "currency": "INR"})
    ind = _ind(server)
    assert ind["cur_fy"] == 0 and ind["ask_due"] is False
