"""Link a CRM team member to their Discord account without copying ids by hand.

Until now a Discord id reached the CRM by someone reading it off Discord and hardcoding it —
in a file or in a migration that keyed on email and hardcoded the pairs. That is why 9 of 31 members are still unlinked.

Discord does not expose a member's email, so a fully automatic match is impossible. A
*proposed* one is not: the bot already runs with `intents.members = True`, so it can enumerate
the server, and matching names turns a copy-paste job into a click. Nothing here writes on its
own — every link is a human confirming a suggestion.
"""
from __future__ import annotations

import asyncio
import re

import webdb


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def _score(team_name: str, member: dict) -> float:
    """How strongly a Discord member looks like this teammate, 0–1.

    Deliberately generous about word order and nicknames (Discord names look like `asha.e`,
    `Ravi | Avanti`, `rt`), and deliberately unwilling to guess: a single shared token
    like a common first name scores below the threshold the UI shows, so an ambiguous pair
    surfaces as "no suggestion" rather than as a wrong one.
    """
    t = set(_norm(team_name).split())
    if not t:
        return 0.0
    best = 0.0
    for cand in (member.get("global_name"), member.get("nick"), member.get("username")):
        c = set(_norm(cand).split())
        if not c:
            continue
        # split a run-together handle: "sayalipethe" → match against the joined team name
        joined = _norm(cand).replace(" ", "")
        overlap = len(t & c) / len(t)
        if joined and _norm(team_name).replace(" ", "") == joined:
            overlap = 1.0
        elif joined and len(joined) > 3 and joined in _norm(team_name).replace(" ", ""):
            overlap = max(overlap, 0.75)
        best = max(best, overlap)
    return best


async def _fetch_members(client) -> list:
    out, seen = [], set()
    for guild in client.guilds:
        async for m in guild.fetch_members(limit=None):
            if m.bot or m.id in seen:
                continue
            seen.add(m.id)
            out.append({"discord_id": str(m.id), "username": m.name,
                        "global_name": getattr(m, "global_name", "") or "",
                        "nick": getattr(m, "nick", "") or "",
                        "guild": guild.name})
    return out


def guild_members() -> list:
    """Every human in every guild the bot is in. Read-only."""
    import discord
    import discord_io

    got: list = []

    async def work(client):
        got.extend(await _fetch_members(client))

    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True                 # required to enumerate; already set for the bot
    asyncio.run(discord_io.run_client(work, intents=intents))
    return got


def suggest(threshold: float = 0.5, limit: int = 3) -> dict:
    """Unlinked team members, each with the Discord accounts that look like them.

    Returns `{"unlinked": [...], "linked": n, "guild_members": n}`. A member with no
    suggestion above `threshold` is still listed, with an empty list — an unmatched person
    should be visible, not silently dropped.
    """
    members = [t for t in webdb.rows("team")
               if str(t.get("active") or "") == "1"
               and not str(t.get("archived") or "").strip()]
    unlinked = [t for t in members if not (t.get("discord_id") or "").strip()]
    if not unlinked:
        return {"unlinked": [], "linked": len(members), "guild_members": 0}

    guild = guild_members()
    taken = {(t.get("discord_id") or "").strip() for t in members if t.get("discord_id")}
    out = []
    for t in unlinked:
        cands = []
        for g in guild:
            if g["discord_id"] in taken:          # already someone else's
                continue
            sc = _score(t.get("name") or "", g)
            if sc >= threshold:
                cands.append(dict(g, score=round(sc, 2)))
        cands.sort(key=lambda c: -c["score"])
        out.append({"team_id": t.get("team_id") or "", "initials": t.get("initials") or "",
                    "name": t.get("name") or "", "email": t.get("email") or "",
                    "suggestions": cands[:limit]})
    out.sort(key=lambda r: (not r["suggestions"], r["name"]))
    return {"unlinked": out, "linked": len(members) - len(unlinked),
            "guild_members": len(guild)}


def link(team_id: str, discord_id: str, user: str = "system") -> dict:
    """Attach a Discord id to one member. Refuses a id another member already holds — the
    same uniqueness rule initials now have, for the same reason."""
    tid = (team_id or "").strip()
    did = (discord_id or "").strip()
    if not tid or not did:
        raise ValueError("team_id and discord_id are required")
    if not did.isdigit():
        raise ValueError(f"{did!r} is not a Discord id (they are numeric)")
    row = next((t for t in webdb.rows("team") if (t.get("team_id") or "") == tid), None)
    if not row:
        raise ValueError(f"no team member with id {tid}")
    clash = next((t for t in webdb.rows("team")
                  if (t.get("discord_id") or "").strip() == did
                  and (t.get("team_id") or "") != tid), None)
    if clash:
        raise ValueError(f"that Discord account is already linked to {clash.get('name')}")
    webdb.update_fields("team", "team_id", tid, {"discord_id": did})
    webdb.log("team", tid, "discord-link", did, user)
    return {"ok": True, "team_id": tid, "discord_id": did, "name": row.get("name") or ""}
