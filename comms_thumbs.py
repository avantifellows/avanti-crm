"""Field-stream photo thumbnails: made where the bytes already are, kept in GCS.

Why this module exists (Nov 2026). The Field stream's photo tiles went grey: the page
rendered, but its images never finished loading and getCommsStream itself started timing
out at Cloudflare (524). Half the photos (about 2,200 of 4,400, including every post since
late September) had no cached thumbnail, because nothing made one ahead of time. The web
process made it on first view instead: download the full-size original from Drive, resize
it, store it. That took 10-36 s per photo on the VM, it ran on the same small thread pool
every RPC uses, and it went through one shared Drive client with no socket timeout. A page
of uncached photos therefore filled the pool, and every other image (even ones already in
cache) and every RPC queued behind them.

The fix is to stop making thumbnails in the request path:
  - `push` makes one from bytes already in hand. comms_pull calls it the moment it has
    downloaded a Discord attachment, so a new post's thumbnail exists before anyone opens
    the page.
  - `backfill` makes the ones that are still missing, from Drive, inside the nightly cron
    run (comms_pull.pull), never inside the web process.
  - `IMG_POOL` is the web route's own small pool, so a rare miss that still reaches Drive
    can hold at most three workers, never the RPC pool.

GCS (comms-thumbs/<file_id>.jpg) is the durable copy; the web app's local-disk cache sits
in front of it (server.comms_thumb_bytes).
"""
from __future__ import annotations

import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import gcs_sync

THUMB_W = 400            # the one cached preview size; full-res is the Drive link
PREFIX = "comms-thumbs/"
BACKFILL_LIMIT = int(os.environ.get("AVANTI_COMMS_THUMB_BACKFILL", "300"))   # per nightly run

# /comms-img's own workers. Three, so a burst of Drive fetches can't take the box's whole
# default pool (min(32, cpus + 4) — six on the VM), which is what every RPC runs on.
IMG_POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="comms-img")

log = logging.getLogger(__name__)


def gcs_key(file_id: str) -> str:
    return f"{PREFIX}{file_id}.jpg"


def resize_jpeg(raw: bytes, w: int = THUMB_W) -> bytes:
    try:
        import io
        from PIL import Image
        im = Image.open(io.BytesIO(raw))
        im.thumbnail((w, w * 4))                   # cap width to w, keep aspect
        buf = io.BytesIO()
        im.convert("RGB").save(buf, "JPEG", quality=82)
        return buf.getvalue()
    except Exception:  # noqa: BLE001 — bad/unsupported image → serve original bytes
        return raw


def push(file_id: str, raw: bytes) -> bool:
    """Resize `raw` and store it as the photo's GCS thumbnail. False when GCS isn't
    writable here (local dev, staging). Raises on a real upload error."""
    return gcs_sync.push_bytes(gcs_key(file_id), resize_jpeg(raw), "image/jpeg")


def cached_ids() -> set[str]:
    """File ids that already have a GCS thumbnail (one listing, ~4k names)."""
    return {k[len(PREFIX):-4] for k in gcs_sync.list_keys(PREFIX) if k.endswith(".jpg")}


def backfill(file_ids, fetch_raw, limit: int = BACKFILL_LIMIT) -> dict:
    """Make the GCS thumbnail for up to `limit` of `file_ids` that don't have one.
    `fetch_raw(file_id) -> bytes` downloads the original (comms_pull passes its Drive
    client, which has a socket timeout). One photo failing is logged with its stack and
    skipped, so a single bad file can't stop the rest; the next run retries it."""
    if not gcs_sync.writable():
        return {"skipped": "GCS not writable here", "made": 0, "errors": 0, "remaining": 0}
    have = cached_ids()
    seen: set[str] = set()
    todo = [f for f in file_ids if f and f not in have and not (f in seen or seen.add(f))]
    made = errors = 0
    for fid in todo[:max(0, int(limit))]:
        try:
            if push(fid, fetch_raw(fid)):
                made += 1
        except Exception:  # noqa: BLE001 — logged loudly; the rest still run
            errors += 1
            log.exception("comms thumbnail backfill failed for %s", fid)
    out = {"made": made, "errors": errors, "remaining": len(todo) - made}
    print(f"comms thumbnails: {out}", file=sys.stderr)
    return out
