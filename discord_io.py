"""Discord I/O for the one-shot sender scripts.

Shared pieces:
  - split_into_chunks() — Discord caps a message at 2000 chars, so long
    markdown is split on section/entry boundaries (then hard-wrapped as a
    safety net) into postable chunks.
  - run_client() — the connect → do-work → disconnect lifecycle every poster
    (digest, finance, owner DMs, alerts) needs. Callers pass their own intents
    and an async `work(client)`; this owns only the lifecycle.
  - clean_post_text() / is_image_attachment() — the READING side, used by
    comms_pull to turn a raw Discord message into the donor Field stream's text
    and photo list.

Why the reading helpers live here rather than inside comms_pull, their only
caller: nothing in this module reads an env var until it is called, so they can
be imported and tested on their own. comms_pull demands DISCORD_BOT_TOKEN at
import, which is why its own test has to set a dummy token first
(tests/test_comms_watched.py). A second reader would import from here too.
"""

from __future__ import annotations

import re

import discord

from llm_utils import required_env

MAX_LEN = 1900


def split_into_chunks(text: str, max_len: int = MAX_LEN) -> list[str]:
    """Split markdown into chunks ≤max_len, breaking on section headers (##)
    first, then on donor entries (paragraphs starting with **), then by lines.
    Each chunk is self-contained markdown."""
    sections = re.split(r"(?=^## )", text, flags=re.MULTILINE)
    chunks: list[str] = []

    for section in sections:
        section = section.strip()
        if not section:
            continue
        if len(section) <= max_len:
            chunks.append(section)
            continue

        hm = re.match(r"^(## .+?)\n", section)
        header = hm.group(1) if hm else ""
        body = section[len(header):].strip() if header else section
        entries = re.split(r"\n\n(?=\*\*)", body)

        current = header + "\n\n" if header else ""
        for ent in entries:
            ent = ent.strip()
            if not ent:
                continue
            if len(current) + len("\n\n" + ent) > max_len and current.strip():
                chunks.append(current.strip())
                current = (header + " (cont.)\n\n" if header else "") + ent
            elif current == (header + "\n\n" if header else ""):
                current += ent
            else:
                current += "\n\n" + ent
        if current.strip():
            chunks.append(current.strip())

    # Safety net: a single entry with no break points can still exceed max_len.
    final: list[str] = []
    for ch in chunks:
        final.extend(_hard_wrap(ch, max_len))
    return final


def _hard_wrap(text: str, max_len: int) -> list[str]:
    if len(text) <= max_len:
        return [text]
    out: list[str] = []
    cur = ""
    for line in text.split("\n"):
        while len(line) > max_len:
            if cur.strip():
                out.append(cur.rstrip())
                cur = ""
            out.append(line[:max_len])
            line = line[max_len:]
        if len(cur) + len(line) + 1 > max_len and cur.strip():
            out.append(cur.rstrip())
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur.strip():
        out.append(cur.rstrip())
    return out


async def run_client(work, *, intents: discord.Intents | None = None,
                     token: str | None = None) -> None:
    """Connect a one-shot Discord client, run `await work(client)` once ready,
    then always disconnect. `work` owns all posting/DM logic."""
    client = discord.Client(intents=intents or discord.Intents.default())

    @client.event
    async def on_ready():
        try:
            await work(client)
        finally:
            await client.close()

    await client.start(token or required_env("DISCORD_BOT_TOKEN"))


# ── reading a post ────────────────────────────────────────────────────────────

# <@123>, <@!123>, <@&123> (role), <#123> (channel) — the raw tokens Discord
# stores in message content in place of a rendered mention.
_MENTION_RE = re.compile(r"<@!?\d+>|<@&\d+>|<#\d+>")


def clean_post_text(text: str) -> str:
    """A post's text as a human would read it: mention tokens and @everyone/@here
    dropped, runs of blank lines collapsed."""
    text = _MENTION_RE.sub("", text or "")
    text = re.sub(r"@(everyone|here)\b", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def is_image_attachment(att) -> bool:
    """Whether an attachment is a photo. Extension as well as content type: phone
    uploads reach Discord with a missing or generic content_type often enough that
    testing only the type loses real photographs."""
    ct = (att.content_type or "").lower()
    return ct.startswith("image/") or att.filename.lower().endswith(
        (".jpg", ".jpeg", ".png", ".webp", ".gif", ".heic"))
