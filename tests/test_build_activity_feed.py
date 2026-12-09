import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import link_profiles as af

T = pd.Timestamp("2026-05-20", tz="UTC")


def _fix():
    emails = pd.DataFrame([
        {"ts": T, "is_sent": False, "sender": "alice@x.test", "sender_name": "Alice",
         "to_recipients": [], "cc_recipients": [], "subject": "A", "snippet": "sa", "matched_account_ids": "A1"},
        {"ts": T + pd.Timedelta(days=1), "is_sent": True, "sender": "owner@avantifellows.org", "sender_name": "Alex Sample",
         "to_recipients": ["alice@x.test"], "cc_recipients": [], "subject": "B", "snippet": "sb", "matched_account_ids": "A1"},
    ])
    contacts = pd.DataFrame([{"contact_id": "C1", "primary_email": "alice@x.test", "other_emails": ""}])
    return emails, contacts


def test_feed_basic():
    e, c = _fix()
    f = af.build_email_activity(e, c, per=10)
    a = f[f.entity_type == "account"]
    assert list(a.entity_id) == ["A1", "A1"]
    assert a.iloc[0]["subject"] == "B" and a.iloc[0]["direction"] == "out"  # newest first
    con = f[f.entity_type == "contact"]
    assert set(con.entity_id) == {"C1"} and len(con) == 2


def test_per_cap():
    e, c = _fix()
    f = af.build_email_activity(e, c, per=1)
    assert len(f[(f.entity_type == "account") & (f.entity_id == "A1")]) == 1
    assert len(f[(f.entity_type == "contact") & (f.entity_id == "C1")]) == 1
