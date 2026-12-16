"""donations_ingest.persist_import — the shared CSV/API import tail.

Every *_import.py used to copy the same snapshot → DELETE source → match → insert →
reconcile skeleton. It now lives once in persist_import; the importers keep only their
format-specific parse + row-build. These pin the shared behaviour (source-scoped
wipe-and-replace) and prove one migrated importer (Give Freely) still works end to end.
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


def _row(did, source, amount, date):
    return {"donation_id": did, "platform": "Give-Freely", "entity": "AF USA",
            "date": date, "year": date[:4], "currency": "USD", "amount": amount,
            "amount_usd": amount, "tag_type": "Individual", "source": source,
            "source_tab": "t", "source_row": 2}


def test_persist_import_replaces_only_its_own_source(db):
    import donations_ingest as di
    import webdb
    # a row from ANOTHER source must survive a persist of csv:x
    webdb.insert("donations", _row("D-OTHER", "csv:other", 99, "2026-01-01"))
    r1 = di.persist_import("csv:x", [_row("D1", "csv:x", 10, "2026-01-01")], skip_reconcile=True)
    assert r1["rows_inserted"] == 1 and r1["source_tag"] == "csv:x"
    # re-import csv:x with a different row → D1 (same source) wiped, D2 inserted,
    # D-OTHER untouched.
    di.persist_import("csv:x", [_row("D2", "csv:x", 20, "2026-02-01")], skip_reconcile=True)
    by_src = {}
    for r in webdb.rows("donations"):
        by_src.setdefault(r.get("source"), set()).add(r["donation_id"])
    assert by_src.get("csv:x") == {"D2"}
    assert "D-OTHER" in by_src.get("csv:other", set())


def test_givefreely_import_end_to_end(db):
    import givefreely_csv_import as gf
    csv_text = "Date,Amount,Currency,Donor provided id\n2026-03-15,25.00,USD,ext-9\n"
    res = gf.import_csv(csv_text, filename="mar.csv", skip_reconcile=True)
    assert res["rows_in_csv"] == 1
    assert res["rows_inserted"] == 1
    assert res["source_tag"] == "csv:givefreely:mar.csv"
    import webdb
    rows = [r for r in webdb.rows("donations") if r.get("platform") == "Give-Freely"]
    assert len(rows) == 1 and rows[0]["amount"] == 25.0
    assert rows[0]["account_id"] == gf.GIVE_FREELY_ACCT_ID


def test_givefreely_import_credits_the_configured_account(db):
    import givefreely_csv_import as gf
    import org_config
    import webdb
    csv_text = "Date,Amount,Currency,Donor provided id\n2026-03-15,25.00,USD,ext-9\n"
    with org_config.override(givefreely_account_id="ACC-EXAMPLE"):
        with pytest.raises(LookupError):          # a typo in the config is loud, not a lost gift
            gf.import_csv(csv_text, filename="mar.csv", skip_reconcile=True)
        webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Sample Corp"})
        gf.import_csv(csv_text, filename="mar.csv", skip_reconcile=True)
    row, = [r for r in webdb.rows("donations") if r.get("platform") == "Give-Freely"]
    assert (row["account_id"], row["account_name"]) == ("ACC-EXAMPLE", "Sample Corp")
