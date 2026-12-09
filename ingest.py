"""Discord ingestion for the Avanti CRM pipeline.

Pulls the last N days from every fundraising Discord channel and LLM-summarizes
the ones with new messages → channel_summaries.parquet (L2) + per-channel
rolling parquet (L1). Entry point: ``run_batch_summarize()``.

The former Google Sheets pulls (``run_pull_sheets`` / ``run_pull_crm_sheet``)
were removed — the CRM web app is the source of truth; nothing fetches from
Google Sheets anymore.
"""

# === merged imports (union, deduped: stdlib → third-party → local) ===
from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import discord
import pandas as pd
from dotenv import load_dotenv
from constants import secret_path

# override=False: the environment wins. On the VM it holds Secret Manager's current values
# (vm/vm_secrets.py); a stale .env must never replace them: in the web app an override put a
# pre-rotation WEB_OAUTH_CLIENT_JSON back, and every Gmail token refresh failed (Nov 2026). Locally .env still
# fills in whatever the shell doesn't set.
load_dotenv(secret_path(".env"), override=False)

from llm_utils import required_env
import datastore

# =============================================================================
# === Discord channel pull + summarize ===
# Pull the rolling window from every fundraising channel, summarize each via the
# Anthropic API, write rows incrementally to channel_summaries.parquet.
#
# Two phases:
#   1. Single discord.py session: enumerate fundraising channels, pull messages,
#      close. (Keeps the event loop unblocked.)
#   2. Synchronous loop: summarize each channel and append to parquet.
#
# Re-running is idempotent: channels already in the parquet with pulled_at less
# than RESUME_HOURS old are skipped.
# =============================================================================

DISCORD_TOKEN = required_env("DISCORD_BOT_TOKEN", "Set in .env or as a deployment secret.")

DAYS_BACK = int(os.environ.get("AVANTI_DISCORD_DAYS", "90"))
ROLLING_DAYS = int(os.environ.get("AVANTI_DISCORD_ROLLING_DAYS", "90"))
OUT_PATH = datastore.path("channel_summaries")
CHANNEL_DIR = "discord_channels"  # data/tables/discord_channels/<channel_id>.parquet
FUNDRAISING_KEYWORDS = ("donor", "fundrais", "fr-")

MENTION_RE = re.compile(r"<@!?(\d+)>")
ROLE_MENTION_RE = re.compile(r"<@&(\d+)>")
CHANNEL_MENTION_RE = re.compile(r"<#(\d+)>")

def prior_summaries() -> dict[str, dict]:
    """Return existing summaries keyed by channel_id."""
    if not os.path.exists(OUT_PATH):
        return {}
    df = pd.read_parquet(OUT_PATH)
    return {str(r["channel_id"]): r.to_dict() for _, r in df.iterrows()}


async def fetch_all_fundraising():
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True
    intents.message_content = True

    client = discord.Client(intents=intents)
    out = []
    prior = prior_summaries()

    @client.event
    async def on_ready():
        try:
            for guild in client.guilds:
                print(f"Guild: {guild.name} (members cached: {len(guild.members)})", file=sys.stderr)

                def resolve_user(m, g=guild):
                    uid = int(m.group(1))
                    mem = g.get_member(uid)
                    return f"@{mem.display_name}" if mem else f"@user-{uid}"

                def resolve_role(m, g=guild):
                    rid = int(m.group(1))
                    r = g.get_role(rid)
                    return f"@{r.name}" if r else f"@role-{rid}"

                def resolve_channel(m, g=guild):
                    cid = int(m.group(1))
                    c = g.get_channel(cid)
                    return f"#{c.name}" if c else f"#channel-{cid}"

                def clean(text):
                    text = MENTION_RE.sub(resolve_user, text)
                    text = ROLE_MENTION_RE.sub(resolve_role, text)
                    text = CHANNEL_MENTION_RE.sub(resolve_channel, text)
                    return text

                targets = []
                for ch in guild.channels:
                    if not isinstance(ch, discord.TextChannel):
                        continue
                    cat = (ch.category.name if ch.category else "").lower()
                    if any(k in cat or k in ch.name.lower() for k in FUNDRAISING_KEYWORDS):
                        targets.append(ch)
                print(f"  fundraising channels: {len(targets)}", file=sys.stderr)

                cutoff = datetime.now(timezone.utc) - timedelta(days=DAYS_BACK)
                for i, ch in enumerate(targets, 1):
                    perms = ch.permissions_for(guild.me)
                    if not (perms.view_channel and perms.read_message_history):
                        print(f"  [{i}/{len(targets)}] skip (no read perms): #{ch.name}", file=sys.stderr)
                        continue

                    prior_row = prior.get(str(ch.id))
                    prior_latest = prior_row.get("latest_msg_ts") if prior_row else None
                    if prior_latest and pd.notna(prior_latest):
                        try:
                            prior_dt = pd.to_datetime(prior_latest, utc=True).to_pydatetime()
                        except Exception:
                            prior_dt = None
                    else:
                        prior_dt = None

                    # Incremental: pull only messages newer than what we already
                    # have, but never look back past the rolling window. First
                    # sight of a channel → full DAYS_BACK backfill.
                    after_dt = prior_dt if (prior_dt and prior_dt > cutoff) else cutoff

                    msgs = []
                    latest_ts = prior_dt
                    try:
                        async for msg in ch.history(after=after_dt, limit=None, oldest_first=True):
                            if msg.author.bot:
                                continue
                            content = clean(msg.content or "")
                            for att in msg.attachments:
                                content += f"\n  [attachment: {att.filename}]"
                            if not content.strip():
                                continue
                            msgs.append({
                                "message_id": str(msg.id),
                                "ts": msg.created_at.isoformat(),
                                "author": msg.author.display_name,
                                "content": content,
                            })
                            if latest_ts is None or msg.created_at > latest_ts:
                                latest_ts = msg.created_at
                    except discord.HTTPException as e:
                        print(f"  [{i}/{len(targets)}] FETCH FAILED #{ch.name}: {e}", file=sys.stderr)
                        continue

                    if prior_row is not None and not msgs:
                        print(f"  [{i}/{len(targets)}] skip (no new msgs): #{ch.name}", file=sys.stderr)
                        out.append({
                            "channel_id": str(ch.id),
                            "channel_name": ch.name,
                            "category": ch.category.name if ch.category else None,
                            "messages": [],
                            "reuse_prior": True,
                            "prior_row": prior_row,
                            "latest_msg_ts": prior_dt.isoformat() if prior_dt else None,
                        })
                        continue

                    print(f"  [{i}/{len(targets)}] pulled {len(msgs):4d} new msgs from #{ch.name}", file=sys.stderr)
                    out.append({
                        "channel_id": str(ch.id),
                        "channel_name": ch.name,
                        "category": ch.category.name if ch.category else None,
                        "messages": msgs,
                        "reuse_prior": False,
                        "prior_row": prior_row,
                        "latest_msg_ts": latest_ts.isoformat() if latest_ts else None,
                    })
        finally:
            await client.close()

    await client.start(DISCORD_TOKEN)
    return out


def _channel_path(channel_id: str) -> str:
    return datastore.path(f"{CHANNEL_DIR}/{channel_id}")


def _append_channel_rows(channel_id, channel_name, category, msgs: list[dict]) -> None:
    """Merge new messages into the per-channel rolling store, trimmed to the
    rolling window. This is L1 — the raw substrate the timeline is built from."""
    if not msgs:
        return
    df_new = pd.DataFrame([{
        "message_id": m["message_id"], "ts": m["ts"],
        "author": m["author"], "content": m["content"],
        "channel_id": str(channel_id), "channel_name": channel_name,
        "category": category,
    } for m in msgs])
    p = _channel_path(channel_id)
    Path(p).parent.mkdir(parents=True, exist_ok=True)
    if os.path.exists(p):
        df = pd.concat([pd.read_parquet(p), df_new], ignore_index=True)
        df = df.drop_duplicates(subset=["message_id"], keep="last")
    else:
        df = df_new
    cutoff = (datetime.now(timezone.utc) - timedelta(days=ROLLING_DAYS)).isoformat()
    df = df[df["ts"] >= cutoff].sort_values("ts")
    df.to_parquet(p, index=False)


def append_row(row: dict):
    df_new = pd.DataFrame([row])
    if os.path.exists(OUT_PATH):
        df_existing = pd.read_parquet(OUT_PATH)
        df_existing = df_existing[df_existing["channel_id"] != row["channel_id"]]
        df = pd.concat([df_existing, df_new], ignore_index=True)
    else:
        df = df_new
    df.to_parquet(OUT_PATH, index=False)


def run_batch_summarize():
    """Pull Discord + write channel_summaries as METADATA ONLY (no LLM).

    The per-channel raw messages (L1, via _append_channel_rows) feed
    account_events → reconcile (L4), which now produces the structured
    tasks/updates that a per-channel LLM summary used to. So this step keeps
    only the cheap channel metadata (name · msg_count · latest_ts) that the
    brief/dossiers/new-channel detection still need; the prose summary fields
    are left blank and sourced from account_tasks/account_updates downstream.
    """
    print("Phase 1: pulling messages from Discord...", file=sys.stderr)
    t0 = time.time()
    fetched = asyncio.run(fetch_all_fundraising())
    print(f"Phase 1 done in {time.time()-t0:.1f}s. {len(fetched)} channels.\n", file=sys.stderr)

    for i, ch in enumerate(fetched, 1):
        msgs = ch["messages"]
        if msgs and not ch.get("reuse_prior"):
            _append_channel_rows(ch["channel_id"], ch["channel_name"], ch.get("category"), msgs)
        if ch.get("reuse_prior"):
            msg_count = int((ch.get("prior_row") or {}).get("msg_count") or 0)
        else:
            msg_count = len(msgs)
        row = {
            "channel_id": ch["channel_id"],
            "channel_name": ch["channel_name"],
            "category": ch["category"],
            "msg_count": msg_count,
            "window_days": DAYS_BACK,
            "pulled_at": datetime.now(timezone.utc).isoformat(),
            "latest_msg_ts": ch.get("latest_msg_ts"),
            "next_steps_deadlines": "",
            "important_updates": "",
        }
        append_row(row)
        print(f"[{i}/{len(fetched)}] #{ch['channel_name']} ({msg_count} msgs)", file=sys.stderr)

    print(f"\nDone (metadata only). Output: {OUT_PATH}", file=sys.stderr)


