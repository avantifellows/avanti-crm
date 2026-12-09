"""Comms-engagement classifier: AI detect → FR confirm → re-detect.

Locks the two behaviours that are easy to regress:
  • a human-confirmed row survives re-detection (and isn't re-suggested as a duplicate,
    even when the LLM rewords / re-types the same event), and
  • saveRecord round-trips a CommsEngagements row (account name → account_id resolved).
The LLM is stubbed so the test is deterministic and offline.
"""
import json

import llm_utils
import server
import webdb

from tests.conftest import USER

# The classifier output for ACC-EXAMPLE. Second run rewords + re-types the visit to
# prove the dedupe is keyword-based, not exact-title.
_RUN1 = [
    {"type": "Field visit", "title": "Example team visited the Bhopal CoE", "event_date": "2026-04-10",
     "date_status": "Confirmed", "is_opportunity": True, "comms_suggestion": "Post on the visit", "confidence": "high"},
    {"type": "Results story", "title": "JEE Advanced results for Example scholars", "event_date": "",
     "date_status": "Tentative", "is_opportunity": True, "comms_suggestion": "Student success story", "confidence": "med"},
    # A meeting must NOT land in Comms — it belongs in the Activity tab.
    {"type": "Meeting", "title": "Monthly review call with Example", "event_date": "2026-04-12",
     "date_status": "Confirmed", "is_opportunity": False, "comms_suggestion": "", "confidence": "high"},
]
_RUN2 = [
    {"type": "Event", "title": "Bhopal CoE site visit by Example", "event_date": "2026-04-10",
     "date_status": "Confirmed", "is_opportunity": True, "comms_suggestion": "Post", "confidence": "high"},
    {"type": "Fireside chat", "title": "Example fireside with scholars", "event_date": "2026-07-01",
     "date_status": "Tentative", "is_opportunity": True, "comms_suggestion": "Record it", "confidence": "med"},
]


def _seed_events():
    # account_events is a derived (pipeline) table, not in HUMAN_DDL — create it like refresh would.
    with webdb._conn() as c:
        c.execute("CREATE TABLE IF NOT EXISTS account_events (event_id TEXT, account_id TEXT, ts TEXT, "
                  "source TEXT, channel TEXT, author TEXT, content TEXT, ref_id TEXT)")
    for i in range(3):
        webdb.insert("account_events", {
            "event_id": f"AE-{i}", "account_id": "ACC-EXAMPLE", "ts": f"2026-04-1{i} 09:00",
            "source": "email", "channel": "", "author": "fr@avantifellows.org",
            "content": "Thanks for the Bhopal visit; the scholars cleared JEE.", "ref_id": ""})


def test_detect_confirm_redetect(crm_full, monkeypatch):
    _seed_events()
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: json.dumps(_RUN1))

    r1 = server.detectCommsEngagements(USER, "ACC-EXAMPLE")
    assert r1["created"] == 2                       # the 3rd item (a Meeting) is excluded
    rows = server.getCommsEngagements(USER, "ACC-EXAMPLE")
    assert len(rows) == 2
    assert all(r["type"] != "Meeting" for r in rows)
    assert all(r["status"] == "Suggested" and r["source"] == "ai" for r in rows)
    # account_id was carried through from the event, account name filled for display.
    assert all(r["account_id"] == "ACC-EXAMPLE" for r in rows)

    # FR confirms the visit (full-record save; account name resolves to account_id).
    visit = next(r for r in rows if "visit" in r["title"].lower())
    vals = {k: visit.get(k, "") for k in
            ("account", "type", "title", "event_date", "date_status", "comms_suggestion", "owner", "link", "notes")}
    vals["status"] = "Confirmed"
    server.saveRecord(USER, {"table": "CommsEngagements", "id": visit["engagement_id"], "values": vals})
    saved = webdb.one("comms_engagements", "engagement_id", visit["engagement_id"])
    assert saved["status"] == "Confirmed" and saved["account_id"] == "ACC-EXAMPLE"

    # Re-detect: the LLM rewords + re-types the visit. The confirmed row must survive and
    # NOT be duplicated; the other suggestion is regenerated fresh.
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: json.dumps(_RUN2))
    r2 = server.detectCommsEngagements(USER, "ACC-EXAMPLE")
    assert r2["skipped"] == 1                       # the reworded visit matched the confirmed row
    after = server.getCommsEngagements(USER, "ACC-EXAMPLE")
    confirmed = [r for r in after if r["status"] == "Confirmed"]
    assert len(confirmed) == 1 and confirmed[0]["engagement_id"] == visit["engagement_id"]
    visit_rows = [r for r in after if "visit" in r["title"].lower() or "site visit" in r["title"].lower()]
    assert len(visit_rows) == 1                     # no duplicate of the confirmed event


def test_read_rpc_scopes_by_account(crm_full, monkeypatch):
    _seed_events()
    monkeypatch.setattr(llm_utils, "llm_complete", lambda *a, **k: json.dumps(_RUN1))
    server.detectCommsEngagements(USER, "ACC-EXAMPLE")
    assert len(server.getCommsEngagements(USER, "ACC-EXAMPLE")) == 2
    assert server.getCommsEngagements(USER, "ACC-IND-VIVEK") == []   # other account untouched
    assert len(server.getCommsEngagements(USER, "")) == 2            # global view returns all
