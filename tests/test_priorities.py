"""Morning-priorities selection: severity floor + per-person cap.

person_items() feeds the per-owner morning DM. It must surface only the must-act
tiers (🔴 overdue / 🟠 today-tmrw / 📨 reply-owed / 💰 big uncommitted grant) and
cap the list — everything else (🟡 this-week, ⚪ no-deadline) lives in the CRM.
"""
from __future__ import annotations

import os
import sys
from datetime import date, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import priorities


def _isodays(n):
    return (date.today() + timedelta(days=n)).isoformat()


def test_person_items_drops_below_floor(monkeypatch):
    tasks = [
        {"title": "overdue report", "deadline": _isodays(-2), "owner": "PC", "account_id": "A1"},   # sev 0 keep
        {"title": "due tomorrow", "deadline": _isodays(1), "owner": "PC", "account_id": "A2"},       # sev 1 keep
        {"title": "this week soon", "deadline": _isodays(4), "owner": "PC", "account_id": "A3"},      # sev 3 DROP
        {"title": "someday no date", "deadline": "", "owner": "PC", "account_id": "A4"},              # sev 5 DROP
    ]
    monkeypatch.setattr(priorities.server, "getMyTasks", lambda email: tasks)
    monkeypatch.setattr(priorities, "_awaiting_reply",
                        lambda: [{"owner": "PC", "text": "reply owed to X", "deadline": "",
                                  "key": "x|reply", "link": "l", "sev": 2}])           # 📨 keep
    monkeypatch.setattr(priorities, "_uncommitted_grants",
                        lambda: [{"owner": "PC", "text": "big grant", "deadline": "",
                                  "key": "g|grant", "link": "l", "sev": 4}])           # 💰 keep

    items = priorities.person_items("rohan@x", "PC")
    texts = " | ".join(i["text"] for i in items)
    assert {i["sev"] for i in items} <= {0, 1, 2, 4}        # floor honored
    assert "overdue report" in texts and "due tomorrow" in texts
    assert "reply owed to X" in texts and "big grant" in texts
    assert "this week soon" not in texts and "someday no date" not in texts   # 🟡/⚪ dropped


def test_person_items_respects_cap(monkeypatch):
    monkeypatch.setattr(priorities, "PERSON_CAP", 4, raising=False)
    tasks = [{"title": f"overdue {i}", "deadline": _isodays(-1), "owner": "PC",
              "account_id": f"A{i}"} for i in range(7)]      # 7 in-floor items
    monkeypatch.setattr(priorities.server, "getMyTasks", lambda email: tasks)
    monkeypatch.setattr(priorities, "_awaiting_reply", lambda: [])
    monkeypatch.setattr(priorities, "_uncommitted_grants", lambda: [])
    assert len(priorities.person_items("rohan@x", "PC")) == 4


def test_ask_floor_drops_tiny_target_gifts():
    # placeholder/tiny renewals are noise → dropped from the morning push
    assert priorities._passes_ask_floor({"store": "target_gift", "amount": 100, "currency": "INR"}) is False
    assert priorities._passes_ask_floor({"store": "target_gift", "amount": 500, "currency": "USD"}) is False
    # meaningful asks pass
    assert priorities._passes_ask_floor({"store": "target_gift", "amount": 100000, "currency": "INR"}) is True
    assert priorities._passes_ask_floor({"store": "target_gift", "amount": 5000, "currency": "USD"}) is True
    # non-asks are never floored
    assert priorities._passes_ask_floor({"store": "reporting", "amount": 0, "currency": ""}) is True
    assert priorities._passes_ask_floor({"store": "awaiting", "amount": 0}) is True
