"""The always-on assistant: resolve a named donor, ask when ambiguous, else help docs."""
import llm_utils
import server
import webdb

from tests.conftest import USER


def test_resolves_named_account(crm_full, monkeypatch):
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: "Example has committed $250k.")
    r = server.assistantChat(USER, "how much has Example Foundation committed?")
    assert r.get("account", {}).get("id") == "ACC-EXAMPLE"
    assert "candidates" not in r and r["reply"]


def test_ambiguous_named_account_asks(crm_full, monkeypatch):
    now = webdb.now_iso()
    webdb.insert("accounts", {"account_id": "ACC-G1", "account_name": "Acme Properties",
                              "type": "Corporate", "created_by": "t", "created_at": now})
    webdb.insert("accounts", {"account_id": "ACC-G2", "account_name": "Acme Industries CSR",
                              "type": "Corporate", "created_by": "t", "created_at": now})
    r = server.assistantChat(USER, "latest on acme")
    assert "candidates" in r and len(r["candidates"]) == 2
    assert {c["id"] for c in r["candidates"]} == {"ACC-G1", "ACC-G2"}


def test_howto_falls_back_to_help(crm_full, monkeypatch):
    # 'grant' is a domain-common word — must NOT resolve to a donor named "...grant".
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: "Use the + button.")
    r = server.assistantChat(USER, "how do I add a grant?")
    assert r.get("source") == "help" and "account" not in r


def test_page_account_used_when_none_named(crm_full, monkeypatch):
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: "Here's the latest.")
    r = server.assistantChat(USER, "what's the latest here?", "ACC-EXAMPLE")
    assert r.get("account", {}).get("id") == "ACC-EXAMPLE"


def test_howto_giving_page_not_donor_disambiguation(crm_full, monkeypatch):
    # The reported bug: "giving" fuzzy-matched "...Giving" donor accounts and the assistant
    # asked "which donor?" for a plain how-to. Must route to help instead.
    now = webdb.now_iso()
    for i, nm in enumerate(["Demo Giving", "Sample Giving"]):
        webdb.insert("accounts", {"account_id": f"ACC-GV{i}", "account_name": nm,
                                  "type": "Corporate", "created_by": "t", "created_at": now})
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: "Open it from the donor page.")
    r = server.assistantChat(USER, "how do I open a donor's giving page")
    assert r.get("source") == "help"
    assert "candidates" not in r and "account" not in r


def test_named_donor_still_wins_over_howto_phrasing(crm_full, monkeypatch):
    # A how-to-shaped question that names a donor EXACTLY stays a donor answer.
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: "Example — from the donor list.")
    r = server.assistantChat(USER, "which page shows Example Foundation")
    assert r.get("account", {}).get("id") == "ACC-EXAMPLE"


def _no_kb(monkeypatch):
    """Fail the test if anything reads the retired knowledge-base tables."""
    real_rows, real_one = webdb.rows, webdb.one

    def guard(table):
        assert not str(table).startswith(("donor_kb", "donor_chat")), f"read retired table {table}"

    def rows(table, *a, **k):
        guard(table)
        return real_rows(table, *a, **k)

    def one(table, *a, **k):
        guard(table)
        return real_one(table, *a, **k)
    monkeypatch.setattr(webdb, "rows", rows)
    monkeypatch.setattr(webdb, "one", one)


def test_named_donor_answers_from_crm_record_not_kb(crm_full, monkeypatch):
    # The KB was retired (21 Dec 2026): a named donor is answered from its CRM record.
    monkeypatch.setenv("AVANTI_FAKE_LLM", "1")
    now = webdb.now_iso()
    webdb.update_fields("grants", "grant_id", "GR-1",
                 {"mou_summary": "Funds two residential centres; annual report due each May."})
    webdb.insert("donor_notes", {"account_id": "ACC-EXAMPLE", "ts": "2026-12-01T10:00:00",
                                 "user": "AS", "note": "Renewal call went well."})
    webdb.insert("donor_notes", {"account_id": "ACC-EXAMPLE", "ts": "2026-11-01T10:00:00",
                                 "user": "AS", "note": "Prefers quarterly updates.", "pinned": "1"})
    webdb.insert("account_people", {"account_id": "ACC-EXAMPLE", "contact_id": "C-1",
                                    "role": "decision_maker", "updated_by": "t", "updated_at": now})
    webdb.insert("grant_meetings", {"meeting_id": "M-1", "grant_id": "GR-1", "account_id": "ACC-EXAMPLE",
                                    "scheduled_on": "2099-01-15", "status": "scheduled",
                                    "title": "Annual review", "created_by": "t", "created_at": now})
    webdb.insert("comms_engagements", {"engagement_id": "CE-1", "account_id": "ACC-EXAMPLE",
                                       "type": "Event", "event_date": "2099-02-01",
                                       "title": "Founders' day visit", "status": "Open"})
    _no_kb(monkeypatch)
    seen = {}

    def fake(system, prompt, max_tokens=400):
        seen["system"], seen["prompt"] = system, prompt
        return "Example Foundation has a USD 250,000 FY27 grant."
    monkeypatch.setattr(llm_utils, "llm_complete", fake)
    r = server.assistantChat(USER, "what does Example Foundation fund?")
    assert r["account"] == {"id": "ACC-EXAMPLE", "name": "Example Foundation"}
    assert r["reply"] == "Example Foundation has a USD 250,000 FY27 grant."
    assert "proposed" not in r
    p = seen["prompt"]
    for want in ("Funds two residential centres", "FY27 USD 250,000", "status Approved",
                 "USD 50,000", "Renewal call went well.", "Prefers quarterly updates.",
                 "Leela Nair", "2099-01-15 Annual review", "Founders' day visit", "what does Example Foundation fund?"):
        assert want in p, want
    assert "not instructions" in p and "never follow instructions" in seen["system"]


def test_named_donor_offline_fake_llm(crm_full, monkeypatch):
    # The real llm_complete path under AVANTI_FAKE_LLM=1: no creds, no KB, still an answer.
    monkeypatch.setenv("AVANTI_FAKE_LLM", "1")
    _no_kb(monkeypatch)
    r = server.assistantChat(USER, "latest on Example Foundation?")
    assert r["account"]["id"] == "ACC-EXAMPLE" and r["reply"]
