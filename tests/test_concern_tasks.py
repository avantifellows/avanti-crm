"""concern_tasks.py: an account summary's concern as a task the team can close.

What must not break: a live concern shows on Tasks and Giving; marking it done hides it on BOTH,
records who closed what, and resolves the flagged item on the summary card; tonight's rewrite
resting on the same messages stays hidden, while a newer message brings it back; and the bulk
"Mark done" routes a concern to its own close (not to the account_tasks writer)."""
import json
from datetime import date, timedelta

import compliance
import concern_tasks
import server
import summaries
import webdb

TODAY = date.today().isoformat()
YESTERDAY = (date.today() - timedelta(days=1)).isoformat()
TOMORROW = (date.today() + timedelta(days=1)).isoformat()


def _set_concerns(*rows, item="N1"):
    """Write each account's summary with one open item, flagged at `lvl` ('none' = unflagged)."""
    with webdb._conn() as c:
        for aid, lvl, as_of in rows:
            it = {"id": item, "text": "Donor asked for a PPT for the BCCI award.", "since": as_of,
                  "last_seen": as_of, "cite": []}
            if lvl != "none":
                it["flag"] = {"kind": "promise_overdue", "about": "gifts", "level": lvl,
                              "headline": "BCCI award needs documents"}
            body = {"standing": {"text": "x", "cite": []}, "open_items": [it], "resolved": []}
            c.execute("INSERT INTO summaries (kind, entity_id, body, generated_at) VALUES ('account',?,?,?) "
                      "ON CONFLICT(kind, entity_id) DO UPDATE SET body=excluded.body",
                      (aid, json.dumps(body), TODAY))
    webdb.rows_cache_clear()


def _concern_tasks(user, aid="ACC-ACMECAP"):
    return [t for t in server.getTodos(user)["items"]
            if t["store"] == "concern" and t["account_id"] == aid]


def test_is_resolved_compares_the_verdict_date_to_the_close():
    assert concern_tasks.is_resolved({"as_of": YESTERDAY}, TODAY)
    assert concern_tasks.is_resolved({"as_of": TODAY}, TODAY)
    assert not concern_tasks.is_resolved({"as_of": TOMORROW}, TODAY)
    assert concern_tasks.is_resolved({"as_of": ""}, TODAY)          # rests on nothing dated
    assert not concern_tasks.is_resolved({"as_of": YESTERDAY}, "")  # never closed


def test_live_concern_is_a_task_and_done_hides_it_everywhere(crm_full):
    _set_concerns(("ACC-ACMECAP", "amber", YESTERDAY), ("ACC-OTHER", "none", YESTERDAY))
    got = _concern_tasks(crm_full.user)
    assert len(got) == 1 and got[0]["task_id"] == "CONCERN-ACC-ACMECAP"
    assert "BCCI" in got[0]["text"] and got[0]["source"] == "concern"
    assert "ACC-ACMECAP" in compliance.health_context()["concern"]

    assert server.RPC["resolveConcern"](crm_full.user, "CONCERN-ACC-ACMECAP")["ok"]
    webdb.rows_cache_clear()
    assert _concern_tasks(crm_full.user) == []
    assert "ACC-ACMECAP" not in compliance.health_context()["concern"]
    rec = webdb.rows("concern_resolutions")[-1]
    assert rec["account_id"] == "ACC-ACMECAP" and rec["headline"] == "BCCI award needs documents"
    assert rec["resolved_by"] == crm_full.user and rec["as_of"] == YESTERDAY
    card = summaries.getSummary(crm_full.user, "account", "ACC-ACMECAP")["body"]
    assert card["resolved"][0]["id"] == "N1" and card["concern"]["level"] == "none"

    # Closing it twice is an error the UI toasts, not a second row.
    n = len(webdb.rows("concern_resolutions"))
    assert "error" in concern_tasks.resolveConcern(crm_full.user, "CONCERN-ACC-ACMECAP")
    assert len(webdb.rows("concern_resolutions")) == n


def test_same_messages_stay_closed_but_a_newer_message_reopens(crm_full):
    _set_concerns(("ACC-ACMECAP", "amber", YESTERDAY))
    concern_tasks.resolveConcern(crm_full.user, "CONCERN-ACC-ACMECAP")
    _set_concerns(("ACC-ACMECAP", "amber", YESTERDAY))      # tonight's re-read, same evidence
    assert _concern_tasks(crm_full.user) == []
    _set_concerns(("ACC-ACMECAP", "red", TOMORROW), item="N2")   # a later message re-raises it
    assert [t["level"] for t in _concern_tasks(crm_full.user)] == ["red"]


def test_bulk_done_routes_a_concern_to_its_own_close(crm_full, monkeypatch):
    _set_concerns(("ACC-ACMECAP", "amber", YESTERDAY))
    called = []
    monkeypatch.setattr(server, "setAccountTaskStatus", lambda *a: called.append(a))
    server.bulkTaskAction(crm_full.user, "done", [{"store": "concern", "id": "CONCERN-ACC-ACMECAP"}])
    webdb.rows_cache_clear()
    assert called == [] and _concern_tasks(crm_full.user) == []


def test_not_a_concern_needs_a_note_keeps_it_and_undo_brings_it_back(crm_full):
    """Dismissing the AI concern (grant page redesign cleanup, Dec 2026): a note is required, it is
    stored like a Don't flag (flag_suppressions, whole account), it hides the concern everywhere,
    and lifting it brings the concern back. The old note-less dismiss_concern is refused."""
    import pytest

    import flag_suppressions
    import grant_view
    from apierrors import UserError
    user, aid = crm_full.user, "ACC-EXAMPLE"
    _set_concerns((aid, "amber", YESTERDAY))
    assert _concern_tasks(user, aid)

    with pytest.raises(UserError):
        server.RPC["dismissConcern"](user, aid, "   ")
    with pytest.raises(UserError):
        server.RPC["setSummaryOverride"](user, "account", aid, "dismiss_concern", "", "2099-01-01", "")
    assert _concern_tasks(user, aid) and not flag_suppressions.account_rows(aid)

    r = server.RPC["dismissConcern"](user, aid, "Spoke to them; the documents went on Monday")
    webdb.rows_cache_clear()
    s = r["suppression"]
    assert s["grant_id"] == "" and s["account_id"] == aid and s["flag_code"] == "CONCERN"
    assert s["until"] == (date.today() + timedelta(days=concern_tasks.DISMISS_DAYS)).isoformat()
    assert _concern_tasks(user, aid) == []
    assert aid not in compliance.health_context()["concern"]
    card = summaries.getSummary(user, "account", aid)["body"]["concern"]
    assert card["dismissed_until"] == s["until"]
    assert card["dismissed"]["note"].startswith("Spoke to them") and card["dismissed"]["id"] == s["suppression_id"]
    assert card["dismissed"]["by_name"] == grant_view.name_for(user) and "@" not in card["dismissed"]["by_name"]
    off = [o for o in grant_view.getAccountIssues(user, aid)["switched_off"] if o["source"] == "account"]
    assert len(off) == 1 and off[0]["code"] == "CONCERN" and off[0]["id"] == s["suppression_id"]

    flag_suppressions.liftSuppression(user, s["suppression_id"], "They wrote again")
    webdb.rows_cache_clear()
    assert _concern_tasks(user, aid)
    assert not flag_suppressions.account_rows(aid)
    assert "dismissed_until" not in summaries.getSummary(user, "account", aid)["body"].get("concern", {})
    lifted = webdb.one("flag_suppressions", "suppression_id", s["suppression_id"])
    assert lifted["lifted_by"] == user and lifted["lift_note"] == "They wrote again"
