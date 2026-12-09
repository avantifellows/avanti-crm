"""A shared/team Discord channel must attribute to NO account, not to whichever
donor it happens to mention.

Regression for the bug that made this task: discord_in.match_account also
returned the first account whose name appeared as a >=4-char substring of the
channel's message text, so `#fundraising-core` — a team channel that discusses
many donors — resolved wholesale to Acmefin. 364 of the 2,054 Discord rows in
account_events (18%) landed on that one account and then fed reconcile, which
generated Acmefin tasks out of other donors' conversations.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

import pandas as pd  # noqa: E402

import account_events  # noqa: E402
import discord_in  # noqa: E402

ACCTS = pd.DataFrame([
    {"account_id": "ACC-CRED", "account_name": "Acmefin", "legal_name": "Acmefin Financial Services"},
    {"account_id": "ACC-DEMOBANK", "account_name": "Demo Bank Foundation", "legal_name": ""},
    {"account_id": "ACC-DEMOSEC", "account_name": "Demo Securities", "legal_name": ""},
    # Two real accounts that a topic channel collides with by prefix / token:
    {"account_id": "ACC-INSIGHT", "account_name": "Insight Foundation (India)", "legal_name": ""},
    {"account_id": "ACC-EMD", "account_name": "EMD / student scholarship donors", "legal_name": ""},
])

# Text that WOULD have triggered the old substring rule, kept verbatim-ish from
# the real #fundraising-core / #donorfinance-frteam traffic.
TEAM_TEXT = [
    "Acmefin monthly report is due, also Demo Securities wants the deck",
    "SBI is requesting the April GUC to be audited since spend exceeded the tranche",
]


def test_team_channel_resolves_to_nobody():
    assert discord_in.match_account(ACCTS, "fundraising-core") is None
    assert discord_in.match_account(ACCTS, "donorfinance-frteam") is None


def test_topic_channel_does_not_collide_by_prefix_or_token():
    """Found by running the matcher over the 592 live accounts: the text rule was
    not the only way a shared channel got swallowed.

      #insight-numbers    -> "Insight Foundation (India)"        (>=6-char prefix "impact")
      #student-selection -> "EMD / student scholarship donors" (shared token "student")

    Both rules are sound for a channel named after one donor and unsafe for a
    channel named after a topic, so the `…-fr-…` convention is the gate."""
    assert discord_in.match_account(ACCTS, "impact-numbers") is None
    assert discord_in.match_account(ACCTS, "student-selection") is None
    for ch in ("dashboards-reports", "finance-budgeting", "chalo-school-chalein",
               "student-stories", "field-photos", "announcements", "updates"):
        assert discord_in.match_account(ACCTS, ch) is None, ch


def test_donor_channel_still_resolves_by_name():
    assert discord_in.match_account(ACCTS, "acmefin-fr-pc") == "ACC-CRED"
    assert discord_in.match_account(ACCTS, "demo-securities-fr-pc") == "ACC-DEMOSEC"


def test_donor_channel_with_unicode_dash_still_resolves():
    """`#demo-bank–fr-rk` is named with an EN DASH. A hyphen-only convention gate
    silently dropped it — a live donor channel with a ₹3.29 Cr grant behind it."""
    accts = pd.DataFrame([
        {"account_id": "ACC-DEMOBK2", "account_name": "Demo Bank", "legal_name": ""}])
    for dash in ("-", "\u2013", "\u2014"):
        ch = f"demo-bank{dash}fr-rk"
        assert discord_in.match_account(accts, ch) == "ACC-DEMOBK2", repr(ch)


def test_match_account_takes_no_text_argument():
    """Guard against re-introducing the text rule by adding the param back."""
    import inspect
    assert list(inspect.signature(discord_in.match_account).parameters) == [
        "accounts", "channel_name"]


def _write_channel(dirpath, channel_name, contents, start_id=1):
    df = pd.DataFrame([
        {"message_id": str(start_id + i), "ts": f"2026-09-0{(i % 9) + 1}T10:00:00+00:00",
         "author": "someone", "content": c,
         "channel_id": channel_name, "channel_name": channel_name, "category": "Fundraising"}
        for i, c in enumerate(contents)
    ])
    df.to_parquet(dirpath / f"{channel_name}.parquet", index=False)


def test_discord_events_drops_the_team_channel(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(account_events, "CHANNEL_DIR", tmp_path)
    monkeypatch.setattr(account_events.channel_links, "account_for", lambda n: None)
    monkeypatch.setattr(account_events.channel_links, "is_ignored", lambda n: False)

    _write_channel(tmp_path, "fundraising-core", TEAM_TEXT, start_id=100)
    _write_channel(tmp_path, "acmefin-fr-pc", ["sent Acmefin the Q2 report"], start_id=200)

    ev = account_events._discord_events(ACCTS)

    # the donor channel is attributed; the team channel contributes nothing
    assert set(ev["account_id"]) == {"ACC-CRED"}
    assert len(ev) == 1
    assert "fundraising-core" not in set(ev["channel"])
    # and the drop is announced, not silent
    assert "not resolved to an account" in capsys.readouterr().out


def test_no_single_account_swallows_a_shared_channel(tmp_path, monkeypatch):
    """The shape of the original bug: one account holding a whole channel."""
    monkeypatch.setattr(account_events, "CHANNEL_DIR", tmp_path)
    monkeypatch.setattr(account_events.channel_links, "account_for", lambda n: None)
    monkeypatch.setattr(account_events.channel_links, "is_ignored", lambda n: False)
    _write_channel(tmp_path, "fundraising-core", TEAM_TEXT * 20, start_id=1000)
    ev = account_events._discord_events(ACCTS)
    assert ev.empty


def test_stale_channel_links_tag_is_dropped_loudly(tmp_path, monkeypatch, capsys):
    """`channel_links.json` is keyed by channel name and never revalidated, so a
    tag survives the account being merged or renamed. `acmecap-fr-ds` still pointed
    at `ACC-EXAMPLE`, absent from `accounts` (the live ones are
    ACC-EXAMPLEGLOBALMGMT and USA-EXAMPLEFOUNDATION — different donors), which put
    28 events and 63 of 493 tasks on an id no view can show.

    A stale tag must NOT fall through to the fuzzy matcher: a wrong human tag
    silently becoming a guess is worse than no attribution.
    """
    monkeypatch.setattr(account_events, "CHANNEL_DIR", tmp_path)
    monkeypatch.setattr(account_events.channel_links, "account_for",
                        lambda n: "ACC-EXAMPLE" if "acmecap" in n else None)
    monkeypatch.setattr(account_events.channel_links, "is_ignored", lambda n: False)
    _write_channel(tmp_path, "acmecap-fr-ds", ["tranche 1 disbursed"], start_id=300)

    ev = account_events._discord_events(ACCTS)          # ACCTS has no ACC-EXAMPLE
    assert ev.empty
    assert "STALE channel_links tag" in capsys.readouterr().out


def test_live_explicit_tag_still_wins():
    live = {"ACC-CRED"}
    assert account_events._resolve_channel("anything-at-all", ACCTS, live) is None
    import types
    # a tag pointing at a live account is honoured even for a non-donor-convention name
    orig = account_events.channel_links.account_for
    try:
        account_events.channel_links.account_for = lambda n: "ACC-CRED"
        assert account_events._resolve_channel("some-team-channel", ACCTS, live) == "ACC-CRED"
    finally:
        account_events.channel_links.account_for = orig
