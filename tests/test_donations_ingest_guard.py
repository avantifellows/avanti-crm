"""donations_ingest.run() must never wipe donations when there's nothing to re-ingest.

Audit footgun: TABS is empty now (sheet ingest retired to per-platform *_import.py), so a
bare `run()` used to DELETE every sheet-sourced row and re-insert none — a full wipe. And
run(limit_tab=X) would delete OTHER platforms' sheet rows too. Guarded: no-op when TABS is
empty; the wipe-and-replace is scoped to the platforms actually re-ingested.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


@pytest.fixture
def db(tmp_path, monkeypatch):
    import datastore
    import webdb
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return p


def test_run_is_noop_and_preserves_rows_when_no_tabs(db):
    import donations_ingest as di
    import webdb
    assert di.TABS == {}      # sheet ingest retired — the condition that armed the footgun
    webdb.insert("donations", {"donation_id": "D-SHEET", "platform": "Chase",
                               "source": "sheet", "amount": 10, "entity": "AF USA"})
    webdb.insert("donations", {"donation_id": "D-CSV", "platform": "Fidelity",
                               "source": "csv:fidelity:x", "amount": 20, "entity": "AF USA"})
    res = di.run(dry_run=False)
    assert "no-op" in (res.get("note") or "")
    ids = {r["donation_id"] for r in webdb.rows("donations")}
    # The sheet-sourced row is the wipe target — it must survive; the csv row too.
    assert "D-SHEET" in ids and "D-CSV" in ids
