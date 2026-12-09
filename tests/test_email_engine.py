"""Unit tests for the EmailEngine orchestration (no network / provider SDKs).

A fake provider registry records the connect()/pull() calls; email_common's token
discovery + watermark are monkeypatched. Verifies window resolution, user/provider
selection, since-last-run, enrichment-query routing, min_people, and error capture.
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest

import email_common
import email_engine
from email_engine import EmailEngine

NOW = datetime(2026, 6, 8, tzinfo=timezone.utc)


class FakeModule:
    def __init__(self, raise_on=None):
        self.calls = []
        self._raise_on = raise_on        # label that should error
    def connect(self, token_path):
        return f"svc:{token_path}"
    def pull(self, svc, label, start, end, min_people, query=None):
        if label == self._raise_on:
            raise RuntimeError("boom")
        self.calls.append(dict(svc=svc, label=label, start=start, end=end,
                               min_people=min_people, query=query))
        return 7


@pytest.fixture
def fakes(monkeypatch):
    gmail, other = FakeModule(), FakeModule()
    tokens = {
        "token": [("tokens/token_owner.json", "owner"),
                  ("tokens/token_priya.json", "priya")],
        "other_token": [("tokens/other_token_owner.json", "owner")],
    }
    monkeypatch.setattr(email_common, "discover_user_tokens", lambda prefix: tokens.get(prefix, []))
    monkeypatch.setattr(email_common, "latest_pull_date_for",
                        lambda label, fp: datetime(2026, 6, 1, tzinfo=timezone.utc))
    reg = {"gmail": (gmail, "token", "gmail", True),
           "other": (other, "other_token", "other", False)}
    return gmail, other, EmailEngine(registry=reg, now=NOW)


def test_on_demand_range_all_users(fakes):
    gmail, other, eng = fakes
    out = eng.pull(start="2020-01-01", end="2020-02-01")
    # gmail: both users; other: only owner (only one other_token)
    assert {c["label"] for c in gmail.calls} == {"owner", "priya"}
    assert {c["label"] for c in other.calls} == {"owner"}
    c = gmail.calls[0]
    assert c["start"] == datetime(2020, 1, 1, tzinfo=timezone.utc)
    assert c["end"] == datetime(2020, 2, 1, tzinfo=timezone.utc)
    assert c["min_people"] == 3 and c["query"] is None
    assert out["owner"]["gmail"] == {"messages": 7}


def test_filter_by_user(fakes):
    gmail, other, eng = fakes
    eng.pull(users=["owner"], start="2020-01-01")
    assert {c["label"] for c in gmail.calls} == {"owner"}   # priya skipped
    assert {c["label"] for c in other.calls} == {"owner"}


def test_days_window_uses_injected_now(fakes):
    gmail, _, eng = fakes
    eng.pull(providers="gmail", days=10)
    c = gmail.calls[0]
    assert c["end"] == NOW
    assert c["start"] == datetime(2026, 5, 29, tzinfo=timezone.utc)   # now - 10d


def test_since_last_run_uses_watermark_minus_two_days(fakes):
    gmail, _, eng = fakes
    eng.pull(providers="gmail", since_last_run=True)
    # watermark 2026-06-01 → start 2026-05-30
    assert gmail.calls[0]["start"] == datetime(2026, 5, 30, tzinfo=timezone.utc)


def test_enrichment_query_only_to_gmail(fakes):
    gmail, other, eng = fakes
    eng.pull(query="from:cisco.test", min_people=1, start="2016-01-01")
    assert all(c["query"] == "from:cisco.test" and c["min_people"] == 1 for c in gmail.calls)
    assert all(c["query"] is None for c in other.calls)   # a provider without search gets none


def test_error_is_captured_not_raised(monkeypatch):
    gmail = FakeModule(raise_on="priya")
    monkeypatch.setattr(email_common, "discover_user_tokens",
                        lambda prefix: [("t1", "owner"), ("t2", "priya")] if prefix == "token" else [])
    eng = EmailEngine(registry={"gmail": (gmail, "token", "gmail", True)}, now=NOW)
    out = eng.pull(providers="gmail", start="2020-01-01")
    assert out["owner"]["gmail"] == {"messages": 7}
    assert "error" in out["priya"]["gmail"] and "boom" in out["priya"]["gmail"]["error"]


# ── ad-hoc search (returns messages, Gmail-only, tags account, sorts) ─────────
def test_search_aggregates_tags_and_sorts(monkeypatch):
    import gmail_pull
    monkeypatch.setattr(email_common, "discover_user_tokens",
                        lambda prefix: [("t_a", "owner"), ("t_v", "asha")] if prefix == "token" else [])
    monkeypatch.setattr(gmail_pull, "connect", lambda token_path: f"svc:{token_path}")

    def fake_search(svc, query, start, end, min_people=1, cap=200):
        assert min_people == 1                                   # 1:1 mail included
        if svc == "svc:t_a":
            return [{"date": "2016-03-01T00:00:00Z", "subject": "old", "sender": "x@cisco.test",
                     "to": [], "cc": [], "snippet": "", "is_sent": False}]
        return [{"date": "2020-09-09T00:00:00Z", "subject": "new", "sender": "y@cisco.test",
                 "to": [], "cc": [], "snippet": "", "is_sent": False}]
    monkeypatch.setattr(gmail_pull, "search_messages", fake_search)

    out = EmailEngine(registry={"gmail": (None, "token", "gmail", True)}, now=NOW).search(
        "from:cisco.test", users="all", days=3650)
    assert out["users"] == ["owner", "asha"] and out["errors"] == []
    subjects = [m["subject"] for m in out["messages"]]
    assert subjects == ["new", "old"]                            # newest first
    assert {m["account"] for m in out["messages"]} == {"owner", "asha"}


def test_search_captures_per_inbox_error(monkeypatch):
    import gmail_pull
    monkeypatch.setattr(email_common, "discover_user_tokens",
                        lambda prefix: [("t_a", "owner")] if prefix == "token" else [])
    monkeypatch.setattr(gmail_pull, "connect", lambda p: (_ for _ in ()).throw(RuntimeError("bad token")))
    out = EmailEngine(registry={"gmail": (None, "token", "gmail", True)}, now=NOW).search("q", users="all")
    assert out["messages"] == []
    assert out["errors"] and "bad token" in out["errors"][0]["error"]
