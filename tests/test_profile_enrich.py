"""Test 4: donor profile enriches correctly from log + accounts.

Runs build_profile end-to-end in a temp directory with seeded parquets
and asserts the resulting donor_profile.parquet has the right fields
populated (counts, latest status, open next steps, last contact, etc.).
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import datastore


@pytest.fixture
def workdir(tmp_path, monkeypatch):
    """Empty temp dir as the working dir for build_profile.

    Force the parquet backend for this test — run_build_profile writes
    donor_profile.parquet, and another test module setting AVANTI_DATASTORE=sqlite
    at import time would otherwise leak into this process and make datastore.read
    look in SQLite (where the table doesn't exist). TABLES_DIR is pinned to the temp dir
    too, along with link_profiles' import-time PROFILE_PATH: conftest makes TABLES_DIR
    absolute, so the chdir alone no longer isolates each test."""
    import link_profiles
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AVANTI_DATASTORE", "parquet")
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path)
    monkeypatch.setattr(link_profiles, "PROFILE_PATH", str(tmp_path / "donor_profile.parquet"))
    return tmp_path


def _seed_accounts(path: Path):
    df = pd.DataFrame([
        {"account_id": "ACC-A", "account_name": "Acme Foundation", "account_type": "Foundation"},
        {"account_id": "ACC-B", "account_name": "Beta Corp", "account_type": "Corporate"},
        {"account_id": "ACC-C", "account_name": "Charlie Trust", "account_type": "Foundation"},
    ])
    datastore.write(df, "accounts")


def _seed_donor_log(path: Path):
    now = datetime.now(timezone.utc)
    rows = [
        # Acme: rich history (5 entries, mixed types)
        {"log_id": "1", "account_id": "ACC-A", "ts": (now - timedelta(days=5)).isoformat(),
         "author": "Alex Sample", "source": "chat", "note_type": "status",
         "content": "Proposal in review", "structured": "{}", "related_msg_ids": ""},
        {"log_id": "2", "account_id": "ACC-A", "ts": (now - timedelta(days=10)).isoformat(),
         "author": "Alex Sample", "source": "chat", "note_type": "next_step",
         "content": "Send case studies", "structured": "{\"due\":\"2026-06-01\"}", "related_msg_ids": ""},
        {"log_id": "3", "account_id": "ACC-A", "ts": (now - timedelta(days=15)).isoformat(),
         "author": "Rohan", "source": "channel-listen", "note_type": "decision",
         "content": "Confirmed FY27 commitment of 50L", "structured": "{}", "related_msg_ids": ""},
        {"log_id": "4", "account_id": "ACC-A", "ts": (now - timedelta(days=25)).isoformat(),
         "author": "Alex Sample", "source": "chat", "note_type": "reminder",
         "content": "Schedule Q2 review", "structured": "{\"due\":\"2026-07-15\"}", "related_msg_ids": ""},
        {"log_id": "5", "account_id": "ACC-A", "ts": (now - timedelta(days=120)).isoformat(),
         "author": "Meera", "source": "chat", "note_type": "blocker",
         "content": "Old blocker (outside 60d window)", "structured": "{}", "related_msg_ids": ""},
        # Beta: one entry only
        {"log_id": "6", "account_id": "ACC-B", "ts": (now - timedelta(days=2)).isoformat(),
         "author": "Asha", "source": "chat", "note_type": "status",
         "content": "Initial outreach", "structured": "{}", "related_msg_ids": ""},
        # Charlie: nothing — should still get a profile row with zero counts
    ]
    datastore.write(pd.DataFrame(rows), "donor_log")


def test_build_profile_produces_expected_rows(workdir):
    _seed_accounts(workdir)
    _seed_donor_log(workdir)

    import link_profiles as build_profile
    build_profile.run_build_profile()

    profile = datastore.read("donor_profile")
    assert len(profile) == 3, f"Expected 3 accounts in profile, got {len(profile)}"

    acme = profile[profile["account_id"] == "ACC-A"].iloc[0]
    assert acme["log_count_total"] == 5
    assert acme["log_count_60d"] == 4  # 5-day-old blocker excluded by 60d window
    assert acme["last_contact_ts"] is not None

    next_steps = json.loads(acme["open_next_steps"])
    assert any("Send case studies" in (item.get("content") or "") for item in next_steps)
    assert any("Schedule Q2" in (item.get("content") or "") for item in next_steps)

    decisions = json.loads(acme["recent_decisions"])
    assert any("FY27" in (d.get("content") or "") for d in decisions)

    # Old blocker is outside 60d window → should not be in open_blockers
    blockers = json.loads(acme["open_blockers"])
    assert blockers == []

    top_authors = json.loads(acme["top_authors"])
    assert "Alex Sample" in top_authors

    beta = profile[profile["account_id"] == "ACC-B"].iloc[0]
    assert beta["log_count_total"] == 1

    charlie = profile[profile["account_id"] == "ACC-C"].iloc[0]
    assert charlie["log_count_total"] == 0
    assert charlie["last_contact_ts"] is None or pd.isna(charlie["last_contact_ts"])


def test_build_profile_with_empty_log(workdir):
    _seed_accounts(workdir)
    import link_profiles as build_profile
    build_profile.run_build_profile()
    profile = datastore.read("donor_profile")
    assert "account_id" in profile.columns

