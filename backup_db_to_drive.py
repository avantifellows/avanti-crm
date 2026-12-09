"""Daily snapshot of /data/crm.sqlite to a shared Google Drive folder.

Litestream already streams WAL segments to GCS continuously — this is a
second copy that lives outside GCP for off-platform redundancy. Uploaded
as `crm-YYYY-MM-DD.sqlite.gz`. Prunes anything older than RETAIN_DAYS.

Auth: uses the runner SA (GOOGLE_SERVICE_ACCOUNT_JSON env, fetched from
Secret Manager by vm/run.sh / sync_individuals.sh). The Drive folder MUST
be shared with the SA email (client_email in that JSON) as Content Manager — without that the upload returns 403.

Snapshot integrity: uses SQLite's `VACUUM INTO` so the dump is consistent
even while writes happen against the live DB.
"""
from __future__ import annotations
import drive_config

import gzip
import io
import json
import os
import sqlite3
import tempfile
from datetime import datetime, timezone, timedelta

FOLDER_ID = drive_config.BACKUP_FOLDER
RETAIN_DAYS = int(os.environ.get("AVANTI_DRIVE_BACKUP_RETAIN_DAYS", "30"))
DB_PATH = os.environ.get("AVANTI_SQLITE_PATH", "/data/crm.sqlite")


def _drive():
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    sa_json = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not sa_json:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON not set")
    creds = service_account.Credentials.from_service_account_info(
        json.loads(sa_json),
        scopes=["https://www.googleapis.com/auth/drive"])
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _snapshot_bytes() -> bytes:
    """VACUUM INTO a fresh tempfile, gzip, return."""
    fd, tmp_path = tempfile.mkstemp(suffix=".sqlite")
    os.close(fd)
    os.remove(tmp_path)  # VACUUM INTO requires the target file not exist
    try:
        c = sqlite3.connect(DB_PATH, timeout=60)
        c.execute("VACUUM INTO ?", (tmp_path,))
        c.close()
        with open(tmp_path, "rb") as f:
            raw = f.read()
    finally:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6) as gz:
        gz.write(raw)
    return buf.getvalue()


def run() -> dict:
    from googleapiclient.http import MediaInMemoryUpload
    svc = _drive()
    data = _snapshot_bytes()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    name = f"crm-{today}.sqlite.gz"
    media = MediaInMemoryUpload(data, mimetype="application/gzip", resumable=False)
    # Replace any same-name file (so re-running the same day doesn't dupe).
    q = (f"'{FOLDER_ID}' in parents and name = '{name}' and trashed = false")
    existing = svc.files().list(q=q, fields="files(id,name)",
                                supportsAllDrives=True,
                                includeItemsFromAllDrives=True).execute().get("files", [])
    if existing:
        fid = existing[0]["id"]
        svc.files().update(fileId=fid, media_body=media, supportsAllDrives=True).execute()
        action = "replaced"
    else:
        fid = svc.files().create(body={"name": name, "parents": [FOLDER_ID]},
                                 media_body=media, fields="id",
                                 supportsAllDrives=True).execute()["id"]
        action = "uploaded"
    print(f"[backup] {action} {name} ({len(data):,} bytes) → file_id={fid}")
    # Prune anything older than RETAIN_DAYS by filename date prefix.
    cutoff = (datetime.now(timezone.utc) - timedelta(days=RETAIN_DAYS)).strftime("%Y-%m-%d")
    q2 = (f"'{FOLDER_ID}' in parents and name contains 'crm-' and trashed = false")
    pruned, prune_errors = 0, []
    for f in svc.files().list(q=q2, fields="files(id,name)", pageSize=500,
                              supportsAllDrives=True,
                              includeItemsFromAllDrives=True).execute().get("files", []):
        n = f["name"]
        if n.startswith("crm-") and n.endswith(".sqlite.gz") and len(n) >= 14:
            datepart = n[4:14]
            if datepart < cutoff:
                try:
                    svc.files().delete(fileId=f["id"], supportsAllDrives=True).execute()
                    pruned += 1
                except Exception as e:  # noqa: BLE001 — collected; raised after the loop
                    if getattr(getattr(e, "resp", None), "status", None) == 404:
                        continue        # already gone (deleted by hand or a parallel run): fine
                    print(f"[backup] prune FAILED {n}: {type(e).__name__}: {e}")
                    prune_errors.append(n)
    if pruned:
        print(f"[backup] pruned {pruned} backup(s) older than {cutoff}")
    if prune_errors:
        # Today's backup did upload; but old copies that cannot be deleted pile up in Drive
        # unseen, so the step fails (job_runs shows it) instead of printing and exiting 0.
        raise RuntimeError(f"backup uploaded, but {len(prune_errors)} old backup(s) could not be "
                           f"pruned: {', '.join(prune_errors[:5])}")
    return {"name": name, "size_bytes": len(data), "pruned": pruned, "file_id": fid}


if __name__ == "__main__":
    print("result:", run())
