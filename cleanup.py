"""Retention enforcement for raw message data, on the VM and in GCS.

Deletes raw message data past its retention:
  - data/gmail_<user>_<batch>_p<NN>.json dumps: EMAIL_RETENTION_DAYS after they were written
  - data/discord_raw_<YYYY-MM-DD>.parquet and data/snapshots/{gmail,discord}/<YYYY-MM-DD>.parquet:
    RETENTION_DAYS after that date
  - rows in emails.parquet with ts older than the email cutoff

Each expired file is deleted locally AND from the GCS bucket. The pipeline pulls data/ from GCS
at the start of every run and gcs_sync.push() never deletes, so until Nov 2026 a file removed
here came back the next night: the bucket still held Gmail dumps from April 2026, months past
the 90 days.

A Gmail dump's age is its NEWEST message, read from the file. The name carries only the pull
window's START day (since Oct 2026 an 8-digit YYYYMMDD; before, a 6-digit YYYYMM month), and
one pull can span 30 days or more. Upload or file times do not work either: the April 2026
dumps were re-uploaded to GCS on 24 Sep. The VM pulls data/ from GCS first (step 0a), so every
dump is local when this runs; one that is only in the bucket is reported and left.

Derived data (accounts.parquet, contacts.parquet, channel_summaries.parquet, account_brief.parquet)
is regenerated each pipeline run and is untouched.

Run after every pipeline cycle (pipeline step 7c). Idempotent. `python cleanup.py --dry-run`
lists what would go and changes nothing.
"""

import glob
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pandas as pd
import datastore
import gcs_sync

RETENTION_DAYS = int(os.environ.get("AVANTI_RETENTION_DAYS", "30"))
# Email kept longer: emails.parquet is rebuilt from the Gmail
# dumps each run, so a 3-month timeline window needs the dumps to survive too.
EMAIL_RETENTION_DAYS = int(os.environ.get("AVANTI_EMAIL_RETENTION_DAYS", "90"))
cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
cutoff_date = cutoff.date()
email_cutoff = datetime.now(timezone.utc) - timedelta(days=EMAIL_RETENTION_DAYS)

GMAIL_DUMP = re.compile(r"^data/gmail_.+_\d{6}(\d{2})?_p\d+\.json$")
DATED_RAW = re.compile(r"^data/(discord_raw_|snapshots/(gmail|discord)/)(\d{4})-(\d{2})-(\d{2})")
RAW_PREFIXES = ("data/gmail_", "data/discord_raw_", "data/snapshots/")


def newest_message(path: str):
    """The newest message date in a Gmail dump; None when it cannot be read (kept, and said)."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        print(f"[cleanup] WARNING: cannot read {path}: {e}; kept")
        return None
    dates = pd.to_datetime([m.get("date") for t in data.get("threads", []) for m in t.get("messages", [])],
                           utc=True, errors="coerce").dropna()
    if dates.empty:
        print(f"[cleanup] WARNING: no dated message in {path}; kept")
        return None
    return dates.max()


def expired_raw(remote: set) -> list[str]:
    """Raw files past retention, local or in the bucket. `remote` = names from gcs_sync.list_names."""
    names = set(remote)
    for pre in RAW_PREFIXES:
        names |= {p for p in glob.glob(pre + "**", recursive=True) if os.path.isfile(p)}
    out = []
    for n in sorted(names):
        if GMAIL_DUMP.match(n):
            if not os.path.isfile(n):
                print(f"[cleanup] {n} is only in GCS; not judged")
                continue
            newest = newest_message(n)
            if newest is not None and newest < email_cutoff:
                out.append(n)
        elif m := DATED_RAW.match(n):
            if date(int(m.group(3)), int(m.group(4)), int(m.group(5))) < cutoff_date:
                out.append(n)
    return out


def main(dry_run: bool = False):
    print(f"[cleanup] retention = {RETENTION_DAYS} days (email {EMAIL_RETENTION_DAYS}); "
          f"cutoff = {cutoff_date}, email cutoff = {email_cutoff.date()}")
    remote = set()
    for pre in RAW_PREFIXES:
        remote |= gcs_sync.list_names(pre)
    expired = expired_raw(remote)
    in_bucket = [n for n in expired if n in remote]
    if dry_run:
        for n in expired:
            print(f"[cleanup] would remove {n}" + (" (+ GCS)" if n in remote else ""))
        print(f"[cleanup] dry run: {len(expired)} stale raw files, {len(in_bucket)} of them in GCS")
        return {"expired": expired, "in_bucket": in_bucket}

    removed = 0
    for n in expired:
        try:
            os.remove(n)
            removed += 1
        except FileNotFoundError:
            pass
    gone = gcs_sync.delete(in_bucket)
    print(f"[cleanup] removed {removed} stale raw files locally, {gone} from GCS")

    # Filter emails.parquet
    if Path(datastore.path("emails")).exists():
        df = pd.read_parquet(datastore.path("emails"))
        if "ts" in df.columns:
            df["ts_dt"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
            before = len(df)
            df = df[df["ts_dt"] >= email_cutoff].drop(columns=["ts_dt"])
            df.to_parquet(datastore.path("emails"), index=False)
            print(f"[cleanup] emails.parquet: {before} → {len(df)} rows (dropped {before-len(df)} older than {email_cutoff.date()})")
    return {"expired": expired, "in_bucket": in_bucket}


if __name__ == "__main__":
    main(dry_run="--dry-run" in sys.argv[1:])
