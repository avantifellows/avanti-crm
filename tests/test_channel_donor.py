"""Tier-A: derive a field post's donor from its Discord channel name
(the `…-fr-…` convention), via server._channel_donor → discord_in.match_account.
This is the fix for FR-channel photos showing 'unmatched' when the caption has no
donor keyword.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import server  # noqa: E402

ACCTS = [
    {"account_id": "ACC-CRED", "account_name": "Acmefin", "legal_name": "Acmefin Financial Services"},
    {"account_id": "ACC-INFO", "account_name": "Samplesys", "legal_name": "Samplesys Foundation"},
    {"account_id": "ACC-DEMOSEC", "account_name": "Demo Securities", "legal_name": ""},
    {"account_id": "ACC-CAP", "account_name": "Examplegem", "legal_name": ""},
]


def _d(channel):
    return server._channel_donor(channel, ACCTS, {})


def test_fr_channel_matches_donor():
    assert _d("#acmefin-fr-pc") == "ACC-CRED"
    assert _d("#samplesys-fr-rk") == "ACC-INFO"
    assert _d("#demo-securities-fr-pc") == "ACC-DEMOSEC"
    assert _d("#examplegem-fr-sp") == "ACC-CAP"


def test_non_donor_channel_no_match():
    assert _d("#field-photos") == ""
    assert _d("#random") == ""
    assert _d("") == ""
    assert _d(None) == ""


def test_memo_caches_per_channel():
    memo = {}
    a = server._channel_donor("#acmefin-fr-pc", ACCTS, memo)
    assert a == "ACC-CRED" and "acmefin-fr-pc" in memo
    # second call served from memo (no accounts passed → would fail if recomputed)
    assert server._channel_donor("#acmefin-fr-pc", [], memo) == "ACC-CRED"
