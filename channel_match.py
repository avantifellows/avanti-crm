"""Shared tokenizer for matching Discord channel names to donor accounts.

A channel like ``ravi-test-aip-fr-sa`` and an account like
``AIP - Asha Rao (Example Education Trust)`` share no common prefix, so
matching falls back to distinctive shared tokens. Generic words (Foundation,
Trust, India, ...) are excluded so they can't, on their own, link two
unrelated orgs.

Used by account_brief.find_channel and extract_actions.match_account.
"""

from __future__ import annotations

import re

# Generic words that must not, on their own, link a channel to an account.
STOPWORDS = {
    "foundation", "foundations", "trust", "trusts", "fund", "funds", "india",
    "limited", "ltd", "family", "education", "educational", "charities",
    "charity", "aid", "retail", "individual", "individuals", "donors", "donor",
    "contributions", "platform", "giving", "group", "company", "pvt", "private",
    "the", "and", "for", "llp", "technologies", "tech", "global",
    "international", "services", "holdings", "ventures", "capital", "partners",
    "solutions", "systems", "industries", "enterprises", "reporting", "online",
    "core", "grant", "grants", "prospects", "prospect",
}
MIN_TOKEN_LEN = 5  # a distinctive token must be at least this long


def tokens(text) -> set[str]:
    """Distinctive tokens (>= MIN_TOKEN_LEN, not a stopword) in arbitrary text.
    Tolerates None and NaN floats."""
    if text is None or (isinstance(text, float) and text != text):  # None / NaN
        return set()
    return {
        t for t in re.split(r"[^a-z0-9]+", str(text).lower())
        if len(t) >= MIN_TOKEN_LEN and t not in STOPWORDS
    }


def channel_tokens(channel_name: str) -> set[str]:
    """Distinctive tokens in a channel name, minus the trailing -fr-<poc> suffix."""
    s = re.sub(r"-fr-[a-z\-]+$", "", channel_name or "")
    s = re.sub(r"-fr$", "", s)
    s = re.sub(r"-poc$", "", s)
    s = re.sub(r"-[a-z]{2}$", "", s)
    return tokens(s)
