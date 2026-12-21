"""Switching a grant flag off (flag_suppressions.py): Don't flag, Not needed, admin defaults.

The rules held here (docs/FLAGS.md, "Two rules for every flag"):
  - no switch-off without a note, and the refusal is a real error, never an HTTP 200;
  - lifting keeps the row and its note;
  - a switched-off flag leaves the Issues counts and the health rating together;
  - a default by kind of grant applies to every grant of that kind, and a grant's own switch-off
    wins over it;
  - with no rows the engine's output is untouched (the parity test covers the adapters);
  - editors switch flags off, only admins set defaults.
Fake data only: Example Foundation, Acme Trust, EXF-ORG.
"""
from __future__ import annotations

import asyncio
import json

import pytest

import compliance
import flag_engine
import flag_suppressions as fs
import grant_budget_flags
import grant_funnel
from apierrors import Forbidden, UserError
from tests.conftest import USER

EDITOR = "ravi@avantifellows.org"     # conftest's non-admin editor


def _seed(webdb):
    """Two committed grants with no MoU and no budget document: one AF India foundation grant,
    one AF USA grant (crm_full's GR-1 is AF USA too, on Example Foundation)."""
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-ACME", "account_name": "Acme Trust", "type": "Foundation",
                              "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-EXF", "grant_code": "EXF-ORG", "account": "Example Foundation",
                            "grant_name": "Example Labs", "status": "Signed", "entity": "AF India",
                            "grant_type": "Foundation", "currency": "INR", "fy27_amount": "1000000",
                            "created_by": "t", "created_at": now})
    webdb.insert("grants", {"grant_id": "GR-US", "grant_code": "USA-ACM", "account": "Acme Trust",
                            "grant_name": "Acme 2026", "status": "Approved", "entity": "AF USA",
                            "grant_type": "Foundation", "currency": "USD", "fy26_amount": "50000",
                            "created_by": "t", "created_at": now})


def _g(webdb, gid):
    return webdb.one("grants", "grant_id", gid)


def _rate(g):
    """What Giving shows for one grant: the budget flags, the flags, health and the counts, all
    through the same adapters the page uses, with a context built the way the page builds it."""
    ctx = compliance.health_context()
    bf = grant_budget_flags.flags(g, grant_funnel.grant_phase(g.get("status")), 1000000.0, set(), {})
    fl = compliance.flags(g, bf, ctx)
    return {"labels": [f["label"] for f in fl], "health": compliance.health(g, fl),
            "counts": flag_engine.counts([{"account_id": "ACC-EXAMPLE", "flags": fl}]),
            "budget": [b["label"] for b in bf], "ctx": ctx}


def _rpc(method, args, user=USER):
    import server
    r = asyncio.run(server.run_rpc(method, args, user))
    if isinstance(r, dict):
        return 200, r
    return r.status_code, json.loads(r.body)


# --- a note is required --------------------------------------------------------------------

@pytest.mark.parametrize("note", ["", "   ", None])
def test_a_switch_off_without_a_note_is_refused(crm_full, note):
    import webdb
    _seed(webdb)
    with pytest.raises(UserError, match="note is required"):
        fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", note)
    with pytest.raises(UserError, match="note is required"):
        fs.setNotNeeded(USER, "GR-EXF", "DOC-MOU", "", note)
    with pytest.raises(UserError, match="note is required"):
        fs.setFlagDefault(USER, "AF USA", "DOC-MOU", note)
    sid = fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "Agreement is a board letter")["suppression"]["suppression_id"]
    with pytest.raises(UserError, match="note is required"):
        fs.liftSuppression(USER, sid, note)
    assert not webdb.one("flag_suppressions", "suppression_id", sid)["lifted_at"], "a refused lift wrote nothing"
    assert len(webdb.rows("flag_suppressions")) == 1


def test_the_refusal_is_an_http_error_not_a_200(crm_full):
    import webdb
    _seed(webdb)
    status, body = _rpc("dontFlag", ["GR-EXF", "DOC-MOU", "", ""])
    assert status == 400 and "note is required" in body["error"]
    status, body = _rpc("setFlagDefault", ["AF USA", "DOC-MOU", " "])
    assert status == 400
    assert not webdb.rows("flag_suppressions") and not webdb.rows("flag_defaults")
    status, body = _rpc("dontFlag", ["GR-EXF", "DOC-MOU", "", "Signed letter in the folder"])
    assert status == 200 and body["result"]["ok"]


def test_bad_codes_and_grants_are_refused(crm_full):
    import webdb
    _seed(webdb)
    with pytest.raises(UserError, match="no flag"):
        fs.dontFlag(USER, "GR-EXF", "NOT-A-FLAG", "", "why")
    with pytest.raises(UserError, match="can't be switched off"):
        fs.dontFlag(USER, "GR-EXF", "REP-OVERDUE", "", "why")       # cancel the report instead
    with pytest.raises(UserError, match="not found"):
        fs.dontFlag(USER, "GR-NOPE", "DOC-MOU", "", "why")
    with pytest.raises(UserError, match="date"):
        fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "why", until="soon")
    with pytest.raises(UserError, match="Unknown entity"):
        fs.setFlagDefault(USER, "AF Mars", "DOC-MOU", "why")
    with pytest.raises(UserError, match="Name the kind"):
        fs.setFlagDefault(USER, "", "DOC-MOU", "why")


# --- permissions ---------------------------------------------------------------------------

def test_viewers_cannot_switch_flags_off(crm_full, monkeypatch):
    import server
    import webdb
    _seed(webdb)
    sid = fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "Board letter stands in")["suppression"]["suppression_id"]
    monkeypatch.setattr(server, "_is_editor", lambda u: False)
    with pytest.raises(Forbidden):
        fs.dontFlag("viewer@example.org", "GR-EXF", "DOC-BUDGET", "", "why")
    with pytest.raises(Forbidden):
        fs.setNotNeeded("viewer@example.org", "GR-EXF", "DOC-BUDGET", "", "why")
    with pytest.raises(Forbidden):
        fs.liftSuppression("viewer@example.org", sid, "why")


def test_the_rpc_gate_refuses_a_viewer_with_403(crm_full):
    import webdb
    _seed(webdb)
    webdb.insert("team", {"initials": "VW", "name": "Vee Viewer", "email": "viewer@example.org",
                          "role": "viewer", "active": "1"})
    status, _ = _rpc("dontFlag", ["GR-EXF", "DOC-MOU", "", "why"], user="viewer@example.org")
    assert status == 403
    assert not webdb.rows("flag_suppressions")


def test_only_an_admin_sets_or_lifts_a_default(crm_full):
    import webdb
    _seed(webdb)
    with pytest.raises(Forbidden):
        fs.setFlagDefault(EDITOR, "AF USA", "DOC-MOU", "Signed in the US")
    status, body = _rpc("setFlagDefault", ["AF USA", "DOC-MOU", "Signed in the US"], user=EDITOR)
    assert status == 403
    did = fs.setFlagDefault(USER, "AF USA", "DOC-MOU", "Signed in the US")["default"]["default_id"]
    with pytest.raises(Forbidden):
        fs.liftSuppression(EDITOR, did, "back on")
    # ...while an editor may switch a flag off on one grant.
    assert fs.dontFlag(EDITOR, "GR-EXF", "DOC-MOU", "", "Board letter stands in")["ok"]


# --- history and the change log --------------------------------------------------------------

def test_lifting_keeps_history_and_the_flag_comes_back(crm_full):
    import webdb
    _seed(webdb)
    g = _g(webdb, "GR-EXF")
    assert "No MoU" in _rate(g)["labels"]
    sid = fs.setNotNeeded(USER, "GR-EXF", "DOC-MOU", "", "Board letter stands in")["suppression"]["suppression_id"]
    assert "No MoU" not in _rate(g)["labels"]

    fs.liftSuppression(EDITOR, sid, "The funder now wants a signed MoU")
    row = webdb.one("flag_suppressions", "suppression_id", sid)
    assert row["note"] == "Board letter stands in", "the old note stays"
    assert row["lifted_by"] == EDITOR and row["lifted_at"] and row["lift_note"] == "The funder now wants a signed MoU"
    assert "No MoU" in _rate(g)["labels"], "lifted: the flag fires again"
    with pytest.raises(UserError, match="already turned back on"):
        fs.liftSuppression(USER, sid, "again")

    log = webdb.rows("changelog", "row_id=?", (sid,))
    assert {r["action"] for r in log} == {"create", "lift"}
    assert any(r["field"] == "note" and r["new"] == "Board letter stands in" for r in log)
    assert [h["suppression_id"] for h in fs.history("GR-EXF")] == [sid]


def test_a_second_note_replaces_the_first_without_losing_it(crm_full):
    import webdb
    _seed(webdb)
    first = fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "first reason")["suppression"]["suppression_id"]
    r = fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "better reason")
    assert r["replaced"] == [first]
    old = webdb.one("flag_suppressions", "suppression_id", first)
    assert old["lifted_at"] and old["lift_note"] == "Replaced" and old["note"] == "first reason"
    live = [h for h in fs.history("GR-EXF") if not h["lifted_at"]]
    assert [h["note"] for h in live] == ["better reason"]
    assert len(fs.history("GR-EXF")) == 2


def test_a_switch_off_past_its_until_date_no_longer_applies(crm_full):
    import webdb
    _seed(webdb)
    g = _g(webdb, "GR-EXF")
    fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "Chasing the funder", until="2020-01-31")
    assert "No MoU" in _rate(g)["labels"]


# --- the count and the rating move together --------------------------------------------------

def test_a_switched_off_flag_leaves_the_counts_and_the_rating_together(crm_full):
    import webdb
    _seed(webdb)
    g = _g(webdb, "GR-EXF")
    before = _rate(g)
    assert {"No MoU", "No budget doc", "No budget"} <= set(before["labels"])
    assert before["health"] == "red"                        # docs + budget: two families at once
    assert before["counts"]["docs"] == 2 and before["counts"]["other"] >= 1

    fs.dontFlag(USER, "GR-EXF", "BUD-NONE", "", "Budgeted under the umbrella grant EXF-ORG")
    mid = _rate(g)
    assert "No budget" not in mid["labels"] and "No budget" not in mid["budget"]
    assert mid["counts"]["other"] == before["counts"]["other"] - 1
    assert mid["health"] == "amber", "one family left: the rating drops with the count"

    fs.setNotNeeded(USER, "GR-EXF", "DOC-MOU", "mou_link", "Board letter stands in")
    fs.setNotNeeded(USER, "GR-EXF", "DOC-BUDGET", "", "Budget is in the proposal")
    after = _rate(g)
    assert after["counts"] == {"docs": 0, "overdue": 0, "other": mid["counts"]["other"]}
    assert after["health"] == "ok", after["labels"]     # what is left is info only (rank 1)
    assert "No MoU" not in after["labels"] and "No budget doc" not in after["labels"]

    # The engine keeps the switched-off results, with what the page needs to draw the grey line.
    res = flag_engine.run(g, dict(after["ctx"], budget_codes=set(), committed={},
                                  funds_of=lambda _g: 1000000.0))
    off = {r["code"]: r["switched_off"] for r in res if r.get("switched_off")}
    assert set(off) == {"DOC-MOU", "DOC-BUDGET", "BUD-NONE"}
    assert off["DOC-MOU"]["kind"] == "not_needed" and off["DOC-MOU"]["note"] == "Board letter stands in"
    assert off["DOC-MOU"]["by"] == USER and off["DOC-MOU"]["at"] and off["DOC-MOU"]["source"] == "grant"
    assert off["BUD-NONE"]["kind"] == "dont_flag"
    assert all(r["state"] == "fired" for r in res if r.get("switched_off")), "still fired, only switched off"
    assert not any(r.get("switched_off") for r in flag_engine.fired_only(res))


def test_an_item_narrows_the_switch_off(crm_full):
    import webdb
    _seed(webdb)
    g = _g(webdb, "GR-EXF")
    fs.setNotNeeded(USER, "GR-EXF", "DOC-MOU", "budget_link", "wrong item on purpose")
    assert "No MoU" in _rate(g)["labels"], "an item that is not the result's item covers nothing"


# --- defaults by kind of grant ---------------------------------------------------------------

def test_a_default_by_kind_applies_to_matching_grants_only(crm_full):
    import webdb
    _seed(webdb)
    us, india = _g(webdb, "GR-US"), _g(webdb, "GR-EXF")
    assert "No MoU" in _rate(us)["labels"]
    r = fs.setFlagDefault(USER, "AF USA", "DOC-MOU", "Signed in the US; the MoU lives with AF USA")
    assert r["kind_label"] == "AF USA"
    assert "No MoU" not in _rate(us)["labels"]
    assert "No MoU" in _rate(india)["labels"], "an AF India grant is not that kind"

    res = flag_engine.run(us, compliance.health_context())
    off = next(x["switched_off"] for x in res if x["code"] == "DOC-MOU")
    assert off["source"] == "default" and off["default_for"] == "AF USA"
    assert off["note"].startswith("Signed in the US") and off["by"] == USER


def test_a_default_by_entity_and_donor_type(crm_full):
    import webdb
    _seed(webdb)
    fs.setFlagDefault(USER, "AF India|foundation", "DOC-BUDGET", "Foundations send the budget in the proposal")
    assert "No budget doc" not in _rate(_g(webdb, "GR-EXF"))["labels"]
    assert "No budget doc" in _rate(_g(webdb, "GR-US"))["labels"]
    assert fs.defaults()[0]["donor_type"] == "Foundation", "stored in the form's own spelling"


def test_a_grant_switch_off_wins_over_the_default(crm_full):
    import webdb
    _seed(webdb)
    fs.setFlagDefault(USER, "AF USA", "DOC-MOU", "Signed in the US")
    fs.dontFlag(USER, "GR-US", "DOC-MOU", "", "This one is signed in India")
    res = flag_engine.run(_g(webdb, "GR-US"), compliance.health_context())
    off = next(x["switched_off"] for x in res if x["code"] == "DOC-MOU")
    assert off["source"] == "grant" and off["note"] == "This one is signed in India"


def test_a_lifted_default_stops_applying(crm_full):
    import webdb
    _seed(webdb)
    did = fs.setFlagDefault(USER, "AF USA", "DOC-MOU", "Signed in the US")["default"]["default_id"]
    fs.liftSuppression(USER, did, "US grants now send MoUs")
    assert "No MoU" in _rate(_g(webdb, "GR-US"))["labels"]
    assert webdb.one("flag_defaults", "default_id", did)["note"] == "Signed in the US"
    assert fs.defaults() == [] and len(fs.defaults(include_lifted=True)) == 1


# --- zero rows changes nothing -----------------------------------------------------------------

def test_no_rows_means_no_change(crm_full):
    import webdb
    _seed(webdb)
    assert fs.snapshot() == {}
    g = _g(webdb, "GR-EXF")
    ctx = compliance.health_context()
    assert ctx["suppress"] == {}
    plain = flag_engine.run(g, {k: v for k, v in ctx.items() if k != "suppress"})
    assert flag_engine.run(g, ctx) == plain
    res = list(plain)
    assert fs.apply(res, g, {}) is res


def test_only_lifted_rows_also_mean_no_change(crm_full):
    import webdb
    _seed(webdb)
    sid = fs.dontFlag(USER, "GR-EXF", "DOC-MOU", "", "temporary")["suppression"]["suppression_id"]
    fs.liftSuppression(USER, sid, "done")
    assert fs.snapshot() == {}


def test_tables_are_created_on_write_and_migrations_are_idempotent(crm_full):
    import webdb
    _seed(webdb)
    assert not webdb.has_table("flag_suppressions"), "a read never creates the tables"
    _rate(_g(webdb, "GR-EXF"))
    assert not webdb.has_table("flag_suppressions")
    fs.ensure_tables()
    fs.ensure_tables()
    with webdb._conn() as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(flag_suppressions)")]
        types = {r[2] for r in c.execute("PRAGMA table_info(flag_suppressions)")}
    assert tuple(cols) == fs.S_COLS and types == {"TEXT"}
