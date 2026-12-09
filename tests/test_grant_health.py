"""Grant health on the Giving page: the rules, calibrated against live data.

The first design rated every committed grant red if ANY flag was red and gated nothing; on
live data that coloured 49 of 63 committed grants red and 0 green — a rating nobody can act on.
These rules produce 14 red / 38 amber / 10 OK of 62 on the 2026-09-22 snapshot.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import compliance  # noqa: E402

TODAY = "2026-09-22"


def _ctx(own=None, shared=None):
    return {"by_grant": {"G1": own or []}, "by_acct": {"A1": shared or []},
            "today": TODAY, "acct_id": {"Acme": "A1"}}


def _g(**kw):
    base = {"grant_id": "G1", "account": "Acme", "status": "Signed",
            "mou_link": "https://x/mou", "budget_link": "https://x/budget"}
    base.update(kw)
    return base


def test_uncommitted_grant_owes_nothing():
    """Ungated, docs alone flagged 229 of 272 live grants — every Qualified lead got a
    paperwork warning for documents that cannot exist yet."""
    g = _g(status="Qualified", mou_link="", budget_link="")
    assert compliance.flags(g, [], _ctx()) == []
    assert compliance.health(g, []) == ""


def test_clean_committed_grant_is_ok():
    g = _g()
    assert compliance.health(g, compliance.flags(g, [], _ctx())) == "ok"


def test_tied_overdue_report_is_red_on_its_own():
    g = _g()
    fl = compliance.flags(g, [], _ctx(own=[{"deadline": "2026-06-30", "report_type": "Quarterly Report 1"}]))
    assert any(f["severity"] == "red" and "overdue" in f["label"] for f in fl)
    assert compliance.health(g, fl) == "red"


def test_account_level_overdue_is_amber_not_red():
    """An account-level row is fanned onto EVERY grant of the account. Scoring it red would
    let one untied row redden a whole donor."""
    g = _g()
    fl = compliance.flags(g, [], _ctx(shared=[{"deadline": "2026-06-30", "report_type": "Quarterly"}]))
    over = [f for f in fl if "overdue" in f["label"]]
    assert over and over[0]["severity"] == "amber"
    assert "account-level" in over[0]["detail"]
    assert compliance.health(g, fl) == "amber"


def test_one_family_is_amber_two_families_is_red():
    g = _g(mou_link="")                                    # docs only
    assert compliance.health(g, compliance.flags(g, [], _ctx())) == "amber"
    under = [{"code": "mismatch", "label": "Amount Mismatch", "detail": "d", "direction": "under"}]
    g2 = _g(mou_link="")                                   # docs + budget
    assert compliance.health(g2, compliance.flags(g2, under, _ctx())) == "red"


def test_budget_flags_pass_through_verbatim_with_the_existing_severity_rule():
    """grant_budget_flags owns the definition and its user-visible detail strings."""
    bf = [{"code": "no_budget", "label": "No budget", "detail": "EXACT DETAIL", "direction": ""},
          {"code": "mismatch", "label": "Amount Mismatch", "detail": "UNDER", "direction": "under"}]
    fl = {f["label"]: f for f in compliance.flags(_g(), bf, _ctx())}
    assert fl["No budget"]["severity"] == "red" and fl["No budget"]["detail"] == "EXACT DETAIL"
    assert fl["Amount Mismatch"]["severity"] == "amber"


def test_budget_doc_and_budget_app_no_longer_share_a_label():
    """'No budget' meant a missing DOCUMENT in one cell and no Budget-app line items in the
    next. Merged into one cell, the same words would say two different things."""
    labels = [f["label"] for f in compliance.flags(_g(budget_link=""),
              [{"code": "no_budget", "label": "No budget", "detail": "", "direction": ""}], _ctx())]
    assert "No budget doc" in labels and "No budget" in labels


def test_report_due_soon_is_amber():
    fl = compliance.flags(_g(), [], _ctx(own=[{"deadline": "2026-09-29", "report_type": "Q2"}]))
    assert any(f["severity"] == "amber" and "due in 7d" in f["label"] for f in fl)


def test_declared_cadence_with_nothing_scheduled_is_info_only():
    g = _g(reporting_frequency="Quarterly")
    fl = compliance.flags(g, [], _ctx())
    assert [f["severity"] for f in fl] == ["info"]
    assert compliance.health(g, fl) == "ok"               # info never colours the rating


def test_flags_are_most_severe_first():
    fl = compliance.flags(_g(mou_link="", reporting_frequency="Monthly"),
                          [{"code": "no_budget", "label": "No budget", "detail": "", "direction": ""}], _ctx())
    ranks = [f["rank"] for f in fl]
    assert ranks == sorted(ranks, reverse=True)


def test_decorate_sets_the_fields_explicitly():
    row = {"budget_flags": []}
    compliance.decorate(row, _g(mou_link=""), _ctx())
    assert row["health"] == "amber" and row["flags"]


# --- AI concern (the account summary, via concern_tasks.live) and the Why column ---------

def _cctx(level, **kw):
    ctx = _ctx(**kw)
    ctx["concern"] = {"A1": {"level": level, "headline": "Tranche held",
                             "why": "Acme is holding FR #2 until an audited GUC arrives.",
                             "as_of": "2026-09-10"}}
    return ctx


def test_red_concern_reddens_and_leads_the_why():
    g = _g()
    fl = compliance.flags(g, [], _cctx("red"))
    assert compliance.health(g, fl) == "red"
    w = compliance.why(fl, "red")
    assert w.startswith("Acme is holding FR #2") and "an AI read" not in w


def test_amber_concern_never_makes_two_areas_red():
    """Half of committed donors carry an amber concern on live data; an AI amber plus one
    missing document must stay amber, or red comes to mean "an LLM noticed something"."""
    g = _g(mou_link="")
    fl = compliance.flags(g, [], _cctx("amber"))
    assert {f["family"] for f in fl} == {"concern", "docs"}
    assert compliance.health(g, fl) == "amber"


def test_paperwork_leads_when_it_set_the_colour():
    g = _g(mou_link="", budget_link="")
    fl = compliance.flags(g, [], _cctx("amber"))
    w = compliance.why(fl, compliance.health(g, fl))
    assert w.startswith("No signed MoU on file; no budget document linked.")
    assert "From the channel: Acme is holding" in w


def test_why_is_blank_when_ok_and_phrases_budget_money():
    g = _g()
    assert compliance.why(compliance.flags(g, [], _ctx()), "ok") == ""
    bf = [{"code": "mismatch", "label": "Amount Mismatch", "direction": "over", "delta": 660000.0}]
    fl = compliance.flags(g, bf, _ctx())
    assert compliance.why(fl, compliance.health(g, fl), bf) == \
        "Budget mismatch: the Budget app commits ₹6.6L more than the grant holds."
    bu = [{"code": "mismatch", "label": "Under-allocated · ₹6.6L", "direction": "under",
           "delta": -660000.0}]
    fu = compliance.flags(g, bu, _ctx())
    assert compliance.why(fu, compliance.health(g, fu), bu) == \
        "Under-allocated: ₹6.6L of the grant is not yet allocated in the Budget app."


def test_due_soon_reads_as_words():
    fl = compliance.flags(_g(), [], _ctx(own=[{"deadline": "2026-09-30", "report_type": "Quarterly"}]))
    assert compliance.why(fl, "amber") == "Quarterly is due in 8 days."


def test_no_concern_table_is_harmless(monkeypatch):
    monkeypatch.setattr(compliance.webdb, "rows", lambda t, *a, **k: [])
    assert compliance.health_context()["concern"] == {}


def test_a_concern_about_one_grant_rides_only_on_that_grant():
    ctx = _cctx("amber")
    ctx["concern"]["A1"]["about"] = "G-OTHER"
    assert "concern" not in {f["family"] for f in compliance.flags(_g(), [], ctx)}
    ctx["concern"]["A1"]["about"] = _g()["grant_id"]
    assert "concern" in {f["family"] for f in compliance.flags(_g(), [], ctx)}
