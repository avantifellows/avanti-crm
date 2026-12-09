"""Single access point for CRM tables and source files.

Today the CRM "tables" are parquet files under data/tables/ and the human/
external inputs are CSVs under data/sources/. Every script goes through this
module instead of hardcoding paths, so the eventual move to BigQuery
(avantifellows.crm.*, region asia-south1 — see the external-datasets skill)
only needs read()/write() here to change; nothing else in the codebase does.

Layout:
  data/tables/<name>.parquet   derived + state tables (the CRM dataset)
  data/sources/<file>.csv      external inputs (the finance budget CSV; the
                               donor + contact lists now live in the CRM, not here)

Both dirs live inside data/, which gcs_sync mirrors to the bucket, so tables
sync automatically without per-file entries.

Backend: parquet by default. Set AVANTI_DATASTORE=sqlite (and optionally
AVANTI_SQLITE_PATH) to read/write a single SQLite DB instead — read()/write()
switch transparently, so callers don't change. export_sqlite() builds a
queryable SQLite mirror from the parquet tables regardless of backend.
"""

from __future__ import annotations

import os
from pathlib import Path

class _LazyPandas:
    """pandas, imported on first use. Every cron task imports this module, and most of them
    never touch a DataFrame; importing pandas (+ numpy, pyarrow) up front was ~70 MB per
    process on a VM that runs a few hundred of them a day. The first attribute access imports
    it and puts the real module in this global, so later calls pay nothing."""
    def __getattr__(self, name):
        import pandas
        globals()["pd"] = pandas
        return getattr(pandas, name)


pd = _LazyPandas()

TABLES_DIR = Path(os.environ.get("AVANTI_TABLES_DIR", "data/tables"))
SOURCES_DIR = Path(os.environ.get("AVANTI_SOURCES_DIR", "data/sources"))

# Created on import so to_parquet()/downloads never hit a missing directory.
TABLES_DIR.mkdir(parents=True, exist_ok=True)
SOURCES_DIR.mkdir(parents=True, exist_ok=True)


def path(name: str) -> str:
    """Filesystem path for a table, given its bare name (no extension)."""
    return str(TABLES_DIR / f"{name}.parquet")


def source(filename: str) -> str:
    """Filesystem path for an input/source file (keep the extension)."""
    return str(SOURCES_DIR / filename)


def _backend() -> str:
    """Active storage backend: 'parquet' (default) or 'sqlite'. Read at call
    time so tests and scripts can flip it via the AVANTI_DATASTORE env var."""
    return os.environ.get("AVANTI_DATASTORE", "parquet").lower()


def _sqlite_path() -> str:
    return os.environ.get("AVANTI_SQLITE_PATH", str(TABLES_DIR / "crm.sqlite"))


def exists(name: str) -> bool:
    if _backend() == "sqlite":
        import sqlite3
        with sqlite3.connect(_sqlite_path()) as c:
            cur = c.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,))
            return cur.fetchone() is not None
    return Path(path(name)).exists()


def read(name: str, **kwargs) -> pd.DataFrame:
    """Load a table as a DataFrame (parquet, or sqlite if AVANTI_DATASTORE=sqlite)."""
    if _backend() == "sqlite":
        import sqlite3
        with sqlite3.connect(_sqlite_path()) as c:
            return pd.read_sql_query(f'SELECT * FROM "{name}"', c)
    return pd.read_parquet(path(name), **kwargs)


# Core human-owned tables — the fallback protected set if the webdb import below
# fails for any reason. The authoritative list is webdb.HUMAN_DDL/_SKIP_SQL.
_CORE_CANONICAL = {"accounts", "contacts", "grants", "donations", "target_gifts", "team"}


def _protected_tables() -> set:
    """Human-owned tables that must never be replace-written over the live canonical
    DB (doing so drops the archived/notes/kb rows that live only in SQLite — it
    corrupted prod once; see export_sqlite's H1 guard). Source of truth is webdb;
    imported lazily to avoid the datastore→webdb import cycle at module load, with a
    core fallback if that import fails."""
    try:
        import webdb
        return set(webdb._SKIP_SQL) | set(webdb.CANONICAL)
    except Exception:
        return set(_CORE_CANONICAL)


def write(df: pd.DataFrame, name: str, index: bool = False, force: bool = False, **kwargs) -> None:
    """Persist a DataFrame as a table (index dropped by default).

    GUARD (H1, mirrors export_sqlite): under the sqlite backend a write is a
    `to_sql(replace)`, so writing a human-owned canonical table (accounts, contacts,
    …) while AVANTI_SQLITE_PATH points at the live canonical DB silently DROPS the
    web-owned rows. The legitimate callers (export_canonical_to_parquet,
    apply_contact_links) target the PARQUET backend; refuse the sqlite-over-canonical
    combo unless force=True."""
    if _backend() == "sqlite":
        import sqlite3
        dest = _sqlite_path()
        canonical = os.environ.get("AVANTI_CANONICAL_PATH", "/data/crm.sqlite")
        if (not force and name in _protected_tables()
                and os.path.abspath(dest) == os.path.abspath(canonical)):
            raise RuntimeError(
                f"refusing to replace-write human-owned {name!r} over live canonical "
                f"{dest!r} (would drop archived/notes/kb rows). Use the saveRecord RPC "
                f"for canonical edits, or pass force=True if you truly mean to replace it.")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(dest) as c:
            df.to_sql(name, c, if_exists="replace", index=index)
        return
    Path(path(name)).parent.mkdir(parents=True, exist_ok=True)
    df.to_parquet(path(name), index=index, **kwargs)


def export_sqlite(dest: str | None = None, names: list[str] | None = None, force: bool = False) -> dict:
    """Build a single queryable SQLite DB from the parquet tables — a read-only
    mirror for ad-hoc SQL/reporting that doesn't change the pipeline's backend.
    Returns {table: rowcount}.

    GUARD (H1): this does `to_sql(replace)` of every parquet table, so pointing
    `dest` at the live canonical DB silently DROPS the human-owned rows that only
    live in SQLite (it corrupted prod once). Refuse that unless force=True. The
    legitimate cron targets a /tmp mirror, so it's unaffected."""
    import sqlite3, os
    dest = dest or _sqlite_path()
    canonical = os.environ.get("AVANTI_CANONICAL_PATH", "/data/crm.sqlite")
    if not force and os.path.abspath(dest) == os.path.abspath(canonical):
        raise RuntimeError(
            f"refusing to export parquet over live canonical {dest!r} (would drop "
            f"archived/human rows). Target a throwaway path, or pass force=True.")
    if names is None:
        names = sorted(p.stem for p in TABLES_DIR.glob("*.parquet"))
    Path(dest).parent.mkdir(parents=True, exist_ok=True)
    out: dict[str, int] = {}
    with sqlite3.connect(dest) as c:
        for n in names:
            df = pd.read_parquet(path(n))
            df.to_sql(n, c, if_exists="replace", index=False)
            out[n] = len(df)
    return out
