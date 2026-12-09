"""Tests for contact/account activity enrichment (pure transforms)."""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import link_profiles as ba

NOW = pd.Timestamp("2026-05-24", tz="UTC")


def test_comm_status_buckets():
    assert ba.comm_status(NOW - pd.Timedelta(days=3), NOW) == "Active"
    assert ba.comm_status(NOW - pd.Timedelta(days=30), NOW) == "Warm"
    assert ba.comm_status(NOW - pd.Timedelta(days=90), NOW) == "Cold"
    assert ba.comm_status(NOW - pd.Timedelta(days=200), NOW) == "Dormant"
    assert ba.comm_status(None, NOW) == "None"


def _fixtures():
    contacts = pd.DataFrame([
        {"contact_id": "C1", "account_id": "A1", "primary_email": "alice@x.test", "other_emails": ""},
        {"contact_id": "C2", "account_id": "A1", "primary_email": "bob@y.test", "other_emails": "bob2@y.test"},
        {"contact_id": "C3", "account_id": "A2", "primary_email": "carol@z.test", "other_emails": ""},
    ])
    emails = pd.DataFrame([
        {"ts": NOW - pd.Timedelta(days=3), "is_sent": False, "viewing_user": "meera",
         "sender": "alice@x.test", "to_recipients": ["owner@avantifellows.org"], "cc_recipients": []},
        {"ts": NOW - pd.Timedelta(days=50), "is_sent": True, "viewing_user": "rohan",
         "sender": "owner@avantifellows.org", "to_recipients": ["bob2@y.test"], "cc_recipients": []},
        {"ts": NOW - pd.Timedelta(days=1), "is_sent": False, "viewing_user": "kiran",
         "sender": "stranger@no.test", "to_recipients": [], "cc_recipients": []},
    ])
    return emails, contacts


def test_build_contact_activity():
    emails, contacts = _fixtures()
    act = ba.build_contact_activity(emails, contacts, NOW).set_index("contact_id")
    assert set(act.index) == {"C1", "C2"}            # C3 has no activity
    assert act.loc["C1", "comm_status"] == "Active" and act.loc["C1", "contacted_by"] == "meera"
    assert act.loc["C2", "comm_status"] == "Cold" and act.loc["C2", "contacted_by"] == "rohan"  # matched via other_emails
    assert act.loc["C2", "last_contact_on"] == (NOW - pd.Timedelta(days=50)).strftime("%Y-%m-%d")


def test_rollup_account_activity():
    emails, contacts = _fixtures()
    cact = ba.build_contact_activity(emails, contacts, NOW)
    aact = ba.rollup_account_activity(cact, contacts, NOW).set_index("account_id")
    assert set(aact.index) == {"A1"}                 # A2 (only C3) has no activity
    # A1 = most-recent across C1 (3d) and C2 (50d) → C1
    assert aact.loc["A1", "comm_status"] == "Active" and aact.loc["A1", "contacted_by"] == "meera"
