"""flag_engine: every rule reports fired, clear or unknown; the gate is the funnel bucket; and
counts() is the browser's Issues rule.

All data is fake (Example Foundation, Acme Trust, EXF-ORG).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import budget_utilisation  # noqa: E402
import flag_engine as E  # noqa: E402
import flag_fixtures as F  # noqa: E402
import grant_funnel  # noqa: E402

TODAY = "2026-09-22"
_LINES = [("Salaries", 80000), ("Travel", 20000)]


def _ctx(**kw):
    """Every source readable, nothing on file."""
    ctx = {"by_grant": {}, "by_acct": {}, "today": TODAY,
           "acct_id": {"Example Foundation": "ACC-EXAMPLE"},
           "concern": {}, "renewed": set(), "line_checks": {"lines": {}, "checks": {}},
           "budget_codes": {"EXF-ORG"}, "committed": {"EXF-ORG": 100000.0},
           "funds_of": lambda g: 100000.0,
           "funnel": {"committed": {"approved", "signed"}, "pipeline": {"sent"},
                      "cultivation": {"qualified lead"}}}
    ctx.update(kw)
    return ctx


def _g(**kw):
    g = {"grant_id": "G1", "account": "Example Foundation", "status": "Signed",
         "grant_code": "EXF-ORG", "entity": "AF India", "end_date": "2028-03-31",
         "mou_link": "https://example.org/mou", "budget_link": "https://example.org/budget",
         "reporting_frequency": "", "no_renewal": "", "archived": ""}
    g.update(kw)
    return g


def _without(*keys):
    return {k: v for k, v in _ctx().items() if k not in keys}


def _checked(verdict, fp):
    return {"lines": {"EXF-ORG": _LINES},
            "checks": {"G1": {"verdict": verdict, "lines_fp": fp, "note": "MoU says otherwise",
                              "checked_by": "fr@example.org", "checked_at": "2026-09-01T10:00:00",
                              "committed_total": 90000}}}


_FP = budget_utilisation._fp(_LINES)
_NOINDEX = _without("by_grant", "by_acct")

# code -> (fired (grant, ctx), clear (grant, ctx), unknown (grant, ctx) or None = cannot be unknown)
CASES = {
    "REP-OVERDUE": ((_g(), _ctx(by_grant={"G1": [{"deadline": "2026-06-30", "report_type": "Q1"}]})),
                    (_g(), _ctx(by_acct={"ACC-EXAMPLE": [{"deadline": "2026-06-30"}]})),
                    (_g(), _NOINDEX)),
    "REP-OVERDUE-ACCT": ((_g(), _ctx(by_acct={"ACC-EXAMPLE": [{"deadline": "2026-06-30"}]})),
                         (_g(), _ctx(by_grant={"G1": [{"deadline": "2026-06-30"}]})),
                         (_g(), _NOINDEX)),
    "REP-SOON": ((_g(), _ctx(by_grant={"G1": [{"deadline": "2026-10-06"}]})),
                 (_g(), _ctx(by_grant={"G1": [{"deadline": "2026-10-07"}]})),
                 (_g(), _NOINDEX)),
    "REP-NODATES": ((_g(reporting_frequency="Quarterly"), _ctx()),
                    (_g(), _ctx()),
                    (_g(reporting_frequency="Quarterly"), _NOINDEX)),
    "DOC-MOU": ((_g(mou_link=" "), _ctx()), (_g(), _ctx()), None),
    "DOC-BUDGET": ((_g(budget_link=""), _ctx()), (_g(), _ctx()), None),
    "REN-NOTSTARTED": ((_g(end_date="2026-12-31"), _ctx()),
                       (_g(end_date="2026-12-31"), _ctx(renewed={"G1"})),
                       (_g(end_date="2026-12-31"), _without("renewed"))),
    "CONCERN": ((_g(), _ctx(concern={"ACC-EXAMPLE": {"level": "red", "about": "", "headline": "Held"}})),
                (_g(), _ctx(concern={"ACC-EXAMPLE": {"level": "red", "about": "G2", "headline": "Held"}})),
                (_g(), _without("concern"))),
    "BUD-NONE": ((_g(grant_code="EXF-NEW"), _ctx()), (_g(), _ctx()),
                 (_g(grant_code="EXF-NEW"), _ctx(budget_codes=None))),
    "BUD-OVER": ((_g(), _ctx(committed={"EXF-ORG": 300000.0})),
                 (_g(), _ctx(committed={"EXF-ORG": 100900.0})),
                 (_g(), _ctx(budget_codes=None, committed={"EXF-ORG": 300000.0}))),
    "BUD-UNDER": ((_g(), _ctx(committed={"EXF-ORG": 10000.0})),
                  (_g(), _ctx(committed={"EXF-ORG": 99100.0})),
                  (_g(), _ctx(budget_codes=None, committed={"EXF-ORG": 10000.0}))),
    "FR-UNCHECKED": ((_g(), _ctx(line_checks={"lines": {"EXF-ORG": _LINES}, "checks": {}})),
                     (_g(), _ctx()),
                     (_g(), _without("line_checks"))),
    "FR-CHANGED": ((_g(), _ctx(line_checks=_checked("matches", "stale"))),
                   (_g(), _ctx(line_checks=_checked("matches", _FP))),
                   (_g(), _without("line_checks"))),
    "FR-DIFFERS": ((_g(), _ctx(line_checks=_checked("differs", _FP))),
                   (_g(), _ctx(line_checks=_checked("no_document", _FP))),
                   (_g(), _without("line_checks"))),
}


def _states(code, g, ctx):
    return [r["state"] for r in E.run(g, ctx, [E.rule(code)])]


def test_every_rule_that_exists_today_is_registered_once():
    codes = [r.code for r in E.registry()]
    assert sorted(codes) == sorted(CASES)
    assert len(codes) == len(set(codes))
    for r in E.registry():
        assert r.stages == {"committed"}, r.code       # today every rule is Committed-only
        assert r.box and r.family and r.title, r.code


@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_fires(code):
    g, ctx = CASES[code][0]
    res = E.run(g, ctx, [E.rule(code)])
    assert [r["state"] for r in res] == ["fired"], res
    assert res[0]["code"] == code and res[0]["label"] and res[0]["box"] == E.rule(code).box


@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_is_clear(code):
    g, ctx = CASES[code][1]
    assert _states(code, g, ctx) == ["clear"]


@pytest.mark.parametrize("code", sorted(CASES))
def test_rule_is_unknown_when_its_source_is_missing(code):
    if CASES[code][2] is None:
        # Reads only the grant: a missing field is a missing document, never "can't tell".
        g = {k: v for k, v in _g().items() if k not in ("mou_link", "budget_link")}
        assert _states(code, g, _ctx()) == ["fired"]
        return
    g, ctx = CASES[code][2]
    res = E.run(g, ctx, [E.rule(code)])
    assert [r["state"] for r in res] == ["unknown"], res
    assert res[0]["reason"]


def test_over_and_under_are_unknown_when_there_is_no_budget_to_compare():
    """A grant with no budget is BUD-NONE; whether it is over or under cannot be said, and a
    task linked to BUD-OVER must not close because the budget vanished."""
    g = _g(grant_code="EXF-NEW")
    assert _states("BUD-NONE", g, _ctx()) == ["fired"]
    assert _states("BUD-OVER", g, _ctx()) == ["unknown"]
    assert _states("BUD-UNDER", g, _ctx()) == ["unknown"]


def test_af_usa_is_clear_of_the_budget_rules_not_unknown():
    g = _g(entity="AF USA", grant_code="USA-EXAMPLE")
    for code in ("BUD-NONE", "BUD-OVER", "BUD-UNDER"):
        assert _states(code, g, _ctx()) == ["clear"], code


def test_a_red_concern_is_red():
    g, ctx = CASES["CONCERN"][0]
    r = E.run(g, ctx, [E.rule("CONCERN")])[0]
    assert (r["severity"], r["rank"]) == ("red", 3)


def test_each_overdue_report_is_its_own_item():
    rows = [{"reporting_id": "R1", "deadline": "2026-05-31", "report_type": "Q4"},
            {"reporting_id": "R2", "deadline": "2026-06-30", "report_type": "Q1"}]
    res = E.run(_g(), _ctx(by_grant={"G1": rows}), [E.rule("REP-OVERDUE")])
    assert [(r["item"], r["label"]) for r in res] == [("R1", "Q4 overdue"), ("R2", "Q1 overdue")]


def test_a_rule_outside_its_stage_gives_no_result_at_all():
    """Not applicable is neither clear nor unknown: a grant moving to Ended must not read as
    'every flag cleared' (docs/FLAGS.md, flags and tasks, condition 1)."""
    for status in ("Sent", "Qualified lead", "Grant Complete / Ended", "Rejected", "On hold", ""):
        assert E.run(_g(status=status, mou_link=""), _ctx()) == [], status


def test_evaluate_runs_every_rule_on_every_grant():
    grants = [_g(), _g(grant_id="G2", mou_link=""), _g(grant_id="G3", status="Sent")]
    out = E.evaluate(grants, _ctx())
    assert set(out) == {"G1", "G2", "G3"}
    assert len(out["G1"]) == len(E.registry()) and out["G3"] == []
    assert {r["state"] for r in out["G1"]} == {"clear"}
    assert [r["code"] for r in out["G2"] if r["state"] == "fired"] == ["DOC-MOU"]
    unread = E.evaluate(grants, _ctx(budget_codes=None))
    assert {r["code"] for r in unread["G1"] if r["state"] == "unknown"} == {"BUD-NONE", "BUD-OVER", "BUD-UNDER"}


def test_evaluate_is_fast_enough_for_giving():
    """Giving checks every grant at once (358 live on 19 Dec): no rule may read the database."""
    import time
    grants = [_g(grant_id=f"G{i}", mou_link="" if i % 3 else "x") for i in range(2000)]
    t = time.perf_counter()
    E.evaluate(grants, _ctx())
    assert time.perf_counter() - t < 2.0


def test_context_builds_every_source_once():
    """The real context, on the test database: every key a rule reads is there."""
    ctx = E.context()
    for k in ("by_grant", "by_acct", "today", "acct_id", "concern", "renewed", "line_checks",
              "funnel", "budget_codes", "committed", "funds_of"):
        assert k in ctx, k
    assert ctx["funds_of"]({"fy27_amount": "1000", "fy27_carry": "250"}) == 1250.0


# --- the gate ---------------------------------------------------------------------------------

@pytest.fixture
def lists_db(monkeypatch):
    """A fresh database with the seeded lists, so an admin can add a grant status."""
    import list_admin
    import server
    import webdb
    path = os.path.join(tempfile.mkdtemp(prefix="crm_flaggate_"), "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    webdb.ensure_schema()
    list_admin._invalidate()
    list_admin.seed(server.ENUMS)
    yield list_admin
    list_admin._invalidate()


def test_a_status_an_admin_adds_to_the_committed_bucket_gets_flags(lists_db):
    """The old gate was the literal pair ("Approved", "Signed"): a committed status added in
    Settings → Lists got no flags and no rating. The gate is now grant_funnel.bucket()."""
    import compliance
    import grant_budget_flags
    import grant_renewals
    g = _g(status="Funded", mou_link="", end_date="2026-12-31", grant_code="EXF-NEW")
    ctx = {"by_grant": {}, "by_acct": {}, "today": TODAY, "acct_id": {}}
    assert compliance.flags(g, [], ctx) == []                       # not a status yet: out
    lists_db.save_option("owner@example.org", "grant_status", "Funded",
                         funnel_bucket="committed", probability=100)
    assert grant_funnel.bucket("Funded") == "committed"
    bf = grant_budget_flags.flags(g, grant_funnel.grant_phase("Funded"), 0.0, {"EXF-ORG"}, {})
    fl = compliance.flags(g, bf, dict(ctx, renewed=set()))
    assert {f["label"] for f in fl} >= {"No MoU", "No budget", "Renewal not started"}
    assert compliance.health(g, fl) == "red"
    assert grant_renewals.needs_renewal(g, set(), __import__("datetime").date(2026, 9, 22))


def test_the_legacy_awarded_label_is_committed_so_it_is_flagged():
    """Intended change: grant_funnel has always mapped the legacy "Awarded" to committed (Giving
    counts its money), but the hand-kept pair left it unflagged. No live grant carried it on
    21 Dec 2026, which is why the parity set leaves it out."""
    import compliance
    g = _g(status="Awarded", mou_link="")
    assert [f["label"] for f in compliance.flags(g, [], _ctx())] == ["No MoU"]


# --- counts(): the Issues rule, against the JavaScript it was ported from ---------------------

def _rows():
    """Grants as Giving holds them: every fixture grant's flags, plus the awkward cases."""
    from flag_parity_expected import EXPECTED as exp
    rows = []
    for g, _ in F.CASES:
        rows.append({"grant_id": g["grant_id"], "account": g["account"],
                     "account_id": F.ACCT_ID.get(g["account"], ""),
                     "flags": exp[f"full/{g['grant_id']}"]["flags"]})
    concern = {"family": "concern", "severity": "amber", "rank": 2, "label": "Giving down", "detail": "x"}
    rows += [
        {"grant_id": "X1", "account": "Acme Trust", "flags": [concern, concern]},   # no account_id
        {"grant_id": "X2", "account": "Acme Trust", "account_id": "", "flags": [concern]},
        {"grant_id": "X3", "flags": [concern,                                         # no account at all
                                     {"family": "reporting", "rank": 2, "label": "UC OVERDUE"},
                                     {"family": "reporting", "rank": 3},              # no label
                                     {"family": "docs", "rank": 2, "label": "No MoU"},
                                     {"family": "budget", "label": "no rank"},        # rank missing
                                     {"family": "budget", "rank": 1, "label": "info"},
                                     {"family": "reporting", "rank": 2, "label": "Q overdue",
                                      "detail": "Due 2026-01-01 (account-level — not tied to a grant)."},
                                     {"family": "reporting", "rank": 2, "label": "Q overdue",
                                      "detail": "Due 2026-01-01 (account-level — not tied to a grant)."}]},
        {"grant_id": "X4", "flags": []},
        {"grant_id": "X5"},
    ]
    return rows


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_counts_match_the_issues_js_rule():
    rows = _rows()
    js = ((Path(__file__).resolve().parent.parent / "apps_script" / "modules" / "issues.js").read_text()
          + f"\nvar b=_issueBuckets({json.dumps(rows)});"
          "process.stdout.write(JSON.stringify({docs:b.docs.length,overdue:b.overdue.length,"
          "other:b.other.length,keys:Object.keys(b).map(function(k){return b[k].map(function(e){"
          "return k+':'+(e.g.grant_id||'')+':'+(e.f.label||'');});})}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    out = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    want = json.loads(out.stdout)
    got = E.buckets(rows)
    assert E.counts(rows) == {"docs": want["docs"], "overdue": want["overdue"], "other": want["other"]}
    assert [[f"{k}:{g.get('grant_id') or ''}:{f.get('label') or ''}" for g, f in got[k]]
            for k in E.ISSUE_KEYS] == want["keys"]
    assert all(want[k] for k in ("docs", "overdue", "other"))       # every bucket exercised


def test_counts_take_engine_results_and_skip_what_did_not_fire():
    res = E.run(_g(mou_link="", reporting_frequency="Quarterly"),
                _ctx(by_grant={"G1": [{"deadline": "2026-06-30", "report_type": "UC"}]}))
    assert {r["state"] for r in res} == {"fired", "clear"}
    # REP-NODATES is info and never fires here (a row exists); DOC-MOU and REP-OVERDUE count.
    assert E.counts([{"account_id": "ACC-EXAMPLE", "flags": res}]) == {"docs": 1, "overdue": 1, "other": 0}
