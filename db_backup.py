"""On-disk restore points for destructive RPCs (merges, bulk cleanups).

Every merge RPC used to write a full copy of the live DB (~62 MB) to
`/data/crm.premerge-<ts>.sqlite`, and nothing pruned them: deploy.sh only rotates
`crm.pre-*.sqlite`, which `crm.premerge-*` does not match. A batch of 32 duplicate
merges on 2026-10-26 added ~2 GB to a 20 GB disk.

So a backup is now:
  • debounced — a backup with the same tag from the last `REUSE_SECS` is reused, so a
    batch of merges shares one restore point (taken before the first merge);
  • rotated — only the newest `KEEP` backups per tag are kept.

These are belt-and-braces. Litestream streams the live DB to GCS continuously, and that
is the real point-in-time recovery.

The file name is derived from the DB's own name (`crm.sqlite` → `crm.premerge-…`,
`crm.staging.sqlite` → `crm.staging.premerge-…`), so staging, which shares `/data` with
prod, never reuses or prunes a prod backup.
"""
import os
import re
import sqlite3
import threading
from datetime import datetime, timezone

REUSE_SECS = 15 * 60
KEEP = 5
_TS_FMT = "%Y%m%d-%H%M%S"
_lock = threading.Lock()


def _stem(db_path: str) -> str:
    name = os.path.basename(db_path)
    return name[:-len(".sqlite")] if name.endswith(".sqlite") else name


def _existing(db_path: str, tag: str) -> list:
    """(timestamp, path) of this DB's backups for `tag`, newest first."""
    folder = os.path.dirname(db_path) or "."
    stem = _stem(db_path)
    pat = re.compile(rf"^{re.escape(stem)}\.pre{re.escape(tag)}-(\d{{8}}-\d{{6}})\.sqlite$")
    out = []
    for name in os.listdir(folder):
        m = pat.match(name)
        if m:
            ts = datetime.strptime(m.group(1), _TS_FMT).replace(tzinfo=timezone.utc)
            out.append((ts, os.path.join(folder, name)))
    return sorted(out, reverse=True)


def backup(db_path: str, tag: str = "merge", reuse_secs: int = REUSE_SECS,
           keep: int = KEEP, now: datetime = None) -> str:
    """WAL-safe snapshot of `db_path` before a destructive op (the sqlite backup API
    copies a consistent image incl. WAL), or a recent one reused. Returns its path."""
    now = now or datetime.now(timezone.utc)
    folder = os.path.dirname(db_path) or "."
    with _lock:  # two concurrent merges must not both write (or both skip) the backup
        prior = _existing(db_path, tag)
        if prior and 0 <= (now - prior[0][0]).total_seconds() < reuse_secs:
            dst = prior[0][1]
        else:
            dst = os.path.join(folder, f"{_stem(db_path)}.pre{tag}-{now.strftime(_TS_FMT)}.sqlite")
            src = sqlite3.connect(db_path)
            dest = sqlite3.connect(dst)
            try:
                with dest:
                    src.backup(dest)
            except Exception:
                dest.close()
                os.remove(dst)  # a half-written copy must never be reused as a restore point
                raise
            finally:
                src.close()
                dest.close()
        for _, old in _existing(db_path, tag)[keep:]:
            os.remove(old)
    return dst
