"""Unit tests for the matching/filter helpers."""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test")

from gmail_pull import count_distinct_addresses
from build_model import classify_account
from link_profiles import domain_of


def test_count_distinct_one_to_one_is_two():
    # A private 1:1 (sender + one recipient) has 2 distinct addresses → dropped
    # by the default min-people=3 filter.
    assert count_distinct_addresses("asha@example.org", "alice@external.example.com", "") == 2


def test_count_distinct_three_with_cc():
    # Same 1:1 but with a Cc → 3 distinct → kept.
    assert count_distinct_addresses(
        "asha@example.org", "alice@external.example.com", "bob@external.example.com"
    ) == 3


def test_count_distinct_three_recipients_no_avanti():
    # Domain is irrelevant: any 3 distinct people qualify.
    assert count_distinct_addresses(
        "donor@external.example.com", "alice@external.example.com, bob@partner.example.org", ""
    ) == 3


def test_count_distinct_dedupes_case():
    assert count_distinct_addresses(
        "asha@example.org", "asha@example.org", ""
    ) == 1


def test_count_distinct_handles_none():
    assert count_distinct_addresses(None, None, "ravi@example.org") == 1


def test_classify_account_foundation():
    assert classify_account("Example Family Foundation") == "Foundation"
    assert classify_account("Demo Education Trust") == "Foundation"


def test_classify_account_corporate():
    assert classify_account("Acme Technologies Limited") == "Corporate"
    assert classify_account("Acme Group, Inc") == "Corporate"


def test_classify_account_individual():
    assert classify_account("Asha Example") == "Individual"
    assert classify_account("Test Donor") == "Individual"


def test_domain_of_email():
    assert domain_of("alice@example.com") == "example.com"
    assert domain_of("ALICE@Example.COM") == "example.com"


def test_domain_of_invalid():
    assert domain_of("not-an-email") == ""
    assert domain_of("") == ""
    assert domain_of(None) == ""


def test_google_is_excluded_from_domain_sweep():
    # google.com is the Google donor's real domain but also a mega Workspace domain —
    # it must NOT auto-match every @google.com email to the account (recruiters /
    # internal ED-search threads flooded it). Real Google contacts still match by their
    # exact address; this just kills the domain sweep.
    from link_profiles import GENERIC_DOMAINS
    assert "google.com" in GENERIC_DOMAINS
