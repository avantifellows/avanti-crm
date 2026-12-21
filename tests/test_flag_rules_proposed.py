"""The proposed flags (docs/FLAGS.md, PR 7 of the grant page redesign): each reports fired, clear
or unknown, and every one is registered SWITCHED OFF, so production shows exactly today's flags
until Akshay decides FLAGS.md's decisions 1–6 and 8.

All data is fake (Example Foundation, Acme Trust, EXF-ORG).
"""
from __future__ import annotations

import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import compliance  # noqa: E402
import flag_decisions as D  # noqa: E402
import flag_engine as E  # noqa: E402
import flag_fixtures as F  # noqa: E402

TODAY = "2026-12-21"
PROPOSED = ("PAY-OVERDUE", "BUD-LINE-OVER", "BUD-UNSPENT", "CONTACT-30", "DOC-NEEDED",
            "COMMS-NOPLAN", "FIELDS-STAGE", "DECISION-PASSED", "RENEWAL-ASK-LATE")
FUNNEL = {"committed": {"approved", "signed"}, "pipeline": {"sent", "renewal due"},
          "cultivation": {"qualified lead"}}


def _renewals(end="2027-01-31", **old):
    """The renewals source: G0, a signed grant ending `end`, renewed by the ask GR-1."""
    g0 = dict({"grant_id": "G0", "status": "Signed", "end_date": end, "archived": "", "no_renewal": ""}, **old)
    return {"grants": {"G0": g0}, "renewed": {"G0"}}


def _ctx(**kw):
    """Every source the proposed rules read, readable, nothing wrong."""
    ctx = {"today": TODAY, "funnel": FUNNEL, "acct_id": {"Example Foundation": "ACC-EXAMPLE"},
           "payouts": {}, "budget_pull": {}, "last_heard": {"ACC-EXAMPLE": ("2026-12-10", "email")},
           "comms_planned": set(), "renewals": _renewals(), "acct_fr_poc": {"Example Foundation": "AS"},
           "funds_of": lambda g: 100000.0}
    ctx.update(kw)
    return ctx


def _without(*keys):
    return {k: v for k, v in _ctx().items() if k not in keys}


def _g(**kw):
    g = {"grant_id": "G1", "account": "Example Foundation", "status": "Signed", "grant_code": "EXF-ORG",
         "entity": "AF India", "currency": "INR", "start_date": "2026-04-01", "end_date": "2027-03-31",
         "fc_nfc": "FC", "cost_centre": "Example Centre", "grant_flexibility": "Restricted",
         "line_item_adherence": "Yes", "utilisation": "Full utilisation", "grant_type": "Foundation",
         "mou_link": "https://example.org/mou", "proposal_link": "https://example.org/p",
         "budget_link": "https://example.org/b", "reports_link": "https://example.org/r",
         "comms_q1": "Site visit photos", "archived": ""}
    g.update(kw)
    return g


def _pull(actuals, projection, lines=()):
    return {"EXF-ORG": {"actuals": actuals, "projection": projection,
                        "lines": [{"line": n, "funds": f, "actuals": a, "projection": p} for n, f, a, p in lines]}}


_DUE = [{"disb_id": "DB-1", "due_date": "2026-10-01", "amount": "50000", "currency": "INR",
         "note": "on signing", "status": "due"},
        {"disb_id": "DB-2", "due_date": "2027-01-01", "amount": "50000", "currency": "INR",
         "note": "", "status": "upcoming"}]
_RENEW = dict(status="Renewal due", renews_grant_id="G0", fy28_amount="100000")

# code -> (fired case, clear case, unknown case or None when the rule reads only the grant)
CASES = {
    "PAY-OVERDUE": ((_g(), _ctx(payouts={"G1": _DUE})),
                    (_g(), _ctx(payouts={"G1": _DUE[1:]})),
                    (_g(), _without("payouts"))),
    "BUD-LINE-OVER": ((_g(), _ctx(budget_pull=_pull(90000, 10000, [("Travel", 10000, 9000, 2000)]))),
                      (_g(), _ctx(budget_pull=_pull(90000, 10000, [("Travel", 10000, 9000, 1000)]))),
                      (_g(), _ctx(budget_pull=None))),
    "BUD-UNSPENT": ((_g(), _ctx(budget_pull=_pull(50000, 10000))),
                    (_g(), _ctx(budget_pull=_pull(90000, 10000))),
                    (_g(), _ctx(budget_pull=None))),
    "CONTACT-30": ((_g(), _ctx(last_heard={"ACC-EXAMPLE": ("2026-10-01", "email")})),
                   (_g(), _ctx()),
                   (_g(), _without("last_heard"))),
    "DOC-NEEDED": ((_g(proposal_link=""), _ctx()),
                   (_g(), _ctx()),
                   None),
    "COMMS-NOPLAN": ((_g(comms_q1="N/A"), _ctx()),
                     (_g(), _ctx()),
                     (_g(comms_q1=""), _without("comms_planned"))),
    "FIELDS-STAGE": ((_g(fc_nfc=""), _ctx()),
                     (_g(), _ctx()),
                     (_g(), _without("acct_fr_poc"))),
    "DECISION-PASSED": ((_g(status="Sent", decision_date="2026-11-30"), _ctx()),
                        (_g(status="Sent", decision_date="2027-01-31"), _ctx()),
                        None),
    "RENEWAL-ASK-LATE": ((_g(**_RENEW), _ctx(renewals=_renewals("2027-01-31"))),
                         (_g(**_RENEW), _ctx(renewals=_renewals("2027-06-30"))),
                         (_g(**_RENEW), _without("renewals"))),
}


def _run(code, g, ctx):
    return E.run(g, ctx, [E.rule(code)])


def _states(code, g, ctx):
    return [r["state"] for r in _run(code, g, ctx)]


# --- every proposed rule is registered, and switched off --------------------------------------

def test_every_proposed_rule_is_registered_and_off():
    allc = [r.code for r in E.all_rules()]
    on = [r.code for r in E.registry()]
    assert sorted(CASES) == sorted(PROPOSED) == sorted(D.SWITCHED_ON)
    for code in PROPOSED:
        assert code in allc and code not in on, code
        assert D.SWITCHED_ON[code] is False, f"{code} must stay off until Akshay decides"
        r = E.rule(code)          # resolvable while off: a Not needed can be stored against it
        assert r.box and r.family == D.FAMILY[code] and r.title and r.suppressible, code
        assert r.severity == D.SEVERITY[code], code
    assert len(allc) == len(set(allc)) == len(on) + len(PROPOSED)


def test_the_off_state_changes_nothing_on_the_fixtures():
    """Every parity fixture under every context: the engine's default run is exactly a run of
    today's rules alone, so the proposed rules add no result, fired or otherwise. (The golden file
    itself is checked, untouched, by tests/test_flag_engine_parity.py.)"""
    today_rules = [r for r in E.all_rules() if r.code not in PROPOSED]
    for cname, (ctx, codes, committed) in F.contexts().items():
        ctx = dict(ctx, budget_codes=codes, committed=committed, funds_of=lambda g: 0.0)
        for g, _funds in F.CASES:
            assert E.run(g, ctx) == E.run(g, ctx, today_rules), (cname, g["grant_id"])
            assert not {r["code"] for r in E.run(g, ctx)} & set(PROPOSED)


def test_the_context_reads_nothing_while_every_rule_is_off():
    assert D.context() == {}
    assert not set(compliance.health_context()) & {"payouts", "budget_pull", "last_heard",
                                                   "comms_planned", "renewals", "acct_fr_poc"}


def test_turning_a_rule_on_is_one_line(monkeypatch):
    monkeypatch.setitem(D.SWITCHED_ON, "FIELDS-STAGE", True)
    assert "FIELDS-STAGE" in [r.code for r in E.registry()]
    res = E.run(_g(status="Qualified lead", grant_type=""), _ctx())
    assert [r["code"] for r in res] == ["FIELDS-STAGE"] and res[0]["state"] == "fired"


def test_doc_needed_replaces_doc_mou_and_doc_budget_when_on(monkeypatch):
    g = _g(mou_link="", budget_link="")
    before = {r["code"] for r in E.run(g, {"today": TODAY, "funnel": FUNNEL}) if r["state"] == "fired"}
    assert {"DOC-MOU", "DOC-BUDGET"} <= before and "DOC-NEEDED" not in before
    monkeypatch.setitem(D.SWITCHED_ON, "DOC-NEEDED", True)
    after = [r for r in E.run(g, {"today": TODAY, "funnel": FUNNEL}) if r["state"] == "fired"]
    assert {r["code"] for r in after} & {"DOC-MOU", "DOC-BUDGET", "DOC-NEEDED"} == {"DOC-NEEDED"}
    assert sorted(r["item"] for r in after if r["code"] == "DOC-NEEDED") == ["budget_link", "mou_link"]


# --- fired / clear / unknown, one rule at a time ----------------------------------------------

@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_fires(code):
    g, ctx = CASES[code][0]
    res = [r for r in _run(code, g, ctx) if r["state"] != "clear"]
    assert res and all(r["state"] == "fired" for r in res), res
    assert res[0]["code"] == code and res[0]["label"] and res[0]["detail"]


@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_is_clear(code):
    g, ctx = CASES[code][1]
    assert set(_states(code, g, ctx)) == {"clear"}


@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_is_unknown_when_its_source_is_missing(code):
    if CASES[code][2] is None:
        # Reads only the grant: a blank field is a fact, never "can't tell".
        g, ctx = CASES[code][0]
        assert "unknown" not in _states(code, g, {"today": TODAY, "funnel": FUNNEL})
        return
    g, ctx = CASES[code][2]
    res = _run(code, g, ctx)
    assert [r["state"] for r in res] == ["unknown"], res
    assert res[0]["reason"]


@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_applies_only_at_its_stages(code):
    """Not applicable is no result at all (flag_engine.run): Ended, Rejected, Paused get none."""
    g, ctx = CASES[code][0]
    for status in ("Grant Complete / Ended", "Rejected", "On hold"):
        assert _run(code, dict(g, status=status), ctx) == [], (code, status)


# --- the details of each rule -------------------------------------------------------------------

def test_pay_overdue_is_one_flag_per_payout_and_red():
    two = [dict(_DUE[0]), dict(_DUE[0], disb_id="DB-3", due_date="2026-11-01")]
    res = _run("PAY-OVERDUE", _g(), _ctx(payouts={"G1": two}))
    assert [(r["item"], r["severity"]) for r in res] == [("DB-1", "red"), ("DB-3", "red")]
    assert "on signing" in res[0]["detail"]
    # "part" is not in FLAGS.md's rule; a grant with no schedule is clear, not unknown.
    assert _states("PAY-OVERDUE", _g(), _ctx(payouts={"G1": [dict(_DUE[0], status="part")]})) == ["clear"]
    assert _states("PAY-OVERDUE", _g(grant_id="G9"), _ctx(payouts={"G1": _DUE})) == ["clear"]


def test_line_over_reads_the_rounded_percent_and_the_adherence_switch(monkeypatch):
    # 100.4% rounds to 100: on screen that is not over, so it is not flagged.
    just = _ctx(budget_pull=_pull(0, 0, [("Travel", 100000, 100400, 0)]))
    assert _states("BUD-LINE-OVER", _g(), just) == ["clear"]
    over = _ctx(budget_pull=_pull(0, 0, [("Travel", 10000, 9000, 2000), ("Salaries", 50000, 40000, 0)]))
    assert [r["item"] for r in _run("BUD-LINE-OVER", _g(), over) if r["state"] == "fired"] == ["Travel"]
    # Decision 2: by default only grants held to line items.
    assert _states("BUD-LINE-OVER", _g(line_item_adherence="No"), over) == ["clear"]
    monkeypatch.setattr(D, "LINE_OVER_ADHERENT_ONLY", False)
    assert _states("BUD-LINE-OVER", _g(line_item_adherence="No"), over) == ["fired"]
    # Not in the pull (AF USA, no code): clear, not unknown.
    assert _states("BUD-LINE-OVER", _g(grant_code="USA-EXAMPLE", entity="AF USA"), over) == ["clear"]


def test_unspent_needs_full_utilisation_and_honours_the_margin(monkeypatch):
    low = _ctx(budget_pull=_pull(90000, 6000))           # 96% of 1,00,000
    assert _states("BUD-UNSPENT", _g(), low) == ["fired"]
    assert _states("BUD-UNSPENT", _g(utilisation="Carry forward allowed"), low) == ["clear"]
    assert _states("BUD-UNSPENT", _g(utilisation=""), low) == ["clear"]
    monkeypatch.setattr(D, "UNSPENT_BELOW_PCT", 95)
    assert _states("BUD-UNSPENT", _g(), low) == ["clear"]
    assert _states("BUD-UNSPENT", _g(), _without("funds_of") | {"budget_pull": _pull(1, 1)}) == ["unknown"]


def test_contact_30_threshold_and_never(monkeypatch):
    on_the_day = _ctx(last_heard={"ACC-EXAMPLE": ("2026-11-21", "meeting")})     # 30 days ago
    assert _states("CONTACT-30", _g(), on_the_day) == ["clear"]
    r = _run("CONTACT-30", _g(), _ctx(last_heard={}))[0]
    assert (r["state"], r["label"], r["item"]) == ("fired", "No contact on record", "ACC-EXAMPLE")
    monkeypatch.setattr(D, "CONTACT_DAYS", 90)
    assert _states("CONTACT-30", _g(), _ctx(last_heard={"ACC-EXAMPLE": ("2026-10-01", "email")})) == ["clear"]


def test_doc_needed_is_one_result_per_document_and_ignores_optional_ones():
    res = _run("DOC-NEEDED", _g(mou_link="", reports_link="", kpi_link="", folder_link=""), _ctx())
    assert {r["item"]: r["state"] for r in res} == {"mou_link": "fired", "proposal_link": "clear",
                                                     "budget_link": "clear", "reports_link": "fired"}


def test_comms_plan_counts_an_ask_or_an_engagement():
    bare = _g(comms_q1="")
    assert _states("COMMS-NOPLAN", bare, _ctx()) == ["fired"]
    assert _states("COMMS-NOPLAN", dict(bare, comms_ask="A thank-you post"), _ctx()) == ["clear"]
    assert _states("COMMS-NOPLAN", bare, _ctx(comms_planned={"G1"})) == ["clear"]


def test_fields_stage_lists_the_core_fields_by_stage():
    r = _run("FIELDS-STAGE", _g(fc_nfc="", utilisation=""), _ctx())[0]
    assert r["label"] == "2 fields to fill for this stage"
    assert "FC / NFC" in r["detail"] and "Utilisation rule" in r["detail"]
    # AF USA: the money terms are not asked for.
    assert _states("FIELDS-STAGE", _g(entity="AF USA", cost_centre="", utilisation=""), _ctx()) == ["clear"]
    # Cultivation: FR POC is the account's.
    lead = _g(status="Qualified lead")
    assert _states("FIELDS-STAGE", lead, _ctx()) == ["clear"]
    r = _run("FIELDS-STAGE", lead, _ctx(acct_fr_poc={}))[0]
    assert r["label"] == "1 field to fill for this stage" and "FR POC" in r["detail"]
    # Pipeline at Renewal due also needs the grant it renews.
    r = _run("FIELDS-STAGE", _g(status="Renewal due", fy28_amount="5"), _ctx())[0]
    assert "The grant it renews" in r["detail"]


def test_fields_stage_leaves_out_a_field_marked_not_needed():
    snap = {"by_grant": {"G1": [{"suppression_id": "FS-1", "grant_id": "G1", "flag_code": "FIELDS-STAGE",
                                 "item": "fc_nfc", "kind": "not_needed", "note": "Not an Indian grant",
                                 "set_by": "a@example.org", "set_at": "2026-12-01"}]},
            "defaults": [], "today": TODAY}
    g = _g(fc_nfc="", utilisation="")
    r = _run("FIELDS-STAGE", g, _ctx(suppress=snap))[0]
    assert r["label"] == "1 field to fill for this stage" and "FC / NFC" not in r["detail"]
    assert _states("FIELDS-STAGE", _g(fc_nfc=""), _ctx(suppress=snap)) == ["clear"]


def test_renewal_ask_late_red_then_two_steps(monkeypatch):
    r = _run("RENEWAL-ASK-LATE", *CASES["RENEWAL-ASK-LATE"][0])[0]
    assert r["severity"] == "red" and "ends in 41 days" in r["detail"]
    # Only at Renewal due; another pipeline status is clear.
    assert _states("RENEWAL-ASK-LATE", _g(status="Sent", renews_grant_id="G0"),
                   _ctx()) == ["clear"]
    monkeypatch.setattr(D, "RENEWAL_ASK_LATE_DAYS", 30)
    monkeypatch.setattr(D, "RENEWAL_ASK_AMBER_DAYS", 90)
    r = _run("RENEWAL-ASK-LATE", *CASES["RENEWAL-ASK-LATE"][0])[0]
    assert r["severity"] == "amber"


@pytest.mark.parametrize("old", [{"no_renewal": "1"}, {"status": "Grant Complete / Ended"},
                                 {"archived": "1"}, {"end_date": ""}])
def test_renewal_ask_late_reads_renewal_state(old):
    """Only a renewed grant whose grant_renewals.renewal_state is STARTED counts: Not renewing,
    no longer committed, archived or without an end date is clear, never a second definition."""
    assert _states("RENEWAL-ASK-LATE", _g(**_RENEW), _ctx(renewals=_renewals(**old))) == ["clear"]


def test_fr_unchecked_turns_amber_only_from_the_decided_date(monkeypatch):
    lines = {"lines": {"EXF-ORG": [("Salaries", 80000)]}, "checks": {}}
    ctx = {"today": TODAY, "funnel": FUNNEL, "line_checks": lines}
    assert _run("FR-UNCHECKED", _g(), ctx)[0]["severity"] == "info"      # today's rule
    monkeypatch.setattr(D, "FR_UNCHECKED_AMBER_FROM", "2027-01-15")
    assert _run("FR-UNCHECKED", _g(), ctx)[0]["severity"] == "info"      # before the date
    assert _run("FR-UNCHECKED", _g(), dict(ctx, today="2027-01-15"))[0]["severity"] == "amber"


def test_proposed_families_never_redden_a_row_on_their_own():
    """compliance.health: two paperwork families make a row red; the nudge families do not count."""
    fl = [{"family": f, "severity": "amber", "rank": 2} for f in ("relationship", "comms", "fields")]
    assert compliance.health(_g(), fl) == "amber"
    assert compliance.health(_g(), fl + [{"family": "docs", "severity": "amber", "rank": 2},
                                         {"family": "money", "severity": "amber", "rank": 2}]) == "red"


# --- the context, on the test database -------------------------------------------------------

def test_context_builds_each_source_for_the_rules_asked(crm_full):
    ctx = D.context(PROPOSED)
    for k in ("payouts", "budget_pull", "last_heard", "comms_planned", "renewals", "acct_fr_poc", "funds_of"):
        assert k in ctx, k
    assert ctx["budget_pull"] is None                # no Budget app pull on the test database
    assert ctx["acct_fr_poc"]["Example Foundation"] == "AS"
    assert ctx["renewals"]["grants"]["GR-1"]["grant_id"] == "GR-1"
    assert isinstance(ctx["renewals"]["renewed"], set)
    assert D.context(["CONTACT-30"]).keys() == {"last_heard"}
