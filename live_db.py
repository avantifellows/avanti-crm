"""Read the LIVE CRM database from inside the nightly pipeline, read-only.

vm/cron/tasks/pipeline.sh runs pipeline.py with AVANTI_SQLITE_PATH pointed at a throwaway,
freshly emptied mirror (/tmp/pipeline_mirror.sqlite), so nothing in the pipeline can write the
live database (a replace-write corrupted prod on 2026-06-16). The price is that `webdb.rows()`
inside the pipeline sees EMPTY human tables: notes, tasks and contacts are not in the mirror.
The canonical accounts/contacts reach it only as parquet (export_canonical_to_parquet).

A step that needs a human table the export doesn't carry reads it here instead: the live file,
opened `mode=ro`, so it still cannot write. Which file:

  * AVANTI_CANONICAL_PATH when set (the local offline pipeline points it at its snapshot);
  * else /data/crm.sqlite when it exists (the VM);
  * else webdb.DB_PATH (tests, and running a module by hand against a local DB).

Found in Dec 2026, before the first prod run: the notes slice of account_events, reconcile's
list of hand-made tasks and the WhatsApp targets all read the mirror and would have been
silently empty on prod, while every test passed against one shared test database.
"""
from __future__ import annotations

import os
import sqlite3

import webdb

DEFAULT_LIVE = "/data/crm.sqlite"


def path() -> str:
    env = os.environ.get("AVANTI_CANONICAL_PATH")
    if env:
        return env
    if os.path.exists(DEFAULT_LIVE):
        return DEFAULT_LIVE
    return webdb.DB_PATH


def rows(table: str) -> list[dict]:
    """Every row of `table` from the live database, read-only. A missing table is an error,
    not an empty list: an empty answer here is exactly the failure this module exists for."""
    p = path()
    if not os.path.exists(p):
        raise FileNotFoundError(f"live CRM database not found at {p}")
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    try:
        con.row_factory = sqlite3.Row
        return [dict(r) for r in con.execute(f'SELECT * FROM "{table}"')]
    finally:
        con.close()
