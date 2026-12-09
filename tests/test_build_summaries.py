"""Tests for the derived parts of summary building (pure)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import webdata as bs


def test_account_active():
    assert bs.account_active({"n_emails_30d": 5, "discord_next_steps": ""})
    assert bs.account_active({"n_emails_30d": 0, "discord_next_steps": "follow up"})
    assert not bs.account_active({"n_emails_30d": 0, "discord_next_steps": ""})


def test_build_grant_summary():
    s = bs.build_grant_summary({"committed_status": "Committed", "amount_approved_fy27": 1.5e7}, "Send MoU by Fri")
    assert "Committed" in s and "₹1.50Cr" in s and "Send MoU" in s


def test_build_contact_summary():
    assert bs.build_contact_summary("2026-05-01", "Re: budget") == "Last contact 2026-05-01 — Re: budget"
    assert bs.build_contact_summary("", "") == ""
