"""next_move.py: the code picks each account's most urgent move and its colour (Dec 2026)."""
import datetime as dt

import next_move

TODAY = dt.date(2026, 12, 21)
F = {"committed": {"signed", "approved"}, "pipeline": {"sent", "renewal due"},
     "cultivation": {"qualified lead", "outreach made", "in conversation", "concept note"},
     "live": set(), "prob": {}, "out_labels": {}}     # grant_funnel.funnel()'s shape, code defaults


def g(gid, status, **kw):
    return {"grant_id": gid, "grant_name": f"Grant {gid}", "status": status, "entity": "AF India", **kw}


def top(grants, reports=(), heard="", sent=""):
    m = next_move.account_moves(list(grants), list(reports), heard, sent, TODAY, F)
    return m[0] if m else None


def test_an_overdue_report_beats_a_renewal_and_is_red():
    m = top([g("G1", "Signed", end_date="2027-03-31")],
            [{"report_type": "Utilisation certificate", "deadline": "2026-11-30"}])
    assert (m["code"], m["level"]) == ("report_overdue", "red")
    assert "30 Nov 2026" in m["line"]


def test_a_report_due_soon_is_amber_and_a_quiet_book_is_green():
    assert top([g("G1", "Signed", end_date="2028-03-31")],
               [{"report_type": "Report", "deadline": "2027-01-10"}])["code"] == "report_due"
    m = top([g("G1", "Signed", end_date="2028-03-31")], [{"report_type": "Report", "deadline": "2027-06-30"}])
    assert (m["code"], m["level"]) == ("on_track", "green") and "30 Jun 2027" in m["line"]


def test_renewals_turn_red_inside_ninety_days_of_the_year_end():
    grant = [g("G1", "Signed", end_date="2027-03-31")]
    assert top(grant)["level"] == "amber", "ends 31 Mar 2027, AF India's year end: 100 days out"
    m = next_move.account_moves(grant, [], "", "", dt.date(2027, 1, 5), F)[0]
    assert (m["code"], m["level"]) == ("renew_now", "red"), "inside ninety days"
    assert top([g("G1", "Signed", end_date="2027-05-31")])["code"] == "renew_soon", "ends inside six months"
    assert top([g("G1", "Signed", end_date="2027-12-31", entity="AF USA")])["code"] == "on_track", \
        "AF USA's year ends 31 Dec 2026; a grant running a year past it is not up yet"


def test_a_renewal_under_way_or_a_no_renewal_mark_stops_the_alarm():
    started = top([g("G1", "Signed", end_date="2027-03-31"), g("G2", "Sent", renews_grant_id="G1")], heard="2026-12-15")
    assert started["code"] in ("renewal_started", "decision_soon", "decision_passed", "pipeline_quiet")
    assert all(m["code"] != "renew_now" for m in next_move.account_moves(
        [g("G1", "Signed", end_date="2027-03-31", no_renewal="1")], [], "", "", TODAY, F))


def test_pipeline_flags_a_passed_decision_red():
    m = top([g("G1", "Sent", decision_date="2026-12-01")], heard="2026-12-18")
    assert (m["code"], m["level"]) == ("decision_passed", "red")


def test_cultivation_goes_red_after_sixty_quiet_days():
    assert top([g("G1", "In conversation")], heard="2026-09-01")["level"] == "red"
    assert top([g("G1", "In conversation")], heard="2026-11-01")["code"] == "quiet"
    assert top([g("G1", "In conversation")], heard="2026-12-10") is None


def test_prospecting_chases_an_unanswered_email():
    m = top([g("G1", "Outreach made")], sent="2026-12-01")
    assert (m["code"], m["level"]) == ("no_reply", "red") and "1 Dec 2026" in m["line"]
    assert top([g("G1", "Outreach made")], sent="2026-12-01", heard="2026-12-05") is None, "they replied"
    assert top([g("G1", "Outreach made")], sent="2026-12-18") is None, "too soon to chase"
    assert top([g("G1", "Qualified lead", created_at="2026-10-01")])["code"] == "reach_out"
    assert top([g("G1", "Qualified lead", created_at="2026-12-10")])["code"] == "new_lead", "a new lead is green"


def test_a_qualified_lead_we_have_heard_from_needs_its_stage_moved():
    """Live, 21 Dec 2026: 13 of 57 Qualified-lead accounts had written to us or had notes."""
    m = top([g("G1", "Qualified lead", created_at="2026-06-01")], heard="2026-11-20")
    assert (m["code"], m["level"]) == ("stage_behind", "amber") and "20 Nov 2026" in m["line"]


def test_a_won_renewal_reads_renewed():
    m = top([g("G1", "Signed", end_date="2027-03-31"), g("G2", "Signed", renews_grant_id="G1", end_date="2028-03-31")])
    assert any(x["code"] == "renewed" and x["line"] == "Renewed: Grant G2 is Signed."
               for x in next_move.account_moves([g("G1", "Signed", end_date="2027-03-31"),
                                                 g("G2", "Signed", renews_grant_id="G1", end_date="2028-03-31")],
                                                [], "", "", TODAY, F))
    assert m["level"] == "green"


def test_lapsed_names_the_grant_that_ended():
    m = top([g("G1", "Signed", end_date="2025-03-31")])
    assert m["code"] == "lapsed" and "31 Mar 2025" in m["line"]
    assert top([g("G1", "Signed", end_date="2022-03-31")]) is None, "past three years: off the list"


def test_year_end_by_entity():
    assert next_move.year_end("AF India", dt.date(2026, 12, 21)) == dt.date(2027, 3, 31)
    assert next_move.year_end("AF India", dt.date(2027, 2, 1)) == dt.date(2027, 3, 31)
    assert next_move.year_end("AF USA", dt.date(2026, 12, 21)) == dt.date(2026, 12, 31)


def test_two_reports_or_two_ended_grants_on_one_day_do_not_crash():
    """Staging, 21 Dec 2026: two reports due the same day made sorted() compare the rows."""
    same = [{"report_type": "UC", "deadline": "2026-11-30"}, {"report_type": "Narrative", "deadline": "2026-11-30"}]
    m = top([g("G1", "Signed", end_date="2028-03-31")], same)
    assert m["code"] == "report_overdue" and "(+1 more)" in m["line"]
    assert top([g("G1", "Signed", end_date="2025-03-31"), g("G2", "Signed", end_date="2025-03-31")])["code"] == "lapsed"


def test_the_af_usa_mirror_raises_no_renewal_or_lapsed_move():
    assert top([g("U1", "Signed", end_date="2027-03-31", _mirror=True)])["code"] == "on_track"
    assert top([g("U1", "Signed", end_date="2025-03-31", _mirror=True)]) is None
