"""summaries.py: scope, the reply rules (citations, scrubbing, unsupported numbers), the
open-item carry-over seeded from the old brief, human overrides, compare-and-swap, history,
the changelog diet, failure handling and the nightly switch."""
import json

import pandas as pd
import pytest

import llm_utils
import summaries
import webdb

TODAY = "2026-11-23"


def _events(tmp_path, rows):
    pd.DataFrame(rows, columns=["event_id", "account_id", "ts", "source", "channel", "author",
                                "content", "ref_id", "mailbox"]).to_parquet(tmp_path / "account_events.parquet")


def _ev(eid, ts, text, aid="ACC-EXAMPLE"):
    return {"event_id": eid, "account_id": aid, "ts": ts, "source": "discord", "channel": "acme",
            "author": "Ravi", "content": text, "ref_id": "", "mailbox": ""}


@pytest.fixture
def world(crm_full, tmp_path, monkeypatch):
    _events(tmp_path, [_ev("e1", "2026-11-10 09:00", "Steven asked for the Q2 utilisation certificate."),
                       _ev("e2", "2026-11-18 09:00", "Acme board meets on 5 Dec to decide the FY28 renewal.")])
    monkeypatch.delenv("AVANTI_FAKE_LLM", raising=False)
    calls = []

    def fake(kind_reply):
        def _complete(system, user, **kw):
            calls.append({"system": system, "user": user, **kw})
            for marker, reply in kind_reply.items():
                if marker in system:
                    return json.dumps(reply(user) if callable(reply) else reply)
            raise AssertionError("unexpected prompt")
        monkeypatch.setattr(llm_utils, "gemini_complete", _complete)
    return {"tmp": tmp_path, "calls": calls, "fake": fake}


ACCOUNT_REPLY = {
    "standing": {"text": "Renewal decision at the 5 Dec board meeting (18 Nov); call +91 90000 43210.",
                 "cite": ["msg2", "msg9"]},
    "prior_items": [],
    "new_items": [{"text": "Q2 utilisation certificate requested by Steven", "since": "2026-11-10",
                   "last_seen": "2026-11-10", "cite": ["msg1"]}],
    "next_moves": ["Send the Q2 UC before 5 Dec"],
    "key_dates": [{"date": "2026-12-05", "what": "Acme board decides FY28 renewal"},
                  {"date": "2026-01-01", "what": "past date, dropped"}],
    "about": {"text": "Funds 4,000,000 students a year.", "cite": ["doc"]},
    "sensitivities": [{"text": "Uncited sensitivity", "cite": []}],
    "provenance": [],
    "concern": {"level": "amber", "headline": "Renewal undecided", "why": "", "evidence": []},
}


def _run(**kw):
    return summaries.run(today=TODAY, **kw)


def test_scope_takes_the_committed_funder_and_its_grant(world):
    d = summaries.Data(TODAY)
    assert summaries.scope_accounts(d) == ["ACC-EXAMPLE"]
    assert summaries.scope_grants(d) == ["GR-1"]


def test_account_reply_rules(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    st = _run(only={"account": ["ACC-EXAMPLE"]})
    assert st["ok"] == 1 and st["failed"] == 0
    b = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    assert b["standing"]["cite"] == ["E:e2"]                       # unknown reference dropped
    assert "43210" not in b["standing"]["text"] and "[phone removed]" in b["standing"]["text"]
    assert [i["text"] for i in b["open_items"]] == ["Q2 utilisation certificate requested by Steven"]
    assert b["open_items"][0]["cite"] == ["E:e1"]
    assert [k["date"] for k in b["key_dates"]] == ["2026-12-05"]   # past date filtered by code
    assert b["sensitivities"] == []                                # uncited prose dropped
    assert b["concern"]["level"] == "none"                         # a colour with no evidence is not one
    assert "4000000" in b["_checks"]["unsupported_numbers"]        # a number the input never had


def test_unchanged_inputs_are_not_regenerated_and_new_activity_is(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    n = len(world["calls"])
    d = summaries.Data(TODAY)
    ctx = summaries._account_ctx(d, "ACC-EXAMPLE")
    assert summaries._due(d, "account", "ACC-EXAMPLE", ctx["fp"], ctx["max_age"]) == ""
    _events(world["tmp"], [_ev("e1", "2026-11-10 09:00", "x"), _ev("e2", "2026-11-18 09:00", "y"),
                           _ev("e3", "2026-11-22 09:00", "Steven: UC received, thanks.")])
    d = summaries.Data(TODAY)
    ctx = summaries._account_ctx(d, "ACC-EXAMPLE")
    assert summaries._due(d, "account", "ACC-EXAMPLE", ctx["fp"], ctx["max_age"]) == "inputs changed"
    assert len(world["calls"]) == n


def test_open_items_carry_over_from_the_old_brief_and_resolve_with_a_changelog_row(world):
    with webdb._conn() as c:
        c.execute("CREATE TABLE account_briefs (account_id TEXT, brief TEXT)")
        c.execute("INSERT INTO account_briefs VALUES (?,?)", ("ACC-EXAMPLE", json.dumps(
            {"needs_attention": [{"id": "N4", "text": "Centre visit owed", "since": "2026-10-01",
                                  "last_seen": "2026-10-01"}], "resolved": []})))
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY, "new_items": [],
                                           "prior_items": [{"id": "N4", "status": "no_news"}]}})
    _run(only={"account": ["ACC-EXAMPLE"]})
    b = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    assert [i["id"] for i in b["open_items"]] == ["N4"]            # nothing lost at cutover
    assert "Centre visit owed" in world["calls"][-1]["user"]
    assert not webdb.rows("changelog", "action = 'summary'")         # first summary = baseline
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY, "new_items": [], "prior_items": [
        {"id": "N4", "status": "resolved", "resolved_on": "2026-11-18", "how": "visit held 18 Nov"}]}})
    _run(only={"account": ["ACC-EXAMPLE"]})
    b = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    assert b["open_items"] == [] and b["resolved"][0]["id"] == "N4"
    rows = webdb.rows("changelog", "action = 'summary'")
    assert [(r["field"], r["source"]) for r in rows] == [("open item resolved", "ai")]
    assert len(webdb.rows("summary_history", "entity_id = 'ACC-EXAMPLE'")) == 2


def test_a_person_resolving_an_item_beats_the_ai():
    red = {"level": "red", "kind": "money_at_risk", "about": "GR-1", "headline": "Tranche cut"}
    amber = {"level": "amber", "kind": "promise_overdue", "about": "GR-1", "headline": "UC late"}
    body = {"open_items": [{"id": "N1", "text": "a", "flag": red}, {"id": "N2", "text": "b"},
                           {"id": "N3", "text": "c", "flag": amber}], "resolved": []}
    ov = {"items": {"N1": {"status": "resolved", "by": "AS", "at": "2026-11-20"},
                    "N2": {"status": "dismissed", "until": "2026-12-31"}},
          "concern": {"dismissed_until": "2026-12-01"}}
    out = summaries.apply_overrides(body, ov, TODAY)
    assert [i["id"] for i in out["open_items"]] == ["N3"] and [d["id"] for d in out["dismissed"]] == ["N2"]
    assert out["resolved"][0]["how"] == "marked resolved by AS"
    # the red item went with its resolution; the concern falls to the amber one still open
    assert (out["concern"]["level"], out["concern"]["item"]) == ("amber", "N3")
    assert out["concern"]["dismissed_until"] == "2026-12-01"


def test_a_newer_write_wins_the_race(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    d = summaries.Data(TODAY)
    with webdb._conn() as c:   # a background refresh lands while this call is running
        c.execute("UPDATE summaries SET generated_at='2099-01-01' WHERE entity_id='ACC-EXAMPLE'")
    assert summaries.generate(d, "account", "ACC-EXAMPLE") == "raced"


def test_a_failed_call_keeps_the_previous_summary_and_is_loud(world, monkeypatch):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    before = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    monkeypatch.setattr(llm_utils, "gemini_complete", lambda *a, **k: (_ for _ in ()).throw(TimeoutError("slow")))
    with pytest.raises(RuntimeError, match="1 of 1 summary calls failed"):
        _run(only={"account": ["ACC-EXAMPLE"]})
    after = summaries.getSummary("t", "account", "ACC-EXAMPLE")
    assert after["body"] == before and "TimeoutError" in after["last_error"]


def test_grant_read_is_one_call_per_account_and_items_land_on_their_grant(world):
    webdb.insert("grants", {"grant_id": "GR-2", "account": "Example Foundation", "grant_name": "FY28",
                            "status": "Signed", "currency": "USD", "entity": "AF USA"})
    world["fake"]({"CFO": {"items": [
        {"grant_id": "GR-1", "text": "Q2 UC requested", "date": "2026-11-10", "cite": ["msg1"]},
        {"grant_id": "account", "text": "Board decides renewal 5 Dec", "date": "2026-11-18", "cite": ["msg2"]},
        {"grant_id": "GR-1", "text": "Uncited", "cite": []}]}})
    st = _run(only={"grant": ["GR-1", "GR-2"]})
    assert st["calls"] == 1
    g1 = summaries.getSummary("t", "grant", "GR-1")["body"]["compliance_read"]
    g2 = summaries.getSummary("t", "grant", "GR-2")["body"]["compliance_read"]
    assert [x["text"] for x in g1] == ["Q2 UC requested", "Board decides renewal 5 Dec"]
    assert [x["text"] for x in g2] == ["Board decides renewal 5 Dec"]


def test_contact_summary_and_pro_only_for_live_active_accounts(world):
    world["fake"]({"briefing note on one person": {"who": {"text": "Programme officer at Acme.",
                                                          "cite": ["profile"]},
                                                  "connection": {"text": "Met the owner in NY.", "cite": []},
                                                  "talking_points": []},
                   "funder relationship": ACCOUNT_REPLY})
    _run(only={"contact": ["C-1"], "account": ["ACC-EXAMPLE"]})
    b = summaries.getSummary("t", "contact", "C-1")["body"]
    assert b["who"]["text"] == "Programme officer at Acme." and b["connection"]["text"] == ""
    models = {c["system"][:20]: c["model"] for c in world["calls"]}
    assert summaries.PRO in models.values() and summaries.FLASH in models.values()


def test_nightly_waits_for_the_switch(world):
    assert "skipped" in _run(nightly=True)
    webdb.config_set(summaries.NIGHTLY_FLAG, "1")
    world["fake"]({"funder relationship": ACCOUNT_REPLY, "CFO": {"items": []},
                   "briefing note on one person": {"who": {}, "connection": {}, "talking_points": []}})
    st = _run(nightly=True)
    assert st["failed"] == 0 and st["calls"] >= 2


def test_inline_references_count_and_leave_the_text():
    refs = {"msg1": "E:e1", "msg2": "E:e2", "doc": "kb"}
    t = summaries._txt({"text": "Board decides on 5 Dec (msg2, msg1). Funds girls [doc].", "cite": []}, refs)
    assert t == {"text": "Board decides on 5 Dec. Funds girls.", "cite": ["E:e2", "E:e1", "kb"]}
    assert summaries._txt({"text": "No source here.", "cite": ["msg7"]}, refs)["text"] == ""


def test_open_items_past_ten_are_kept_not_dropped():
    prior = {"open_items": [{"id": f"N{i}", "text": f"item number {i} about topic {i * 7}", "since": "2026-11-01",
                             "last_seen": "2026-11-01"} for i in range(1, 12)], "resolved": [], "concern": {}}
    ctx = {"refs": {"msg1": "E:e1"}, "prior": prior, "overrides": {}, "individual": False}
    body = summaries._account_body(ctx, {"standing": {"text": "x", "cite": ["msg1"]}}, TODAY)
    assert len(body["open_items"]) == 10 and len(body["open_more"]) == 1


def test_numbers_are_compared_as_numbers():
    body = {"standing": {"text": "Gave 10,000 and 91.50 in 2026-11"}}
    assert summaries._checks(body, "amount 10000.0 rate 91.5") == {"unsupported_numbers": []}


def test_an_uncited_standing_gets_one_retry(world):
    replies = [{**ACCOUNT_REPLY, "standing": {"text": "Renewal pending.", "cite": []}},
               {**ACCOUNT_REPLY, "standing": "Renewal decided 5 Dec (msg2)."}]
    world["fake"]({"funder relationship": lambda user: replies.pop(0)})
    _run(only={"account": ["ACC-EXAMPLE"]})
    b = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    assert b["standing"] == {"text": "Renewal decided 5 Dec.", "cite": ["E:e2"]}
    assert "thrown away" in world["calls"][-1]["user"]


def test_our_own_us_entity_gets_no_account_summary(world):
    webdb.insert("accounts", {"account_id": "ACC-AFUSA", "account_name": "Avanti Fellows USA (AF USA)",
                              "type": "Foundation"})
    webdb.insert("grants", {"grant_id": "GR-9", "account": "Avanti Fellows USA (AF USA)", "status": "Approved"})
    d = summaries.Data(TODAY)
    assert "ACC-AFUSA" not in summaries.scope_accounts(d) and "GR-9" in summaries.scope_grants(d)


def test_number_check_reads_prose_not_citations():
    body = {"standing": {"text": "Asked for 7 reports.", "cite": ["note:2026-11-20 10:14:33.123456",
                                                                 "E:email:ACC-X:1a1aa4ab48a214fe"]},
            "open_items": [{"id": "N3", "text": "Pay 450000", "since": "2026-11-01"}]}
    assert summaries._checks(body, "ask 450,000") == {"unsupported_numbers": []}


def test_list_fields_in_any_shape(world):
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY, "next_moves": "Send the UC",
                                           "sensitivities": {"text": "Wants 80G receipts", "cite": ["msg1"]},
                                           "key_dates": {"date": "2026-12-05", "what": "Board"}}})
    assert _run(only={"account": ["ACC-EXAMPLE"]})["ok"] == 1
    b = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    assert b["next_moves"] == ["Send the UC"] and b["sensitivities"][0]["text"] == "Wants 80G receipts"
    assert b["key_dates"] == [{"date": "2026-12-05", "what": "Board"}]


def test_number_check_understands_k_lakh_crore():
    body = {"standing": {"text": "First $500k tranche; grant of ₹1.14 Cr; 3 L more; 7.5 crore asked"}}
    out = summaries._checks(body, "amount 500000 ... 11400000 ... 300000")
    assert out == {"unsupported_numbers": ["7.5"]}


# ---------------------------------------------------------------- 5b: overrides, refresh, stale

def test_resolving_on_the_page_shows_at_once_and_is_kept(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    r = summaries.setSummaryOverride("AS", "account", "ACC-EXAMPLE", "resolve", "N1")
    assert r["body"]["open_items"] == [] and r["body"]["resolved"][0]["how"] == "marked resolved by AS"
    row = summaries._row("account", "ACC-EXAMPLE")
    assert row["dirty_at"] and json.loads(row["human_overrides"])["items"]["N1"]["status"] == "resolved"
    assert webdb.rows("changelog", "action = 'summary-resolve'")[0]["source"] == "web"
    r = summaries.setSummaryOverride("AS", "account", "ACC-EXAMPLE", "reopen", "N1")
    assert [i["id"] for i in r["body"]["open_items"]] == ["N1"]


def test_a_correction_reaches_the_next_prompt(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    r = summaries.setSummaryOverride("AS", "account", "ACC-EXAMPLE", "correct", text="Renewal approved 20 Nov")
    assert r["corrections"][0]["text"] == "Renewal approved 20 Nov"
    _run(only={"account": ["ACC-EXAMPLE"]})
    assert "Renewal approved 20 Nov" in world["calls"][-1]["user"]


def test_override_input_is_checked(world):
    for args in (("account", "ACC-EXAMPLE", "dismiss", "N1"), ("account", "ACC-EXAMPLE", "resolve"),
                 ("contact", "C-1", "resolve", "N1"), ("account", "ACC-EXAMPLE", "correct"),
                 ("account", "ACC-EXAMPLE", "delete", "N1")):
        with pytest.raises(ValueError):
            summaries.setSummaryOverride("AS", *args)


def test_stale_when_inputs_change(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    summaries._DATA_CACHE.clear()
    assert summaries.getSummary("t", "account", "ACC-EXAMPLE")["stale"] is False
    webdb.insert("donor_notes", {"account_id": "ACC-EXAMPLE", "ts": webdb.now_ts(), "user": "AS", "note": "Met Steven"})
    summaries._DATA_CACHE.clear()
    assert summaries.getSummary("t", "account", "ACC-EXAMPLE")["stale"] is True


def test_refresh_follows_the_changelog_and_debounces(world):
    from datetime import datetime, timedelta, timezone
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    assert "skipped" in summaries.refresh_dirty()                       # switch off
    webdb.config_set(summaries.NIGHTLY_FLAG, "1")
    t0 = datetime.now(timezone.utc)
    webdb.config_set(summaries.WATERMARK, (t0 - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M"))
    with webdb._conn() as c:   # a note logged two minutes ago
        c.execute('INSERT INTO changelog (ts,"user",table_name,row_id,action,field,old,new) VALUES (?,?,?,?,?,?,?,?)',
                  ((t0 - timedelta(minutes=2)).strftime("%Y-%m-%d %H:%M"), "AS", "donor_notes", "ACC-EXAMPLE",
                   "note", "", "", "Met Steven"))
    n = len(world["calls"])
    out = summaries.refresh_dirty(now=t0)                              # written < 10 min ago: wait
    assert out["marked"] == 1 and out["refreshed"] == 0 and len(world["calls"]) == n
    out = summaries.refresh_dirty(now=t0 + timedelta(minutes=12))      # debounce passed
    assert out["refreshed"] == 1 and len(world["calls"]) == n + 1
    assert not summaries._row("account", "ACC-EXAMPLE")["dirty_at"]


def test_scrub_keeps_dates_and_amounts():
    t = "Due 2026-09-30, sent 2026-10-14; ring +91 90000 43210 or (555) 123-4567; INR 1,20,00,000."
    assert summaries._scrub(t) == ("Due 2026-09-30, sent 2026-10-14; ring [phone removed] or [phone removed]; "
                                   "INR 1,20,00,000.")


# ---------------------------------------------------------------- 5c: health check

def test_health_is_quiet_when_off_and_flags_failures_and_overdue(world):
    from datetime import datetime, timezone
    assert summaries.health()["detail"].startswith("switched off")
    webdb.config_set(summaries.NIGHTLY_FLAG, "1")
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    now = datetime.now(timezone.utc)
    assert summaries.health(now)["ok"] is True
    with webdb._conn() as c:   # written 40 days ago: past the 30 + 2 day limit for a quiet account
        c.execute("UPDATE summaries SET generated_at='2020-01-01T00:00:00+00:00' WHERE entity_id='ACC-EXAMPLE'")
    out = summaries.health(now)
    assert out["ok"] is False and "ACC-EXAMPLE" in out["detail"]


def test_citations_resolve_to_their_messages_notes_and_documents(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    with webdb._conn() as c:
        c.execute("INSERT INTO donor_notes (account_id, ts, user, note) VALUES (?,?,?,?)",
                  ("ACC-EXAMPLE", "2026-11-20 10:00:00", "ravi@x", "Spoke to Steven, call him on +91 90000 43210."))
        body = json.loads(c.execute("SELECT body FROM summaries WHERE kind='account' AND entity_id='ACC-EXAMPLE'")
                          .fetchone()[0])
        body["sensitivities"] = [{"text": "x", "cite": ["note:2026-11-20 10:00:00", "E:gone"]}]
        c.execute("UPDATE summaries SET body=? WHERE kind='account' AND entity_id='ACC-EXAMPLE'", (json.dumps(body),))
    s = summaries.getSummarySources("t", "account", "ACC-EXAMPLE")
    assert s["E:e2"]["type"] == "discord" and "5 Dec" in s["E:e2"]["text"] and s["E:e2"]["date"] == "2026-11-18"
    assert s["mou"]["type"] == "doc"                                        # the grants' MoU summaries
    note = s["note:2026-11-20 10:00:00"]
    assert note["who"] == "ravi@x" and "43210" not in note["text"]           # phones scrubbed
    assert "No longer in the CRM" in s["E:gone"]["text"]
    assert summaries.getSummarySources("t", "contact", "nobody") == {}


def test_the_concern_is_the_most_serious_flagged_item_about_live_giving(world):
    def flag(kind, about, level="amber", head="UC needed before FY28 renewal"):
        return {"kind": kind, "about": about, "level": level, "headline": head}
    items = [{"text": "Q2 UC requested by Steven", "since": "2026-11-10", "last_seen": "2026-11-10",
              "cite": ["msg1"], "flag": flag("tranche_blocked", "GR-1")},
             {"text": "Steven's EA is slow to reply", "since": "2026-11-18", "last_seen": "2026-11-18",
              "cite": ["msg2"], "flag": flag("slow_assistant", "GR-1", "red", "EA unresponsive")},
             {"text": "Renewal pitch to a dead grant", "since": "2026-11-18", "last_seen": "2026-11-18",
              "cite": ["msg2"], "flag": flag("money_at_risk", "GR-404", "red", "Dead grant")}]
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY, "new_items": items}})
    _run(only={"account": ["ACC-EXAMPLE"]})
    assert "CONCERN MAY BE ABOUT: GR-1" in world["calls"][-1]["user"]
    b = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    c = b["concern"]
    assert (c["level"], c["kind"], c["about"], c["evidence"]) == ("amber", "tranche_blocked", "GR-1", ["E:e1"])
    assert c["headline"] == "UC needed before FY28 renewal" and c["why"] == "Q2 UC requested by Steven"
    assert len(b["concern_dropped"]) == 2                     # the red ones failed the gate, logged
    assert all("flag" not in i for i in b["open_items"] if i["text"] != "Q2 UC requested by Steven")

    # next night: no news on the item keeps its flag; an explicit {} clears it
    n = c["item"]
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY, "new_items": []}})
    summaries.generate(summaries.Data(TODAY), "account", "ACC-EXAMPLE")
    assert summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]["concern"]["item"] == n
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY, "new_items": [],
                                           "prior_items": [{"id": n, "status": "open", "flag": {}}]}})
    summaries.generate(summaries.Data(TODAY), "account", "ACC-EXAMPLE")
    assert summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]["concern"]["level"] == "none"


def test_concern_subjects_are_live_grants_and_recent_gifts():
    grants = [{"grant_id": "GR-B", "status": "Rejected"}, {"grant_id": "GR-A", "status": "Sent"},
              {"grant_id": "GR-C", "status": "Grant Complete / Ended"}, {"grant_id": "GR-D", "status": "On hold"},
              {"grant_id": "GR-E", "status": "Grant Complete / Ended", "end_date": "2025-03-31"},   # final report still owed
              {"grant_id": "GR-F", "status": "Grant Complete / Ended", "end_date": "2023-03-31"},
              {"grant_id": "GR-G", "status": "Closed", "end_date": "2026-03-31"},
              {"grant_id": "GR-H", "status": "Approved"}, {"grant_id": "GR-I", "status": "Signed"},
              {"grant_id": "GR-J", "status": "Final stages of approval"},   # pipeline: not decided
              {"grant_id": "GR-K", "status": "Qualified lead"}]
    assert summaries.concern_subjects(grants, [], TODAY) == ["GR-D", "GR-E", "GR-H", "GR-I"]
    assert summaries.concern_subjects([], [{"date": "2025-03-31"}], TODAY) == ["gifts"]
    assert summaries.concern_subjects([grants[0]], [{"date": "2022-01-01"}], TODAY) == []   # banker, lapsed


def test_nightly_switch_is_admin_only_logged_and_reported(world, monkeypatch):
    import server
    monkeypatch.setattr(server, "_is_admin", lambda u: u == "boss")
    with pytest.raises(PermissionError):
        summaries.setSummariesNightly("editor", True)
    with pytest.raises(PermissionError):
        summaries.getSummariesNightly("editor")
    with pytest.raises(ValueError):
        summaries.setSummariesNightly("boss", "yes")          # a bool, not a truthy string

    r = summaries.setSummariesNightly("boss", True)
    assert r["on"] and r["by"] == "boss" and webdb.config_get(summaries.NIGHTLY_FLAG) == "1"
    summaries.setSummariesNightly("boss", True)                # no change, no second log row
    r = summaries.setSummariesNightly("boss", False)
    assert not r["on"] and webdb.config_get(summaries.NIGHTLY_FLAG) == ""
    log = [x["action"] for x in webdb.rows("changelog", "table_name = 'app_config'")]
    assert log == ["summaries-nightly-on", "summaries-nightly-off"]

    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    r = summaries.getSummariesNightly("boss")
    assert r["written"] == {"account": 1} and r["last_24h"]["account"] == {"tried": 1, "failed": 0}


def test_the_nightly_cap_is_shared_and_changed_inputs_go_first():
    q = lambda kind, *rows: [(summaries._URGENCY[why], old, f"{kind}{i}", [f"{kind}{i}"], why)
                             for i, (why, old) in enumerate(rows)]
    from collections import deque
    queues = {"grant": deque(sorted(q("g", ("new", ""), ("new", "")))),
              "account": deque(sorted(q("a", ("new", ""), ("new", ""), ("max age", "2026-10-01")))),
              "contact": deque(sorted(q("c", ("new", ""), ("inputs changed", "2026-11-01"))))}
    order = [(k, row[2]) for k, row in summaries._take_turns(queues)]
    assert order[0] == ("contact", "c1")                      # changed inputs beat the backlog
    assert [k for k, _ in order[1:6]] == ["grant", "account", "contact", "grant", "account"]
    assert order[-1] == ("account", "a2")                     # age-outs last


def test_a_locked_database_is_waited_out_and_never_ends_the_run(world, monkeypatch):
    import sqlite3
    monkeypatch.setattr(summaries, "LOCK_WAIT", 0)
    real, locks = webdb._conn, {"n": 2}

    def flaky():
        if locks["n"]:
            locks["n"] -= 1
            raise sqlite3.OperationalError("database is locked")
        return real()
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    d = summaries.Data(TODAY)
    monkeypatch.setattr(webdb, "_conn", flaky)
    assert summaries.generate(d, "account", "ACC-EXAMPLE") == "ok"        # two locks, then written
    monkeypatch.setattr(webdb, "_conn", real)
    assert summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]["standing"]["text"]

    # A failure that cannot even be recorded is reported, and the next record still runs.
    def always_locked():
        raise sqlite3.OperationalError("database is locked")
    stats = {"calls": 0, "ok": 0, "raced": 0, "failed": 0, "errors": []}
    monkeypatch.setattr(webdb, "_conn", always_locked)
    summaries._one(stats, "account", "ACC-X", lambda: (_ for _ in ()).throw(RuntimeError("boom")), ["ACC-X"])
    assert stats["failed"] == 1 and any("could not record the failure" in e for e in stats["errors"])
    monkeypatch.setattr(webdb, "_conn", real)
    summaries._one(stats, "account", "ACC-Y", lambda: "ok", ["ACC-Y"])
    assert stats["ok"] == 1


def test_retiring_donor_enrich_clears_only_the_next_steps_it_wrote(world):
    import hashlib
    h = lambda t: hashlib.sha256(t.encode()).hexdigest()[:16]
    webdb.insert("accounts", {"account_id": "ACC-AI", "account_name": "AI wrote it", "next_steps": "Send the deck"})
    webdb.insert("accounts", {"account_id": "ACC-ME", "account_name": "A person edited it",
                              "next_steps": "Call after Diwali"})
    with webdb._conn() as c:
        for aid, wrote in (("ACC-AI", "Send the deck"), ("ACC-ME", "Send the deck")):
            c.execute("INSERT INTO donor_summary_state (account_id, fp, generated_at, next_steps_hash) "
                      "VALUES (?,?,?,?)", (aid, "fp", "2026-11-20", h(wrote)))
    dry = summaries.clear_ai_next_steps()
    assert dry["would_clear"] == 1 and dry["ids"] == ["ACC-AI"] and dry["kept_edited_by_a_person"] == 1
    assert webdb.one("accounts", "account_id", "ACC-AI")["next_steps"] == "Send the deck"   # dry run
    summaries.clear_ai_next_steps(apply=True)
    assert webdb.one("accounts", "account_id", "ACC-AI")["next_steps"] == ""
    assert webdb.one("accounts", "account_id", "ACC-ME")["next_steps"] == "Call after Diwali"


def test_the_funder_context_carries_the_summary_labelled_as_ai(world):
    world["fake"]({"funder relationship": ACCOUNT_REPLY})
    _run(only={"account": ["ACC-EXAMPLE"]})
    lines = summaries.context_lines("ACC-EXAMPLE")
    assert "AI summary of the relationship" in lines[0] and "not a CRM fact" in lines[0]
    assert any("Q2 utilisation certificate" in x for x in lines)
    assert summaries.context_lines("ACC-NOPE") == []


def test_an_email_in_two_mailboxes_is_one_message_in_the_log(world):
    import account_events
    _events(world["tmp"], [
        {**_ev("email:ACC-EXAMPLE:a1", "2026-11-18 09:00", "Board meets 5 Dec — please send the deck"),
         "source": "email", "mailbox": "meera"},
        {**_ev("email:ACC-EXAMPLE:b7", "2026-11-18 09:00", "Board meets 5 Dec — please send the deck"),
         "source": "email", "mailbox": "asha"},
        _ev("e3", "2026-11-19 09:00", "Ravi: deck drafted")])
    d = summaries.Data(TODAY)
    ev = d.events["ACC-EXAMPLE"]
    assert len(ev) == 2 and list(ev["event_id"]) == ["email:ACC-EXAMPLE:b7", "e3"]   # asha < meera
    rows = [{"account_id": "A", "source": "email", "ts": "t", "content": "x", "mailbox": m, "event_id": i}
            for m, i in (("meera", "e1"), ("asha", "e2"))]
    assert [r["event_id"] for r in account_events.collapse_rows(rows)] == ["e2"]


def test_the_account_summary_words_the_move_the_crm_chose(world):
    """next_move.py picks the move; the prompt carries its line and the stored body keeps the AI's
    wording tagged with that move's code, so Giving shows it only while the move still stands."""
    import giving_history
    world["fake"]({"funder relationship": {**ACCOUNT_REPLY,
                                           "next_move": {"text": "Ask Steven where the renewal stands.", "cite": []}}})
    d = summaries.Data(TODAY)
    move = {"code": "renew_now", "level": "red", "line": "Grant ends 31 Mar 2027: ask for the renewal now."}
    d.moves["ACC-EXAMPLE"] = move
    assert summaries.generate(d, "account", "ACC-EXAMPLE") == "ok"
    assert "NEXT MOVE" in world["calls"][-1]["user"] and move["line"] in world["calls"][-1]["user"]
    body = summaries.getSummary("t", "account", "ACC-EXAMPLE")["body"]
    assert body["next_move"]["line"] == move["line"] and "Steven" in body["next_move"]["text"]
    assert giving_history._worded(move, body)["text"].startswith("Ask Steven"), "same move: the AI's words"
    other = {**move, "line": "Grant ends 31 Mar 2027: ask for the renewal now. (another grant)"}
    assert giving_history._worded(other, body) == {**other, "text": other["line"], "ai": False}, \
        "the facts changed since the summary ran: the CRM's own line"
    fp = summaries._account_ctx(d, "ACC-EXAMPLE")["fp"]
    d.moves["ACC-EXAMPLE"] = other
    assert summaries._account_ctx(d, "ACC-EXAMPLE")["fp"] != fp, "a new move rewrites the summary"
