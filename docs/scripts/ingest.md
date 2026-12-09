# The daily ingest flow — Gmail · Discord

The **ingest phase** is the first thing the nightly pipeline does after pulling state from GCS. It is the only part of the run that reaches out to live external sources and pulls *new raw activity* into the data dir. Everything downstream (build, match, timeline, deliver) runs on what ingest leaves behind — nothing else fetches from Gmail or Discord. (Zoho Mail was retired in Oct 2026.)

It is **two independent steps**, run in order, each gated and each degrading gracefully (a source with no creds is skipped, not fatal):

| Pipeline step | Script | Pulls | Writes | Gated by |
|---|---|---|---|---|
| **1** | [`gmail_pull.py`](../../gmail_pull.py) | Recent Gmail threads, ~9 inboxes | `data/gmail_<user>_<YYYYMMDD>_p<NN>.json` | `SKIP_GMAIL` / mail creds present |
| **2** | [`ingest.py`](../../ingest.py) | Discord history, ~84 FR channels | `discord_channels/<id>.parquet` (L1) + `channel_summaries.parquet` (L2, **metadata only**) | `SKIP_DISCORD` |

Both run incrementally (`--since-last-run`): each pull only fetches what's newer than what's already on disk, so a nightly run is cheap and a first run backfills.

> **What ingest is *not*.** Donations (Chase / Stripe / Benevity / Razorpay / …) are **not** ingested here. They are uploaded or API-pulled **through the web app** on demand and reconciled separately (see [SCRIPTS.md → Donations](../SCRIPTS.md)). The Google Sheets pull was removed — the CRM web app is the source of truth.

---

## Step 1 — Mail (`gmail_pull.py`)

The pull writes one JSON shape (one "thread" → `messages[]`, each with `sender` / `sender_name` / `toRecipients` / `ccRecipients` / `subject` / `snippet` / `date` / `labelIds` / `viewing_user`), which downstream matching ([`link_profiles`](../../link_profiles.py)) reads.

**Auth (auto-detected, in order):**

*Gmail:*
**Per-user OAuth tokens** — `tokens/token_<user>.json` (written by the self-serve auth server; each staffer grants read-only access to their own inbox). No admin-level impersonation — see [PRIVACY.md](../../PRIVACY.md).

**Privacy filter:** drops private one-to-one mail. A message is kept only if it has **3+ distinct addresses** across From/To/Cc (`--min-people`, default 3). A 1:1 between two people is excluded; a third participant (extra recipient or Cc) keeps it. This is the core privacy guard — personal correspondence never enters the dataset. Only **metadata + snippet** is stored, never message bodies.

**What's pulled:**
- *Gmail* — `category:primary OR in:sent`, excluding draft/spam/trash.

**Incremental window:** with `--since-last-run` (how the pipeline calls them) each user resumes from `latest_existing_message_date − 2 days` (the 2-day overlap re-checks recently-threaded mail). First sight of a user → full `--days` window (default **30**). Output is per-user, per pull start day, paged (`_<YYYYMMDD>_p<NN>.json`; it was per month until Oct 2026, which made each nightly run delete the month's earlier mail); [`cleanup.py`](../../cleanup.py) deletes a dump once its newest message is over 90 days old, locally and from the GCS bucket (the pipeline pulls `data/` from GCS each run and push never deletes, so until Nov 2026 deleted dumps came back and the bucket held mail from April).

**Run standalone:**
```bash
python gmail_pull.py --since-last-run            # all discovered users, incremental
python gmail_pull.py --user a@example.org --days 60   # one mailbox, DWD mode
```

---

## Step 2 — Discord (`ingest.py`, `run_batch_summarize`)

Pulls recent messages from every fundraising Discord channel into a per-channel rolling parquet. **This step does no LLM work** — it writes raw messages (L1) and channel *metadata* (L2). The prose timeline/tasks that used to live here were moved downstream to [`reconcile`](../../reconcile.py) (`account_tasks` / `account_updates`, L4), which reads the L1 messages via [`account_events`](../../account_events.py) (L3).

**Two layers it produces:**
- **L1** — `data/tables/discord_channels/<channel_id>.parquet`: raw messages (`message_id` · `ts` · `author` · `content` · channel metadata), deduped by `message_id`, trimmed to the rolling window. **This is the substrate the unified timeline (L3) is built from.**
- **L2** — `channel_summaries.parquet`: one row per channel of **metadata only** — `channel_id` · `channel_name` · `category` · `msg_count` · `window_days` · `pulled_at` · `latest_msg_ts`. The `next_steps_deadlines` / `important_updates` columns still exist but are written **blank** (kept for schema stability; the real content is sourced from `account_tasks` / `account_updates`). This row feeds new-channel detection and the brief/dossier joins.

**Two phases:**

1. **Pull (one Discord session).** Connects as the bot, walks every guild, selects channels whose **name or category** contains one of `FUNDRAISING_KEYWORDS = ("donor", "fundrais", "fr-")`. Channels without read perms are skipped.
   - **Incremental** — pulls only messages newer than the prior run's `latest_msg_ts`, but never older than the rolling cutoff. First sight of a channel → full `AVANTI_DISCORD_DAYS` (default **90**) backfill.
   - Bot/empty messages skipped; attachments noted as `[attachment: <name>]`; Discord `<@id>` / `<@&id>` / `<#id>` mentions resolved to readable `@name` / `#channel`.
   - Channels with **no new messages** are flagged `reuse_prior` — their existing L2 metadata row is kept as-is.

2. **Write (synchronous).** New messages are appended to the channel's L1 parquet (deduped, trimmed to `AVANTI_DISCORD_ROLLING_DAYS`, default **90**), and the L2 metadata row is rewritten.

Idempotent: re-running only re-pulls channels with genuinely new messages.

**Run standalone:**
```bash
python -c "import ingest; ingest.run_batch_summarize()"
```

---

## Configuration

| Env var | Default | Applies to | Purpose |
|---|---|---|---|
| `SKIP_GMAIL` / `SKIP_DISCORD` | — | pipeline gates | Skip a source for a run |
| `DISCORD_BOT_TOKEN` | — (required for step 2) | Discord | Bot auth |
| `AVANTI_DISCORD_DAYS` | `90` | Discord | First-sight backfill window |
| `AVANTI_DISCORD_ROLLING_DAYS` | `90` | Discord | L1 rolling-window retention |
| `--days` (mail) | `30` | Gmail | First-sight mail window |
| `--min-people` (mail) | `3` | Gmail | Privacy filter threshold |

Mail auth files (`service_account.json`, `tokens/*.json`, `credentials.json`) are **gitignored** — see [PRIVACY.md](../../PRIVACY.md), [SETUP_GMAIL.md](../../SETUP_GMAIL.md).

---

*Part of the per-script docs. See [SCRIPTS.md](../SCRIPTS.md) for the full module map, [LLM_PROMPTS.md](../LLM_PROMPTS.md) for every model call, and [../../README.md](../../README.md) for the overall flow.*
