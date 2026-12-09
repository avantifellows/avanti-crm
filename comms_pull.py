"""Comms Streams — pull field-update + photo posts from Discord.

A thin Discord twin (cf. calendar_pull): the nightly pipeline runs this to keep
`comms_posts` fresh — one row per human post in the watched channels, carrying
its text and the URLs of any image attachments (a post with no image is kept only from
#student-stories, for student_stories.py — see TEXT_CHANNELS). The web app (server.getCommsStream)
matches each post to a cost centre (and through it, a grant) at read time and
renders the feed.

Watched channels are listed by NAME in EXPLICIT_CHANNELS / SHARE_CHANNELS below
(Discord channel ids are never used) — add a name there as more streams come online.

Volume is tiny (~40 posts/30d), so each run does a full replace over a rolling
window rather than incremental bookkeeping — simplest thing that works.

Durable images: Discord CDN URLs are signed and expire (~24h), so every image is stored at
pull time, while the URL is fresh: the full-size original in GCS (`comms-photos/<photo_id>`,
media_library) and a 400px preview (`comms-thumbs/<photo_id>.jpg`, comms_thumbs). The photo id
is `dc-<Discord attachment id>`. Until Nov 2026 each image was uploaded to Google Drive
instead and its Drive file id was the photo id; those ids stay valid, and the Drive folders
(Fundraising / 06 · Comms & Brand / Field Photos) are a frozen archive. See media_library.py
for why Drive stopped.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timedelta, timezone

import discord
import pandas as pd
from dotenv import load_dotenv
from constants import secret_path

# override=False: the environment wins. On the VM it holds Secret Manager's current values
# (vm/vm_secrets.py); a stale .env must never replace them: in the web app an override put a
# pre-rotation WEB_OAUTH_CLIENT_JSON back, and every Gmail token refresh failed (Nov 2026). Locally .env still
# fills in whatever the shell doesn't set.
load_dotenv(secret_path(".env"), override=False)

import comms_thumbs
import media_library
import datastore
import discord_io
from llm_utils import required_env

TOKEN = required_env("DISCORD_BOT_TOKEN", "Set in .env or as a deployment secret.")

def _drive():
    import httplib2
    import google_auth_httplib2
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    sa = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    scope = ["https://www.googleapis.com/auth/drive"]
    if sa:
        creds = service_account.Credentials.from_service_account_info(json.loads(sa), scopes=scope)
    else:
        creds = service_account.Credentials.from_service_account_file(secret_path("service_account.json"), scopes=scope)
    # Per-request SOCKET TIMEOUT (120s). Without it a hung Drive call blocks forever
    # inside the sync client (the deep-history re-pull once froze for hours on one).
    # Only the end-of-run thumbnail backfill reads Drive now, for photos posted before
    # GCS originals (Nov 2026); nothing is uploaded to it any more.
    authed = google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=120))
    return build("drive", "v3", http=authed, cache_discovery=False)


# Which channels feed the Field stream. Within these we keep ONLY image-bearing
# posts (except TEXT_CHANNELS, below); the LLM classifier (server.classifyCommsPosts) then flags genuine field
# updates vs chit-chat. Three buckets:
#   - EXPLICIT_CHANNELS: the field/updates channels by exact name.
#   - SHARE_CHANNELS: the "Share" category MINUS obvious chatter
#     (memes/random/vacations) — listed by name so the prior-post re-filter (which
#     only has the stored channel string, no category) works too.
#   - FR_KEYWORDS: the donor/fundraising channels (the "…-fr-…" convention).
# EXCLUDE_CHANNELS always wins (e.g. the bot's own output channel).
EXPLICIT_CHANNELS = {"field-photos", "updates", "field-visits-and-events",
                     "chalo-school-chalein"}
SHARE_CHANNELS = {
    "anime-manga", "books-and-reports", "celebrations", "events", "fitness", "food",
    "general", "introductions", "music-and-movies", "new-learning", "photography",
    "program-updates", "science-curiosity-links", "student-stories", "talents-and-hobbies",
    "thanks", "volunteers",
}
FR_KEYWORDS = ("fr-", "fundrais", "donor")
EXCLUDE_CHANNELS = {"fundraising-crm-bot", "memes", "random", "vacations-and-leaves-photos-welcome"}
DAYS = int(os.environ.get("AVANTI_COMMS_DAYS", "365"))
# Channels whose TEXT-ONLY posts are kept too. A #student-stories post is a story whether or not
# it carries a photo, and student_stories.py reads it from here. Only here: a text-only post
# elsewhere is chatter, and the Field stream (server._comms_posts) shows photo posts only.
# A reply shorter than TEXT_MIN_LEN ("Congrats!") is not a story.
TEXT_CHANNELS = {"student-stories"}
TEXT_MIN_LEN = 40


def _base(channel_name: str) -> str:
    # normalize: drop a leading '#' and any '›thread' suffix so both ch.name (from the
    # live guild) and the stored "#chan›thread" (prior-post re-filter) match. (Also fixes
    # a latent bug where "#field-photos" never matched EXPLICIT due to the '#'.)
    return (channel_name or "").lstrip("#").split("›")[0].strip().lower()


def _watched(channel_name: str) -> bool:
    n = _base(channel_name)
    if n in EXCLUDE_CHANNELS:
        return False
    if n in EXPLICIT_CHANNELS or n in SHARE_CHANNELS:
        return True
    return any(k in n for k in FR_KEYWORDS)


def _image_attachments(msg):
    """The photos on a post. Predicate lives in discord_io so it can be tested
    without this module's import-time DISCORD_BOT_TOKEN."""
    return [a for a in msg.attachments if discord_io.is_image_attachment(a)]


def _store_thumb(fid, data):
    """The Field stream's 400px preview, made now from the bytes already downloaded, so the
    web app never has to fetch the original from Drive to show it (see comms_thumbs). A
    failure is logged and left to the end-of-run backfill; it never drops the photo."""
    try:
        comms_thumbs.push(fid, data)
    except Exception as e:  # noqa: BLE001
        print(f"    thumbnail fail {fid}: {type(e).__name__}: {e}", file=sys.stderr)


def _backfill_thumbs(rows) -> dict:
    """Make the GCS thumbnail for every stored photo that still lacks one (posts mirrored
    before thumbnails were made at ingest, or whose ingest-time store failed), capped per
    run by AVANTI_COMMS_THUMB_BACKFILL. Made from the GCS original, or from Drive for a
    photo posted before originals were kept. Runs here, in the cron process — never in the
    web app's request path."""
    ids = [i for r in rows for i in _json_ids(r.get("photo_file_ids"))]
    svc = _drive()
    return comms_thumbs.backfill(ids, lambda fid: media_library.original_bytes(fid, svc))


def _json_ids(v) -> list:
    try:
        out = json.loads(v or "[]")
    except (TypeError, ValueError):
        return []
    return [str(x) for x in out if x] if isinstance(out, list) else []


def _text_row(m, channel_name):
    """The row for a post with no image, or None. Kept only in TEXT_CHANNELS, and only when the
    text is long enough to be a story. It is not added to the run's skip set (no photo ids), so
    the LOOKBACK_DAYS rewind re-reads it and an edit to the post is picked up."""
    text = discord_io.clean_post_text(m.content)
    if _base(channel_name) not in TEXT_CHANNELS or len(text) < TEXT_MIN_LEN:
        return None
    return {"post_id": str(m.id), "channel": channel_name, "ts": m.created_at.isoformat(),
            "author": m.author.display_name, "text": text,
            "photo_urls": "[]", "photo_file_ids": "[]", "n_photos": 0}


async def _mirror_post(m, channel_name):
    """Store a post's images (original + preview, in GCS) and return its row, or None when
    it has no image that could be stored. A photo whose original can't be stored is left
    out of the row rather than kept with nothing behind it; if that empties the row, the
    post is not marked read, so the next run (LOOKBACK_DAYS rewind) tries it again with a
    fresh Discord URL. A post with no image at all is kept only in TEXT_CHANNELS (_text_row)."""
    atts = _image_attachments(m)
    if not atts:
        return _text_row(m, channel_name)
    ids = []
    for a in atts:
        data = None
        for attempt in range(3):
            try:
                data = await a.read()                   # Discord URL still valid mid-fetch
                break
            except Exception as e:  # noqa: BLE001
                print(f"    read retry {attempt + 1} {a.filename}: {e}", file=sys.stderr)
        if data is None:
            continue
        pid = media_library.discord_photo_id(a.id)
        try:
            if not media_library.store_original(pid, data):
                print(f"    {pid}: GCS is not writable here — photo not stored", file=sys.stderr)
                continue
        except Exception as e:  # noqa: BLE001
            print(f"    original store fail {pid}: {type(e).__name__}: {e}", file=sys.stderr)
            continue
        ids.append(pid)
        _store_thumb(pid, data)
    if not ids:
        return None
    return {
        "post_id": str(m.id), "channel": channel_name, "ts": m.created_at.isoformat(),
        "author": m.author.display_name, "text": discord_io.clean_post_text(m.content),
        "photo_urls": "[]", "photo_file_ids": json.dumps(ids), "n_photos": len(ids),
    }


async def _drain(source, after_for, label, skip, rows):
    """Iterate one channel/thread's history; store each new photo post.

    `after_for(label)` gives this source its own resume point — see _after_for.
    """
    n = 0
    try:
        async for m in source.history(after=after_for(label), limit=None, oldest_first=True):
            if m.author.bot or str(m.id) in skip:
                continue
            row = await _mirror_post(m, label)
            if row:
                rows.append(row)
                skip.add(row["post_id"])
                n += 1
    except discord.HTTPException as e:
        print(f"  {label}: fetch failed: {e}", file=sys.stderr)
    if n:
        print(f"  {label}: {n} posts", file=sys.stderr)


# Per-channel cap. Raised 300 → 600 because the channels that lost days were the
# BUSIEST ones (a campaign channel posting ~100 photos a day, each its own Drive
# upload at the time), which is the shape a 5-minute budget would produce. That is a hypothesis
# from which days went missing, not a measured cause — the run does not record how
# long each channel took. It is env-overridable, and with the self-healing cursor a
# timeout now costs a retry rather than the data.
CHANNEL_TIMEOUT = int(os.environ.get("AVANTI_COMMS_CHANNEL_TIMEOUT", "600"))
ARCHIVED_LIMIT = int(os.environ.get("AVANTI_COMMS_ARCHIVED_LIMIT", "200"))     # archived threads/channel
LOOKBACK_DAYS = int(os.environ.get("AVANTI_COMMS_LOOKBACK_DAYS", "10"))        # cursor rewind (see _after_for)


def _after_for(label: str, latest_by_label: dict, window: datetime,
               lookback: timedelta) -> datetime:
    """Where to resume reading ONE channel or thread.

    Per label, and always rewound by `lookback`. Both halves are load-bearing, and
    the old single global cursor had neither, which is how the campaign channel
    ended up with 2-3 September missing while 1 and 4 September were present:

    - PER LABEL, because a global "newest post stored anywhere" cursor is advanced
      by whichever channel is busiest. A channel that times out (CHANNEL_TIMEOUT
      skips the rest of it) or errors is then resumed from a point AFTER the posts
      it never read, so its gap is sealed permanently.
    - REWOUND, because a run that dies between the checkpoint and the next channel
      leaves the same hole. Re-reading a few days each night is what makes a failed
      night self-healing rather than permanent data loss.

    Re-reading costs almost nothing: `skip` drops already-stored posts in _drain
    before any attachment download or upload happens.
    """
    latest = str(latest_by_label.get(label) or "")
    if not latest:
        return window                     # never seen this channel/thread → whole window
    try:
        return max(window, datetime.fromisoformat(latest) - lookback)
    except ValueError:                    # unparseable stored ts → re-read rather than skip
        return window


async def _fetch(after_for, skip, checkpoint=None, failed=None) -> list[dict]:
    """Fetch photo posts from every watched channel AND its threads (active +
    archived). `skip` = post_ids already mirrored. Each channel is time-boxed
    (CHANNEL_TIMEOUT) so one slow channel can't stall the whole run, and
    `checkpoint(rows)` is called after each channel so progress is durable."""
    intents = discord.Intents.default()
    intents.guilds = True
    intents.message_content = True
    client = discord.Client(intents=intents)
    rows: list[dict] = []

    async def do_channel(ch):
        if isinstance(ch, discord.TextChannel):
            await _drain(ch, after_for, f"#{ch.name}", skip, rows)
        threads = list(getattr(ch, "threads", []) or [])
        try:
            async for t in ch.archived_threads(limit=ARCHIVED_LIMIT):
                threads.append(t)
        except (discord.HTTPException, AttributeError) as e:
            print(f"  #{ch.name}: archived threads: {e}", file=sys.stderr)
        for t in threads:
            await _drain(t, after_for, f"#{ch.name}›{t.name}", skip, rows)

    @client.event
    async def on_ready():
        try:
            for guild in client.guilds:
                for ch in guild.channels:
                    if not isinstance(ch, (discord.TextChannel, discord.ForumChannel)):
                        continue
                    if not _watched(ch.name):
                        continue
                    perms = ch.permissions_for(guild.me)
                    if not (perms.view_channel and perms.read_message_history):
                        continue
                    t0 = time.monotonic()
                    try:
                        await asyncio.wait_for(do_channel(ch), timeout=CHANNEL_TIMEOUT)
                        # Log the cost of every channel, not just the ones that blow up.
                        # Which channel is approaching the cap is the number that would
                        # have identified this failure months ago; nothing recorded it.
                        el = time.monotonic() - t0
                        if el > CHANNEL_TIMEOUT * 0.5:
                            print(f"  #{ch.name}: took {el:.0f}s of the {CHANNEL_TIMEOUT}s budget",
                                  file=sys.stderr)
                    except asyncio.TimeoutError:
                        print(f"  #{ch.name}: TIMED OUT after {CHANNEL_TIMEOUT}s — skipping rest",
                              file=sys.stderr)
                        if failed is not None:
                            failed.append(f"#{ch.name} (timeout)")
                    except Exception as e:  # noqa: BLE001
                        print(f"  #{ch.name}: error {type(e).__name__}: {e}", file=sys.stderr)
                        if failed is not None:
                            failed.append(f"#{ch.name} ({type(e).__name__})")
                    if checkpoint:
                        checkpoint(rows)                 # durable progress after each channel
        finally:
            await client.close()

    await client.start(TOKEN)
    return rows


_COLS = ["post_id", "channel", "ts", "author", "text", "photo_urls", "photo_file_ids", "n_photos"]


def pull(full: bool = False) -> int:
    """Pull photo posts (main channels + threads), store images in GCS, merge
    into comms_posts (dedup by post_id), trim to the rolling DAYS window. Default
    is incremental — each channel and thread resumes from its OWN newest stored
    post, rewound by LOOKBACK_DAYS so a failed or timed-out night is picked up on
    the next run instead of leaving a permanent hole (see _after_for). `full=True`
    rescans the whole window. Already-stored posts are skipped (no re-download).
    Returns total row count."""
    prior = []
    if datastore.exists("comms_posts"):
        prior = datastore.read("comms_posts").fillna("").to_dict("records")
    window = datetime.now(timezone.utc) - timedelta(days=DAYS)

    # Newest stored post PER channel/thread label. The stored `channel` string is
    # the same label _drain reads with ("#chan", "#chan›thread"), so this maps
    # straight onto the sources.
    latest_by_label: dict = {}
    for r in prior:
        label, ts = str(r.get("channel") or ""), str(r.get("ts") or "")
        if label and ts > latest_by_label.get(label, ""):
            latest_by_label[label] = ts
    lookback = timedelta(days=LOOKBACK_DAYS)
    after_for = ((lambda label: window) if full
                 else (lambda label: _after_for(label, latest_by_label, window, lookback)))

    skip = {str(p.get("post_id")) for p in prior
            if (p.get("photo_file_ids") or "").strip() not in ("", "[]")}   # already mirrored
    base = {str(p.get("post_id")): {k: p.get(k) for k in _COLS}
            for p in prior if _watched(p.get("channel"))}      # drop posts from de-listed channels

    def _persist(rows):
        """Merge fresh rows over the prior set, trim to the window, write parquet.
        Called after every channel so an interrupted run keeps its progress."""
        by_id = dict(base)
        for r in rows:
            by_id[r["post_id"]] = r
        df = pd.DataFrame(list(by_id.values()), columns=_COLS)
        df = df[df["ts"] >= window.isoformat()].sort_values("ts")
        datastore.write(df, "comms_posts")
        return len(df)

    failed: list = []
    fresh = asyncio.run(_fetch(after_for, skip, checkpoint=_persist, failed=failed))
    total = _persist(fresh)
    _backfill_thumbs(datastore.read("comms_posts").fillna("").to_dict("records"))
    print(f"comms_posts: {total} rows ({len(fresh)} new, full={full}, "
          f"lookback={LOOKBACK_DAYS}d)", file=sys.stderr)
    # Say it plainly. A channel that times out every night would otherwise catch up
    # silently-never, and the run would still look like a success in the cron log.
    if failed:
        print(f"WARNING: {len(failed)} channel(s) did not finish this run — "
              f"{', '.join(failed)}. The next run rewinds {LOOKBACK_DAYS}d and retries; "
              f"if the same channel keeps appearing here, raise "
              f"AVANTI_COMMS_CHANNEL_TIMEOUT (currently {CHANNEL_TIMEOUT}s).",
              file=sys.stderr)
    return total


if __name__ == "__main__":
    if "--thumbs-only" in sys.argv:   # one-off catch-up: AVANTI_COMMS_THUMB_BACKFILL=5000 … --thumbs-only
        _backfill_thumbs(datastore.read("comms_posts").fillna("").to_dict("records"))
    else:
        pull(full="--full" in sys.argv)
