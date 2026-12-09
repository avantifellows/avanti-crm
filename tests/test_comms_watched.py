"""comms_pull._watched — which Discord channels feed the Field stream.
Field/updates + the Share group (minus chatter) + donor "…-fr-…" channels;
bot-output + memes/random/vacations excluded. Name-based so it works on both the
live channel name and the stored "#chan›thread" string (prior-post re-filter).
"""
import os

# comms_pull reads DISCORD_BOT_TOKEN via required_env() at import (sys.exit if unset);
# CI has no secret, so set a dummy before importing. _watched is a pure function.
os.environ.setdefault("DISCORD_BOT_TOKEN", "test-token")

import comms_pull  # noqa: E402


def test_field_and_updates_included():
    assert comms_pull._watched("field-photos")
    assert comms_pull._watched("#field-photos")            # stored form (leading #)
    assert comms_pull._watched("updates")
    assert comms_pull._watched("field-visits-and-events")


def test_share_group_included():
    for c in ("program-updates", "student-stories", "celebrations", "events", "photography"):
        assert comms_pull._watched(c), c


def test_donor_channels_included():
    assert comms_pull._watched("acmefin-fr-pc")
    assert comms_pull._watched("#msdf-fr-rk›Thread Name")   # thread suffix stripped
    assert comms_pull._watched("fundraising")


def test_excluded():
    assert not comms_pull._watched("fundraising-crm-bot")   # bot's own output
    assert not comms_pull._watched("memes")
    assert not comms_pull._watched("random")
    assert not comms_pull._watched("vacations-and-leaves-photos-welcome")


def test_unrelated_not_watched():
    assert not comms_pull._watched("tech-core")
    assert not comms_pull._watched("ravi-vg-as")
    assert not comms_pull._watched("")
