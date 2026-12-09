"""GCS sync helpers for the Cloud Run pipeline.

State (raw daily parquets, derived parquets, source CSVs) lives in a
GCS bucket. At the start of each run we pull state into local files; at the
end we push it back. Uses the google-cloud-storage Python client so it works
in the slim container without the gcloud SDK installed.

No-ops when AVANTI_GCS_BUCKET is unset (local dev path).
"""

import logging
import os
import sys
from pathlib import Path

BUCKET = os.environ.get("AVANTI_GCS_BUCKET")


def _read_only() -> bool:
    """AVANTI_ENV=staging ⇒ GCS is READ-ONLY (reuses the prod bucket for tokens +
    parquet but never writes — the load-bearing staging-isolation rule). Read at call
    time so it tracks the env."""
    return os.environ.get("AVANTI_ENV", "").strip().lower() == "staging"

# All CRM tables (data/tables/*.parquet) and inputs (data/sources/*.csv) sync
# automatically via the "data" dir below — they are NOT listed individually.
SYNC_DIRS = ["data", "logs", "tokens"]   # dossiers/ retired with pipeline step 8' (Nov 2026)
SYNC_FILES = [
    "PORTFOLIO_SUMMARY.md",
    "new_donors_candidates.csv",
    "new_contacts_candidates.csv",
    "token.json",
    "schema_fingerprints.json",
    "ignore_list.json",
    "donor_links.json",
    "channel_links.json",
]


def _client():
    from google.cloud import storage
    return storage.Client()


def push_file(path: str) -> None:
    """Best-effort upload of one file to the bucket. No-op if the bucket env
    var is unset (local dev). Swallows errors so a sync hiccup never aborts a
    write. The bucket is read at call time so scripts that set the env var
    after import still sync."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket or _read_only():
        return
    try:
        _client().bucket(bucket).blob(path).upload_from_filename(path)
    except Exception as e:
        logging.getLogger(__name__).warning("GCS push of %s failed: %s", path, e)


def push_text(blob_path: str, text: str, content_type: str = "text/csv") -> bool:
    """Upload a string to `blob_path` in the bucket (raw imports kept for audit). Same rules as
    push_file: a no-op without a bucket or on staging; False, with a stack trace, on failure."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket or _read_only():
        return False
    try:
        _client().bucket(bucket).blob(blob_path).upload_from_string(text, content_type=content_type)
        return True
    except Exception:  # noqa: BLE001 — the import itself must not fail on an archive hiccup
        logging.getLogger(__name__).exception("GCS upload of %s failed", blob_path)
        return False


def pull_file(path: str) -> None:
    """Best-effort download of one file from the bucket. No-op if the bucket
    env var is unset or the blob is absent."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        return
    try:
        blob = _client().bucket(bucket).blob(path)
        if blob.exists():
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            blob.download_to_filename(path)
    except Exception as e:
        logging.getLogger(__name__).warning("GCS pull of %s failed: %s", path, e)


def push_bytes(key: str, data: bytes, content_type: str = "application/octet-stream") -> bool:
    """Upload in-memory bytes to <bucket>/<key>. Returns True if written, False if
    skipped because GCS isn't writable here (bucket unset = local dev, or
    AVANTI_ENV=staging = read-only). Raises on a real upload error so callers can
    fall back (e.g. cache in the DB instead). Bucket read at call time."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket or _read_only():
        return False
    _client().bucket(bucket).blob(key).upload_from_string(data, content_type=content_type)
    return True


def writable() -> bool:
    """True when push_bytes would really write (a bucket is set and this isn't staging)."""
    return bool(os.environ.get("AVANTI_GCS_BUCKET")) and not _read_only()


def list_keys(prefix: str) -> list[str]:
    """Object names under <bucket>/<prefix>; [] without a bucket. Raises on a real error,
    so a caller never mistakes a failed listing for an empty one."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        return []
    return [b.name for b in _client().bucket(bucket).list_blobs(prefix=prefix)]


def pull_bytes(key: str) -> bytes | None:
    """Download <bucket>/<key> as bytes, or None if the bucket env var is unset or
    the object is absent / unreadable. Best-effort: a network error returns None so
    the caller can fall back to its source of truth. Reads are allowed on staging."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        return None
    try:
        return _client().bucket(bucket).blob(key).download_as_bytes()
    except Exception as e:  # NotFound (miss) or transient error → treat as a miss
        logging.getLogger(__name__).debug("GCS pull_bytes %s miss/err: %s", key, e)
        return None


# The nightly pull and push moved every file every night — GCS pull 147 s and push 119 s on
# 22 Nov 2026 (job_runs) — though most of data/, dossiers/ and logs/ is unchanged from one night
# to the next. Each side now compares the local file's MD5 with the object's (from the same
# listing, so it costs no extra call) and skips a file that already matches.
def _md5_b64(path: Path) -> str:
    import base64
    import hashlib
    h = hashlib.md5()  # noqa: S324 — GCS's own content checksum, not security
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return base64.b64encode(h.digest()).decode()


def _same(path: Path, remote_md5: str | None) -> bool:
    try:
        return bool(remote_md5) and path.is_file() and _md5_b64(path) == remote_md5
    except OSError:
        return False


# Written by retired pipeline steps (7b daily snapshots, Nov 2026) and still in the bucket:
# not pulled, so they no longer come back every night only for cleanup.py to delete again.
RETIRED_PREFIXES = ("data/snapshots/",)


def pull():
    if not BUCKET:
        print("[gcs_sync] AVANTI_GCS_BUCKET not set — skipping pull")
        return
    bucket = _client().bucket(BUCKET)
    pulled_files = 0
    pulled_dirs = 0
    current = 0
    for prefix in SYNC_DIRS:
        Path(prefix).mkdir(parents=True, exist_ok=True)
        for blob in bucket.list_blobs(prefix=f"{prefix}/"):
            if blob.name.endswith("/") or blob.name.startswith(RETIRED_PREFIXES):
                continue
            dest = Path(blob.name)
            if _same(dest, blob.md5_hash):
                current += 1
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            blob.download_to_filename(str(dest))
            pulled_files += 1
        pulled_dirs += 1
    for f in SYNC_FILES:
        blob = bucket.get_blob(f)
        if blob is None:
            continue
        if _same(Path(f), blob.md5_hash):
            current += 1
            continue
        blob.download_to_filename(f)
        pulled_files += 1
    print(f"[gcs_sync] pulled {pulled_files} files (across {pulled_dirs} dirs); "
          f"{current} already current")


def list_names(prefix: str) -> set:
    """Object names under `prefix` (empty without a bucket)."""
    if not BUCKET:
        return set()
    return {b.name for b in _client().bucket(BUCKET).list_blobs(prefix=prefix)}


def delete(names: list[str]) -> int:
    """Delete these objects from the bucket. push() never deletes, so a file cleanup.py removes
    locally would otherwise come back on the next pull. A no-op without a bucket or on staging
    (GCS is read-only there)."""
    if not BUCKET or not names:
        return 0
    if _read_only():
        print(f"[gcs_sync] AVANTI_ENV=staging — GCS read-only, not deleting {len(names)} objects")
        return 0
    from google.api_core.exceptions import NotFound
    bucket = _client().bucket(BUCKET)
    gone = 0
    for n in names:
        try:
            bucket.blob(n).delete()
            gone += 1
        except NotFound:
            pass
    return gone


def push():
    if not BUCKET:
        print("[gcs_sync] AVANTI_GCS_BUCKET not set — skipping push")
        return
    if _read_only():
        print("[gcs_sync] AVANTI_ENV=staging — GCS read-only, skipping push")
        return
    bucket = _client().bucket(BUCKET)
    pushed = 0
    current = 0
    # tokens/ is pull-only: /auth writes each token straight to GCS, and a refresh never changes
    # the refresh token. Pushing the pipeline's local copies back at the end of a run overwrote any
    # token its owner had reconnected in the meantime, silently undoing the fix.
    for prefix in (d for d in SYNC_DIRS if d != "tokens"):
        p = Path(prefix)
        if not p.exists():
            continue
        remote = {b.name: b.md5_hash for b in bucket.list_blobs(prefix=f"{prefix}/")}
        for f in p.rglob("*"):
            if not f.is_file():
                continue
            if _same(f, remote.get(str(f))):
                current += 1
                continue
            bucket.blob(str(f)).upload_from_filename(str(f))
            pushed += 1
    for f in SYNC_FILES:
        if Path(f).exists():
            b = bucket.get_blob(f)
            if b is not None and _same(Path(f), b.md5_hash):
                current += 1
                continue
            bucket.blob(f).upload_from_filename(f)
            pushed += 1
    print(f"[gcs_sync] pushed {pushed} files; {current} already current")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "pull"
    if mode == "pull":
        pull()
    elif mode == "push":
        push()
    else:
        sys.exit(f"Usage: {sys.argv[0]} pull|push")
