"""Avanti's private configuration: the real people, donors and ids the app needs, kept
out of this public repository.

The code is generic. Everything that names a real person or funder — the owner-admin
emails, receipt CCs, the receipt signer, bank relationship managers, Drive folder ids per
donor, per-account fixes, grant amounts that are pinned on every boot — is a JSON value in
the CRM database, table `app_config`, under the key `org:<name>`.

Where the values come from
  gs://$AVANTI_GCS_BUCKET/config/org_config.json   one JSON object {name: value}
On every process start `webdb.ensure_schema` calls `seed()`, which copies any name in that
file that the database does not hold yet. Once copied, the database is the live copy: a
name already present is never overwritten by the seed, so a later edit in the DB sticks.
To replace values from an edited file, run on the host:  python org_config.py --reload

Worked example
  org_config.json  {"owner_admins": ["ceo@example.org"], "receipt_signer": "A. Person"}
  → app_config rows  org:owner_admins = '["ceo@example.org"]'
                     org:receipt_signer = '"A. Person"'
  → get("owner_admins")  == ["ceo@example.org"]
  → get("missing", [])   == []          (absent → the caller's default)

Without a bucket (tests, local dev, a fork of this repo) nothing is seeded, every get()
returns its default and the app runs with empty config. Tests set values with
`org_config.override(...)`.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import sys

log = logging.getLogger(__name__)
PREFIX = "org:"
GCS_PATH = "config/org_config.json"
_cache: dict | None = None
_cache_db: str | None = None      # the DB the cache was read from (tests switch DBs)
_overrides: dict = {}


def _read_db() -> dict:
    import webdb
    with webdb._conn() as c:
        has = c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='app_config'").fetchone()
        rows = c.execute("SELECT key, value FROM app_config WHERE key LIKE 'org:%'").fetchall() if has else []
    out = {}
    for k, v in rows:
        try:
            out[k[len(PREFIX):]] = json.loads(v)
        except (TypeError, ValueError):
            log.error("org_config: %s is not valid JSON; ignored", k)
    return out


def get(name: str, default=None):
    """The configured value for `name`, or `default` when it is not configured."""
    global _cache, _cache_db
    if name in _overrides:
        return _overrides[name]
    import webdb
    if _cache is None or _cache_db != webdb.DB_PATH:
        _cache, _cache_db = _read_db(), webdb.DB_PATH
    return _cache.get(name, default)


def clear_cache() -> None:
    global _cache
    _cache = None


@contextlib.contextmanager
def override(**values):
    """Tests: set config values for the duration of a `with` block."""
    saved = dict(_overrides)
    _overrides.update(values)
    try:
        yield
    finally:
        _overrides.clear()
        _overrides.update(saved)


def _fetch_gcs() -> dict | None:
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        return None
    from google.cloud import storage
    blob = storage.Client().bucket(bucket).blob(GCS_PATH)
    if not blob.exists():
        log.error("org_config: gs://%s/%s is missing — the app runs without org config", bucket, GCS_PATH)
        return None
    return json.loads(blob.download_as_text())


def _write(c, values: dict, replace: bool) -> int:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    have = {k for (k,) in c.execute("SELECT key FROM app_config WHERE key LIKE 'org:%'")}
    n = 0
    for name, value in values.items():
        key = PREFIX + name
        if key in have and not replace:
            continue
        c.execute("INSERT OR REPLACE INTO app_config (key, value, updated_by, updated_at) "
                  "VALUES (?, ?, 'org_config', ?)", (key, json.dumps(value, ensure_ascii=False), now))
        n += 1
    return n


def seed(replace: bool = False) -> int:
    """Copy names from the GCS file that the DB lacks (all names when replace=True).
    Called by webdb.ensure_schema before the migrations, which read this config.
    A missing bucket is normal (tests, dev); a failed read is logged with its stack."""
    if os.environ.get("PYTEST_CURRENT_TEST") or "pytest" in sys.modules:
        return 0
    try:
        values = _fetch_gcs()
    except Exception:   # noqa: BLE001 — boot must continue; the error is logged loudly
        log.exception("org_config: reading gs://…/%s failed", GCS_PATH)
        return 0
    if not values:
        return 0
    import webdb
    with webdb._conn() as c:
        n = _write(c, values, replace)
    clear_cache()
    if n:
        log.warning("org_config: wrote %d value(s) from GCS", n)
    return n


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Load Avanti's private config from GCS into the DB.")
    ap.add_argument("--reload", action="store_true",
                    help="overwrite every org: value from the GCS file (default: add missing only)")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(f"org_config: {seed(replace=a.reload)} value(s) written")
