"""chase_csv_import must be idempotent: re-importing the same transactions — even
under a DIFFERENT filename — inserts nothing new and never wipes donor tags. Only
genuinely-new transactions are added. (Regression for the 2026-07 double-count.)"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import chase_csv_import  # noqa: E402
import webdb  # noqa: E402

HEADER = "Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #\n"
ROW_A = "DSLIP,04/24/2026,Remote Online Deposit,25000.00,CHECK_DEPOSIT,125000.00,\n"
ROW_B = "DSLIP,04/28/2026,Remote Online Deposit,15000.00,CHECK_DEPOSIT,140000.00,\n"
ROW_C = "DSLIP,05/14/2026,Remote Online Deposit,10000.00,CHECK_DEPOSIT,150000.00,\n"


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _chase_count():
    return len([r for r in webdb.rows("donations") if (r.get("source") or "").startswith("chase_csv")])


def test_reimport_different_filename_no_duplicates_tags_preserved(db):
    r1 = chase_csv_import.import_csv(HEADER + ROW_A + ROW_B, "chase_activity.csv")
    assert r1["rows_inserted"] == 2 and _chase_count() == 2

    # tag one deposit as a donor account
    dep = [r for r in webdb.rows("donations") if float(r["amount"]) == 25000.0][0]
    webdb.update_fields("donations", "donation_id", dep["donation_id"],
                        {"account_id": "ACC-NH", "tag_type": "Institution"})

    # re-import the SAME transactions under a DIFFERENT filename → nothing new
    r2 = chase_csv_import.import_csv(HEADER + ROW_A + ROW_B, "Chase2194_Activity_20260630.CSV")
    assert r2["rows_inserted"] == 0, "re-import created duplicates"
    assert _chase_count() == 2
    # the tag survived
    kept = webdb.one("donations", "donation_id", dep["donation_id"])
    assert kept["account_id"] == "ACC-NH"


def test_only_new_transactions_are_inserted(db):
    chase_csv_import.import_csv(HEADER + ROW_A + ROW_B, "chase_activity.csv")
    assert _chase_count() == 2
    # a later file that repeats A+B and adds C → only C is inserted
    r = chase_csv_import.import_csv(HEADER + ROW_A + ROW_B + ROW_C, "Chase2194_July.CSV")
    assert r["rows_inserted"] == 1 and _chase_count() == 3
