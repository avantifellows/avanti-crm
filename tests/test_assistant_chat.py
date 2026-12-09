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
