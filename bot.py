"""Read-only Discord slash-command bot for the Avanti CRM.

Two responsibilities:
  1. SLASH COMMANDS — authorized staff run `/donor <name>` and
     `/contact <name>` (both with autocomplete) to retrieve what the
     pipeline knows. Purely read-only: no writes, no LLM, no chat.
  2. PASSIVE LISTEN — every fundraising-channel message is logged to
     data/discord_raw_<date>.parquet so the daily pipeline
     (extract_actions, batch_summarize) can process it.

Everything is served from in-memory caches of the pipeline's parquet
outputs (accounts, contacts, account_brief, donor_log), refreshed in the
background. Cloud Run service, --min-instances=1 (persistent websocket).
"""

import asyncio
import logging
import os
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import discord
import pandas as pd
from discord import app_commands
from dotenv import load_dotenv

# override=False: the environment wins. On the VM it holds Secret Manager's current values
# (vm/vm_secrets.py); a stale .env must never replace them: in the web app an override put a
# pre-rotation WEB_OAUTH_CLIENT_JSON back, and every Gmail token refresh failed (Nov 2026). Locally .env still
# fills in whatever the shell doesn't set.
load_dotenv(override=False)

from llm_utils import required_env

import formatting
import gcs_sync
import search
import datastore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("bot")

ACCOUNTS_PARQUET = datastore.path("accounts")
CONTACTS_PARQUET = datastore.path("contacts")
BRIEF_PARQUET = datastore.path("account_brief")
# ---------------- authorized users ----------------

def load_authorized() -> dict[int, str]:
    """Discord ID → staff slug. Only these users may run slash commands.

    The pairs name real staff, so they are private org config (org_config.py, key
    `bot_authorized_discord`, {"<discord user id>": "<staff email slug>"}), not a file in
    this repo. Empty config → nobody is authorized, and the bot says so in its log."""
    import org_config
    out: dict[int, str] = {}
    for uid, slug in (org_config.get("bot_authorized_discord", {}) or {}).items():
        try:
            out[int(uid)] = str(slug).strip()
        except ValueError:
            log.warning("bot_authorized_discord: %r is not a Discord user id; skipped", uid)
    if not out:
        log.warning("bot_authorized_discord is empty: no users authorized")
    return out


# ---------------- parquet cache (stale-while-revalidate) ----------------

def _safe_read_parquet(path: str) -> pd.DataFrame:
    if not Path(path).exists():
        return pd.DataFrame()
    try:
        return pd.read_parquet(path)
    except (TypeError, ValueError) as e:
        log.warning("dtype mismatch reading %s (%s) — pyarrow fallback", path, e)
        try:
            import pyarrow.parquet as pq
            return pq.read_table(path).to_pandas(types_mapper=None)
        except Exception as e2:
            log.error("failed to read %s: %s", path, e2)
            return pd.DataFrame()


_DF_CACHE: dict[str, tuple[float, pd.DataFrame]] = {}
_DF_CACHE_TTL_SEC = 300
_DF_REFRESHING: set[str] = set()
_DF_CACHE_LOCK = threading.Lock()


def _do_read_parquet_and_cache(path: str) -> pd.DataFrame:
    df = _safe_read_parquet(path)
    with _DF_CACHE_LOCK:
        _DF_CACHE[path] = (time.time(), df)
        _DF_REFRESHING.discard(path)
    log.info("parquet cache: loaded %s (%d rows)", path, len(df))
    return df


def _refresh_in_background(path: str) -> None:
    with _DF_CACHE_LOCK:
        if path in _DF_REFRESHING:
            return
        _DF_REFRESHING.add(path)
    threading.Thread(target=_do_read_parquet_and_cache, args=(path,), daemon=True).start()


def get_df_cached(path: str) -> pd.DataFrame:
    """Return cached DataFrame; refresh in background if stale. Never blocks
    the event loop except on the first-ever (startup) load."""
    now = time.time()
    entry = _DF_CACHE.get(path)
    mtime = Path(path).stat().st_mtime if Path(path).exists() else 0
    if entry is None:
        return _do_read_parquet_and_cache(path)
    cached_at, df = entry
    if (now - cached_at >= _DF_CACHE_TTL_SEC) or (cached_at < mtime):
        _refresh_in_background(path)
    return df


def warm_df_cache() -> None:
    for path in (ACCOUNTS_PARQUET, CONTACTS_PARQUET, BRIEF_PARQUET):
        get_df_cached(path)


# ---------------- formatting ----------------

def _fmt_money(v) -> str:
    return formatting.rupees(v)


def _val(d: dict, key: str, default: str = "—") -> str:
    v = d.get(key)
    if v is None or (isinstance(v, float) and pd.isna(v)) or v == "" or (isinstance(v, str) and v.lower() == "nan"):
        return default
    return str(v)


def build_donor_embed(account_id: str) -> discord.Embed:
    accounts = get_df_cached(ACCOUNTS_PARQUET)
    brief = get_df_cached(BRIEF_PARQUET)

    acc = search.get_account(account_id, accounts) or {}
    b = {}
    if not brief.empty:
        hit = brief[brief["account_id"] == account_id]
        if not hit.empty:
            b = hit.iloc[0].to_dict()

    name = _val(b, "account_name") if b else _val(acc, "account_name")
    embed = discord.Embed(title=f"🏛️ {name}", color=0x2b6cb0)

    embed.add_field(name="Type", value=_val(b or acc, "type") if b else _val(acc, "account_type"), inline=True)
    embed.add_field(name="FR POC", value=_val(b or acc, "fr_poc") if b else _val(acc, "fr_poc_initials"), inline=True)
    embed.add_field(name="Status", value=_val(b, "committed") if b else _val(acc, "committed_status"), inline=True)

    if b:
        embed.add_field(name="FY26 grant", value=_fmt_money(b.get("fy26_grant")), inline=True)
        embed.add_field(name="FY27 grant", value=_fmt_money(b.get("fy27_grant")), inline=True)
        embed.add_field(name="Contacts", value=_val(b, "n_contacts", "0"), inline=True)
        embed.add_field(name="Emails (30d)", value=_val(b, "n_emails_30d", "0"), inline=True)
        embed.add_field(name="Last email", value=_val(b, "last_email"), inline=True)
        if _val(b, "domain") != "—":
            embed.add_field(name="Domain", value=_val(b, "domain"), inline=True)
        ns = _val(b, "discord_next_steps")
        if ns != "—":
            embed.add_field(name="Next steps (Discord)", value=ns[:1024], inline=False)
        up = _val(b, "discord_updates")
        if up != "—":
            embed.add_field(name="Recent updates (Discord)", value=up[:1024], inline=False)

    # Recent structured history from donor_log, if present
    hist = _recent_history(account_id)
    if hist:
        embed.add_field(name="Recent log", value=hist[:1024], inline=False)

    embed.set_footer(text=f"{account_id} · read-only · data from last pipeline run")
    return embed


def _recent_history(account_id: str, limit: int = 5) -> str:
    # Recent structured updates now come from the L4 reconcile store
    # (account_updates), not donor_log.
    df = get_df_cached(datastore.path("account_updates"))
    if df.empty or "account_id" not in df.columns:
        return ""
    sub = df[df["account_id"] == account_id]
    if sub.empty:
        return ""
    sub = sub.sort_values("ts", ascending=False).head(limit)
    lines = []
    for _, r in sub.iterrows():
        ts = str(r.get("ts", ""))[:10]
        contact = str(r.get("contact", "")).strip()
        who = f" ({contact})" if contact else ""
        content = str(r.get("text", ""))[:120]
        lines.append(f"• [{ts}] {content}{who}")
    return "\n".join(lines)


def build_contact_embed(contact_id: str) -> discord.Embed:
    contacts = get_df_cached(CONTACTS_PARQUET)
    accounts = get_df_cached(ACCOUNTS_PARQUET)
    c = search.get_contact(contact_id, contacts) or {}

    name = _val(c, "full_name")
    embed = discord.Embed(title=f"👤 {name}", color=0x2f855a)
    embed.add_field(name="Email", value=_val(c, "primary_email"), inline=True)
    embed.add_field(name="Org", value=_val(c, "organisation"), inline=True)
    embed.add_field(name="Title", value=_val(c, "job_title"), inline=True)

    acc_id = c.get("account_id")
    if acc_id is not None and not (isinstance(acc_id, float) and pd.isna(acc_id)) and str(acc_id) not in ("", "nan"):
        acc = search.get_account(str(acc_id), accounts) or {}
        embed.add_field(name="Linked donor", value=_val(acc, "account_name"), inline=False)

    for label, key in (("Phone", "phone"), ("Region", "city_region"),
                       ("Priority", "priority"), ("Total donations", "total_donations_till_date")):
        v = _val(c, key)
        if v != "—":
            embed.add_field(name=label, value=(_fmt_money(c.get(key)) if key == "total_donations_till_date" else v), inline=True)

    # Personal context (birthdays, interests, etc.) — append-only side table
    personal = _personal_context(contact_id)
    if personal:
        embed.add_field(name="Personal context", value=personal[:1024], inline=False)

    notes = _val(c, "notes")
    if notes != "—":
        embed.add_field(name="Notes", value=notes[:1024], inline=False)

    embed.set_footer(text=f"{contact_id} · read-only")
    return embed


def _personal_context(contact_id: str) -> str:
    try:
        import contact_personal
        rec = contact_personal.get(contact_id)
    except Exception:
        return ""
    if not rec:
        return ""
    skip = {"contact_id", "account_id", "full_name", "updated_at", "updated_by"}
    bits = [f"**{k}**: {v}" for k, v in rec.items() if v and k not in skip]
    return " · ".join(bits)


# ---------------- health server (Cloud Run probe) ----------------

class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *args, **kwargs):
        pass


def _start_health_server():
    port = int(os.environ.get("PORT", "8080"))
    srv = HTTPServer(("0.0.0.0", port), _HealthHandler)
    log.info("health endpoint listening on :%d", port)
    srv.serve_forever()


def _hydrate_state_from_gcs() -> None:
    """Cloud Run instances are ephemeral — pull current pipeline state at startup."""
    if not os.environ.get("AVANTI_GCS_BUCKET"):
        return
    for name in (datastore.path("accounts"), datastore.path("contacts"), datastore.path("account_brief"),
                 datastore.path("donor_log"), datastore.path("open_questions")):
        gcs_sync.pull_file(name)
    log.info("hydrated pipeline state from GCS")


# ---------------- client construction ----------------

def _build_client(authorized: dict[int, str]) -> discord.Client:
    # Slash commands use interactions, not message content — so we do NOT request the
    # privileged message_content intent (it made the bot receive/ingest every message and
    # drove the retired auto-ack + raw-capture; removed).
    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True

    client = discord.Client(intents=intents)
    tree = app_commands.CommandTree(client)

    def _authorized(interaction: discord.Interaction) -> bool:
        return interaction.user.id in authorized

    @client.event
    async def on_ready():
        try:
            synced = await tree.sync()
            log.info("logged in as %s (id=%s); synced %d slash command(s)",
                     client.user, client.user.id, len(synced))
        except Exception as e:
            log.exception("slash sync failed: %s", e)

    # No on_message handler: the crm-bot reply loop + passive raw-capture are retired
    # (the field stream now comes from comms_pull). The bot is slash-command only, so it
    # neither replies to nor ingests channel messages.

    # ---- /donor ----
    @tree.command(name="donor", description="Look up a donor account (read-only)")
    @app_commands.describe(name="Start typing a donor name")
    async def donor_cmd(interaction: discord.Interaction, name: str):
        if not _authorized(interaction):
            await interaction.response.send_message("You're not on the authorized staff list.", ephemeral=True)
            return
        accounts = get_df_cached(ACCOUNTS_PARQUET)
        # `name` may be an account_id (from autocomplete) or free text.
        acc = search.get_account(name, accounts)
        if acc is None:
            matches = search.search_accounts(name, accounts, limit=1)
            if not matches:
                await interaction.response.send_message(f"No donor matching **{name}**.", ephemeral=True)
                return
            account_id = matches[0]["account_id"]
        else:
            account_id = name
        try:
            embed = await asyncio.to_thread(build_donor_embed, account_id)
            await interaction.response.send_message(embed=embed)
        except Exception as e:
            log.exception("donor_cmd failed: %s", e)
            await interaction.response.send_message(f"🔴 error: `{type(e).__name__}`", ephemeral=True)

    @donor_cmd.autocomplete("name")
    async def donor_autocomplete(interaction: discord.Interaction, current: str):
        accounts = get_df_cached(ACCOUNTS_PARQUET)
        matches = search.search_accounts(current, accounts, limit=25)
        return [app_commands.Choice(name=m["account_name"][:100], value=m["account_id"]) for m in matches]

    # ---- /contact ----
    @tree.command(name="contact", description="Look up a contact / person (read-only)")
    @app_commands.describe(name="Start typing a name or email")
    async def contact_cmd(interaction: discord.Interaction, name: str):
        if not _authorized(interaction):
            await interaction.response.send_message("You're not on the authorized staff list.", ephemeral=True)
            return
        contacts = get_df_cached(CONTACTS_PARQUET)
        c = search.get_contact(name, contacts)
        if c is None:
            matches = search.search_contacts(name, contacts, limit=1)
            if not matches:
                await interaction.response.send_message(f"No contact matching **{name}**.", ephemeral=True)
                return
            contact_id = matches[0]["contact_id"]
        else:
            contact_id = name
        try:
            embed = await asyncio.to_thread(build_contact_embed, contact_id)
            await interaction.response.send_message(embed=embed)
        except Exception as e:
            log.exception("contact_cmd failed: %s", e)
            await interaction.response.send_message(f"🔴 error: `{type(e).__name__}`", ephemeral=True)

    @contact_cmd.autocomplete("name")
    async def contact_autocomplete(interaction: discord.Interaction, current: str):
        contacts = get_df_cached(CONTACTS_PARQUET)
        matches = search.search_contacts(current, contacts, limit=25)
        out = []
        for m in matches:
            label = m["full_name"] or m["primary_email"] or m["contact_id"]
            if m.get("organisation"):
                label = f"{label} · {m['organisation']}"
            out.append(app_commands.Choice(name=label[:100], value=m["contact_id"]))
        return out

    return client


async def run_bot():
    """Start the Discord bot on the *current* event loop, so it can be
    co-hosted with the FastAPI web app (web schedules this as a background
    task). Token is read lazily here, not at import."""
    token = required_env("DISCORD_BOT_TOKEN")
    _hydrate_state_from_gcs()
    warm_df_cache()
    authorized = load_authorized()
    log.info("loaded %d authorized Discord IDs", len(authorized))
    client = _build_client(authorized)
    await client.start(token, reconnect=True)


def main():
    """Standalone entrypoint (when bot runs as its own Cloud Run service)."""
    threading.Thread(target=_start_health_server, daemon=True).start()
    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
