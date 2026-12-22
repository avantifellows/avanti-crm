"""giving_stages: the Renewals and Lapsed rows of the Giving page, each grant's weighted ask, and
a gift-only donor's giving by year. Fake data only."""
import datetime as dt

import pytest

import account_gifts
import giving_stages
import grant_renewals

TODAY = dt.date(2026, 12, 21)          # FY27 for AF India (Apr 2026 to Mar 2027)


def _g(gid, acct, status, end, **kw):
    g = {"grant_id": gid, "account": acct, "account_id": "ACC-" + acct.upper(), "grant_name": acct + " labs",
         "status": status, "entity": "AF India", "end_date": end, "archived": ""}
    g.update(kw)
    return g


ACCTS = [{"account_id": "ACC-" + n.upper(), "account_name": n, "type": "Foundation", "fr_poc": "TM-1"}
         for n in ("Acme", "Beta", "Gamma", "Lima", "Mira", "Oldco")]


def _run(grants, rows=None, back=0):
    out = {"AF India": {"currency": "INR", "grants": rows or [], "individuals": [], "institutions": []}}
    giving_stages.grant_stages(out, grants, ACCTS, back, today=TODAY)
    return out["AF India"]


def test_renewals_hold_the_won_grants_ending_this_year_until_the_renewal_is_settled():
    grants = [_g("A1", "Acme", "Signed", "2027-03-31", fy27_amount="100"),
              _g("B1", "Beta", "Approved", "2027-03-31", fy27_amount="200"),
              _g("B2", "Beta", "In conversation", "2028-03-31", fy28_amount="250", renews_grant_id="B1"),
              _g("G1", "Gamma", "Signed", "2027-03-31", no_renewal="1"),
              _g("A2", "Acme", "Signed", "2028-03-31")]                 # ends next year: not yet
    E = _run(grants)
    by = {r["grant_id"]: r for r in E["renewals"]}
    assert set(by) == {"A1", "B1"}, "a started renewal (B1) stays; no renewal needed (G1) does not"
    b = by["B1"]
    assert (b["state"], b["renewal_id"], b["renewal_status"]) == ("started", "B2", "In conversation")
    assert b["status"] == "Approved" and by["A1"]["renewal_id"] == ""
    assert by["A1"]["state"] == "not_started" and by["A1"]["soon"] and by["A1"]["days_left"] == 100
    assert by["A1"]["yr"] == [0.0, 100.0, 0.0] and by["A1"]["account_id"] == "ACC-ACME"
    assert by["A1"]["status"] == "Signed", "its own status, not its renewal's"


@pytest.mark.parametrize("status,there", [
    ("Qualified lead", True), ("Sent", True), ("Final stages of approval", True), ("Rejected", True),
    ("Approved", False), ("Signed", False), ("Grant Complete / Ended", False)])
def test_a_started_renewal_stays_until_the_renewal_grant_is_won(status, there):
    """Akshay, 22 Dec 2026: "once they entered the renewal process they are no longer visible"."""
    grants = [_g("B1", "Beta", "Approved", "2027-03-31"), _g("B2", "Beta", status, "2028-03-31", renews_grant_id="B1")]
    assert ([r["grant_id"] for r in _run(grants)["renewals"]] == ["B1"]) is there


def test_a_renewal_started_early_is_listed_before_the_180_days():
    far = _g("B1", "Beta", "Approved", "2028-03-31")
    assert _run([far], back=-1)["renewals"] == [], "not due yet, nothing started"
    started = _run([far, _g("B2", "Beta", "In conversation", "2029-03-31", renews_grant_id="B1")], back=-1)
    assert [r["grant_id"] for r in started["renewals"]] == ["B1"]


def test_lapsed_is_a_won_grant_that_ended_in_the_last_three_years_with_nothing_live():
    grants = [_g("L1", "Lima", "Grant Complete / Ended", "2026-03-31", fy26_amount="80"),
              _g("M1", "Mira", "Grant Complete / Ended", "2025-03-31"),
              _g("M2", "Mira", "Signed", "2027-03-31", fy27_amount="90"),     # Mira gives again
              _g("O1", "Oldco", "Grant Complete / Ended", "2022-03-31"),     # too long ago
              _g("G1", "Gamma", "Signed", "2026-03-31", no_renewal="1"),     # marked: still lapsed
              _g("A1", "Acme", "Signed", "2026-03-31"),
              _g("A2", "Acme", "Sent", "", renews_grant_id="")]             # Acme has a live ask
    E = _run(grants, rows=[{"account_id": "ACC-MIRA", "status": "Signed"}])
    by = {r["grant_id"]: r for r in E["lapsed"]}
    assert set(by) == {"L1", "G1"}
    assert by["L1"]["state"] == "not_started" and by["L1"]["last_amount"] == 80.0
    assert by["G1"]["state"] == "not_renewing"


def test_a_donor_now_giving_through_the_other_entity_has_not_lapsed():
    grants = [_g("L1", "Lima", "Grant Complete / Ended", "2025-03-31"),
              _g("L2", "Lima", "Signed", "2027-10-31", entity="AF USA", fy26_amount="50")]
    out = {"AF India": {"currency": "INR", "grants": [], "individuals": [], "institutions": []},
           "AF USA": {"currency": "USD", "grants": [{"account_id": "ACC-LIMA", "status": "Signed"}],
                      "individuals": [], "institutions": []}}
    giving_stages.grant_stages(out, grants, ACCTS, 0, today=TODAY)
    assert out["AF India"]["lapsed"] == []


def test_an_ask_is_weighted_by_its_stage_and_nothing_won_or_ended_is():
    rows = [{"status": "Sent", "budgeted": 100}, {"status": "Signed", "budgeted": 100},
            {"status": "Grant Complete / Ended", "budgeted": 100}, {"status": "In conversation", "budgeted": 100}]
    E = _run([], rows=rows)
    assert [r["w"] for r in E["grants"]] == [60.0, 0.0, 0.0, 20.0]
    assert [r["w"] for r in _run([], rows=[dict(r) for r in rows], back=1)["grants"]] == [0.0] * 4, \
        "a past year has no live pipeline"


def test_a_gift_only_donor_carries_giving_by_year_and_the_not_renewing_mark():
    out = {"AF India": {"currency": "INR", "grants": [],
                        "individuals": [{"account_id": "ACC-P"}], "institutions": [{"account_id": "ACC-F"}]}}
    accts = [{"account_id": "ACC-P", "type": "Individual", "no_renewal": "1"}, {"account_id": "ACC-F", "type": "Foundation"}]
    dons = [{"account_id": "ACC-P", "entity": "AF India", "date": "2026-03-31", "amount": "10", "currency": "INR"},
            {"account_id": "ACC-P", "entity": "AF India", "date": "2026-04-01", "amount": "5", "currency": "INR"},
            {"account_id": "ACC-F", "entity": "AF India", "date": "2024-06-01", "amount": "7", "currency": "INR"}]
    giving_stages.people_years(out, dons, accts)
    p, f = out["AF India"]["individuals"][0], out["AF India"]["institutions"][0]
    assert p["by_year"] == {"26": 10.0, "27": 5.0} and p["no_renewal"] == "1"
    assert f["by_year"] == {"25": 7.0} and f["no_renewal"] == "" and f["elsewhere"] == ""


def test_a_donor_giving_the_other_entity_is_marked_elsewhere():
    out = {"AF India": {"currency": "INR", "grants": [], "individuals": [{"account_id": "ACC-P"}], "institutions": []},
           "AF USA": {"currency": "USD", "grants": [], "individuals": [{"account_id": "ACC-P"}], "institutions": []}}
    dons = [{"account_id": "ACC-P", "entity": "AF India", "date": "2024-06-01", "amount": "9", "currency": "INR"},
            {"account_id": "ACC-P", "entity": "AF USA", "date": "2026-02-01", "amount": "3", "currency": "USD"}]
    giving_stages.people_years(out, dons, [{"account_id": "ACC-P", "type": "Individual"}])
    assert out["AF India"]["individuals"][0]["elsewhere"] == "1", "gave to AF USA more recently"
    assert out["AF USA"]["individuals"][0]["elsewhere"] == ""


def test_not_renewing_on_a_donor_is_an_editors_logged_change(crm_full):
    import webdb
    from tests.conftest import USER
    aid = webdb.rows("accounts")[0]["account_id"]
    assert giving_stages.setDonorNoRenewal(USER, aid, True) == {"ok": True, "no_renewal": "1"}
    assert webdb.one("accounts", "account_id", aid)["no_renewal"] == "1"
    giving_stages.setDonorNoRenewal(USER, aid, False)
    assert webdb.one("accounts", "account_id", aid)["no_renewal"] == ""
    with webdb._conn() as c:
        n = c.execute("SELECT COUNT(*) FROM changelog WHERE table_name='accounts' AND row_id=? AND field='no_renewal'",
                      (aid,)).fetchone()[0]
    assert n == 2


def test_each_grant_row_carries_what_came_in_on_it_by_year():
    out = {"AF India": {"currency": "INR", "grants": [{"grant_id": "G1"}, {"grant_id": "G2"}]}}
    d = lambda **k: dict({"account_id": "ACC-ACME", "entity": "AF India", "currency": "INR"}, **k)  # noqa: E731
    dons = [d(grant_id="G1", date="2026-05-01", amount="60"), d(grant_id="G1", date="2027-02-01", amount="40"),
            d(grant_id="G1", date="2026-01-10", amount="25"),
            d(grant_id="G1", date="2026-06-01", amount="999", source=account_gifts.PENDING_SOURCES[0] + "x"),
            d(grant_id="", date="2026-06-01", amount="7")]
    giving_stages.received_by_grant(out, dons)
    g1, g2 = out["AF India"]["grants"]
    assert g1["rcv"] == {"27": 100.0, "26": 25.0}, "by the year of the gift; a gift still clearing is not received"
    assert g2["rcv"] == {}, "no gift linked: nothing, not 0"


def test_the_af_usa_mirror_stays_out_of_renewals_and_lapsed():
    """Akshay, 21 Dec 2026: AF India's grants on the AF USA account mirror US-raised money, whose
    donors renew on the AF USA view, so counting them on Renewals doubled the figure."""
    accts = ACCTS + [{"account_id": grant_renewals.MIRROR_ACCOUNT, "account_name": "AF USA", "type": "Platform"}]
    mirror = dict(_g("U1", "AF USA", "Approved", "2027-03-31", fy27_amount="70"), account_id=grant_renewals.MIRROR_ACCOUNT)
    ended = dict(_g("U0", "AF USA", "Grant Complete / Ended", "2026-03-31"), account_id=grant_renewals.MIRROR_ACCOUNT)
    ask = dict(_g("U2", "AF USA", "In conversation", "2028-03-31", renews_grant_id="U1"), account_id=grant_renewals.MIRROR_ACCOUNT)
    real = _g("A1", "Acme", "Signed", "2027-03-31")
    out = {"AF India": {"currency": "INR", "grants": [dict(ask), dict(real)], "individuals": [], "institutions": []}}
    giving_stages.grant_stages(out, [mirror, ended, ask, real], accts, 0, today=TODAY)
    E = out["AF India"]
    assert [r["grant_id"] for r in E["renewals"]] == ["A1"]
    assert not E["lapsed"]
    assert {r["grant_id"]: r.get("mirror", "") for r in E["grants"]} == {"U2": "1", "A1": ""}, \
        "the browser keeps the mirror's renewal ask off Renewals"


def test_a_persons_ended_grant_is_not_waiting_for_a_renewal_once_they_gave_again():
    accts = [{"account_id": "ACC-P", "account_name": "Asha Example", "type": "Individual"},
             {"account_id": "ACC-F", "account_name": "Acme", "type": "Foundation"}]
    ended = [_g("P1", "P", "Grant Complete / Ended", "2026-06-30"), _g("P0", "P", "Grant Complete / Ended", "2025-06-30"),
             _g("F1", "F", "Grant Complete / Ended", "2026-06-30")]

    def run(*dons):
        out = {"AF India": {"currency": "INR", "grants": [], "individuals": [], "institutions": []}}
        giving_stages.grant_stages(out, ended, accts, 0, today=TODAY, donations=[
            {"account_id": a, "entity": "AF India", "date": "2026-08-18", "amount": "5", "currency": "INR", "grant_id": g}
            for a, g in dons])
        return [r["grant_id"] for r in out["AF India"]["renewals"]], [r["grant_id"] for r in out["AF India"]["lapsed"]]

    assert run() == (["P1", "F1"], ["P0"])
    assert run(("ACC-P", "")) == (["F1"], []), "a new gift is the renewal"
    assert run(("ACC-P", "P1")) == (["P1", "F1"], []), "a late payment on the grant is not, for that grant"
    assert run(("ACC-F", "")) == (["P1", "F1"], ["P0"]), "an organisation renews by grant"


def test_an_anonymous_pool_is_marked():
    out = {"AF India": {"currency": "INR", "grants": [], "individuals": [{"account_id": "ACC-ANON-X"}, {"account_id": "ACC-P"}],
                        "institutions": []}}
    giving_stages.people_years(out, [], [{"account_id": "ACC-ANON-X"}, {"account_id": "ACC-P"}])
    assert [r["pool"] for r in out["AF India"]["individuals"]] == ["1", ""]
