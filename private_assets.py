"""Files the app serves that cannot live in this public repo.

Some images the running app shows belong to the organisation deploying it, not to the code:
Learn-page screenshots taken on real data, and the fundraiser page's photos of students. The
repo ships none of them (or a neutral placeholder). The deployment keeps the real files in its
bucket and the app reads them from there:

  gs://$AVANTI_GCS_BUCKET/config/assets/<relative path>     e.g. help/img/accounts.png

`read(rel)` returns the bytes of the bucket copy, or None when there is no bucket (tests, local
dev, a fork of this repo) or the object does not exist. Results, misses included, are cached
for the life of the process, so a page view never waits on GCS twice for the same file. A
failed read (credentials, network) is logged with its stack and is not cached, so the next
request tries again.
"""
from __future__ import annotations

import logging
import os
import re
import threading

log = logging.getLogger(__name__)

GCS_PREFIX = "config/assets/"
_SAFE = re.compile(r"[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+)*")
_cache: dict[str, bytes | None] = {}
_lock = threading.Lock()


def read(rel: str) -> bytes | None:
    """Bytes of gs://$AVANTI_GCS_BUCKET/config/assets/<rel>, or None if unavailable."""
    if not rel or not _SAFE.fullmatch(rel) or ".." in rel.split("/"):
        return None
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        return None
    with _lock:
        if rel in _cache:
            return _cache[rel]
    try:
        from google.cloud import storage
        blob = storage.Client().bucket(bucket).blob(GCS_PREFIX + rel)
        data = blob.download_as_bytes() if blob.exists() else None
    except Exception:
        log.exception("private_assets: reading gs://%s/%s%s failed", bucket, GCS_PREFIX, rel)
        return None
    with _lock:
        _cache[rel] = data
    return data


def clear_cache() -> None:
    with _lock:
        _cache.clear()
