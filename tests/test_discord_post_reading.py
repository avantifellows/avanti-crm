"""discord_io.clean_post_text / is_image_attachment — the reading side of a Discord
post, used by comms_pull to build the donor Field stream.

Tested here rather than through comms_pull because these are pure functions and
discord_io reads no env var at import, so this file needs none of the dummy-token
setup tests/test_comms_watched.py does.

What they get wrong is silent, which is why they are tested at all: a mention token
left in donor-facing text, or a real photograph dropped because the phone that
uploaded it sent no content_type.
"""
from types import SimpleNamespace

import discord_io


def att(filename, content_type=None):
    return SimpleNamespace(filename=filename, content_type=content_type)


# ── clean_post_text ──────────────────────────────────────────────────────────

def test_mention_tokens_are_dropped():
    assert discord_io.clean_post_text("Thanks <@123> and <@!456>!") == "Thanks  and !"
    assert discord_io.clean_post_text("cc <@&789>") == "cc"
    assert discord_io.clean_post_text("see <#1011> for detail") == "see  for detail"


def test_everyone_and_here_are_dropped():
    assert discord_io.clean_post_text("@everyone please fill the form") == "please fill the form"
    assert discord_io.clean_post_text("@here now") == "now"
    # A longer word merely starting with the same letters is left alone entirely —
    # \b refuses to match mid-word, so nothing is stripped.
    assert discord_io.clean_post_text("@everyones") == "@everyones"


def test_blank_line_runs_collapse_and_edges_strip():
    assert discord_io.clean_post_text("a\n\n\n\n\nb") == "a\n\nb"
    assert discord_io.clean_post_text("  \n padded \n  ") == "padded"
    # A single blank line between paragraphs is meaningful and survives.
    assert discord_io.clean_post_text("one\n\ntwo") == "one\n\ntwo"


def test_empty_and_none_are_safe():
    assert discord_io.clean_post_text("") == ""
    assert discord_io.clean_post_text(None) == ""


# ── is_image_attachment ──────────────────────────────────────────────────────

def test_image_content_type_wins():
    assert discord_io.is_image_attachment(att("scan", "image/png"))
    assert discord_io.is_image_attachment(att("x.pdf", "IMAGE/JPEG"))   # case-insensitive


def test_extension_carries_a_missing_content_type():
    # The reason the predicate tests both: phones upload with no content_type.
    for name in ("a.jpg", "a.JPEG", "b.png", "c.webp", "d.gif", "e.heic"):
        assert discord_io.is_image_attachment(att(name)), name


def test_non_images_are_rejected():
    assert not discord_io.is_image_attachment(att("deck.pdf", "application/pdf"))
    assert not discord_io.is_image_attachment(att("notes.txt", "text/plain"))
    assert not discord_io.is_image_attachment(att("clip.mp4", "video/mp4"))
    assert not discord_io.is_image_attachment(att("no-extension"))
