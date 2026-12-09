"""A discovered contact must take its name from the To/Cc display name, not from the
email local part.

The pull used to drop the display names of To/Cc participants, so
`collect_candidates` had nothing to work with and fell back to
`_name_from_email`. That is where the CRM's 'H Sample' (initial as first name),
'92 Asha' and 'K Xyz' came from — 20 contacts' worth, all of them wrong in
the same way. These tests pin the header name as the source of truth.
"""
from __future__ import annotations

import os
import sys

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import link_profiles as LP


def test_parse_list_reads_a_display_name_and_survives_a_comma_in_it():
    field = '"Sample, Dev" <a.example@acmefund.test>, bare@x.test'
    assert LP._parse_list(field) == [
        ("Sample, Dev", "a.example@acmefund.test"),
        ("", "bare@x.test"),
    ]


def _emails_df(to_field: str) -> pd.DataFrame:
    return pd.DataFrame([{
        "sender": "staffer@avantifellows.org", "sender_name": "Staffer",
        "to_recipients": to_field, "cc_recipients": "",
        "subject": "Grant reporting for FY26",
        "ts": pd.Timestamp.now(tz="UTC").isoformat(),
    }])


def test_candidate_uses_the_header_name_when_the_pull_kept_one():
    found = LP.collect_candidates(
        _emails_df('"Hema Sample" <h.sample@acmefund.test>'),
        known_emails=set(), since_days=30)
    assert found["h.sample@acmefund.test"]["full_name"] == "Hema Sample"
    assert found["h.sample@acmefund.test"]["first_name"] == "Hema"
    assert found["h.sample@acmefund.test"]["last_name"] == "Sample"


def test_without_a_header_name_the_initial_is_dropped_not_used_as_a_first_name():
    """Older messages have no display name. The fallback must not resurrect the
    'H Sample' shape — a bare initial is not a first name."""
    found = LP.collect_candidates(
        _emails_df("h.sample@acmefund.test"), known_emails=set(), since_days=30)
    assert found["h.sample@acmefund.test"]["full_name"] == "Sample"
