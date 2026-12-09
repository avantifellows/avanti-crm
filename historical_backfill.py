"""Backfill Gmail data month-by-month from a given start date to today.
Calls gmail_pull.py once per month, skipping any month whose files already exist.

Usage:
  python historical_backfill.py 2025-04-01
"""

import glob
import os
import subprocess
import sys
from datetime import datetime, timezone

DATA_DIR = "data"


def parse_date(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)


def add_month(d: datetime) -> datetime:
    if d.month == 12:
        return d.replace(year=d.year + 1, month=1)
    return d.replace(month=d.month + 1)


def main():
    if len(sys.argv) < 2:
        sys.exit("Usage: python historical_backfill.py YYYY-MM-DD")
    start = parse_date(sys.argv[1]).replace(day=1)
    end_overall = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    cursor = start
    months = []
    while cursor < end_overall:
        nxt = add_month(cursor)
        months.append((cursor, min(nxt, end_overall)))
        cursor = nxt

    print(f"Will backfill {len(months)} month(s): {start.date()} → {end_overall.date()}\n")

    for i, (s, e) in enumerate(months, 1):
        batch = s.strftime("%Y%m")
        existing = glob.glob(os.path.join(DATA_DIR, f"gmail_*_{batch}_p*.json"))
        if existing:
            print(f"[{i}/{len(months)}] {batch}: {len(existing)} file(s) already present — skipping. Delete to refetch.")
            continue
        print(f"[{i}/{len(months)}] {batch}: pulling {s.date()} → {e.date()}")
        rc = subprocess.call([
            "python", "gmail_pull.py",
            "--start", s.strftime("%Y-%m-%d"),
            "--end", e.strftime("%Y-%m-%d"),
        ])
        if rc != 0:
            print(f"  ⚠ gmail_pull.py exited with {rc}; continuing to next month.")

    print(f"\nBackfill complete.")
    print(f"Total files in data/: {len(glob.glob(os.path.join(DATA_DIR, 'gmail_*.json')))}")


if __name__ == "__main__":
    main()
