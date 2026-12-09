"""chase_pdf + boa_pdf importers must be idempotent (only insert what's not already
recorded) and never wipe tags — same fix as chase_csv. PDF parsing is mocked."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import webdb  # noqa: E402
import chase_pdf_import  # noqa: E402
import boa_pdf_import  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _count(prefix):
    return len([r for r in webdb.rows("donations") if (r.get("source") or "").startswith(prefix)])


def test_chase_pdf_idempotent_and_tag_preserved(db, monkeypatch):
    parsed = [{"date": "2026-04-24", "amount": 25000.0, "description": "Remote Online Deposit"},
              {"date": "2026-04-28", "amount": 15000.0, "description": "Remote Online Deposit"}]
    monkeypatch.setattr(chase_pdf_import, "_parse_pdf", lambda p: parsed)
    assert chase_pdf_import.import_one("/x/20260430-statements-2194.pdf")["rows"] == 2
    assert _count("chase_pdf") == 2

    dep = [r for r in webdb.rows("donations") if float(r["amount"]) == 25000.0][0]
    webdb.update_fields("donations", "donation_id", dep["donation_id"],
                        {"account_id": "ACC-NH", "tag_type": "Institution"})

    # same statement re-saved under a DIFFERENT filename → nothing new, tag kept
    assert chase_pdf_import.import_one("/x/chase_apr_copy.pdf")["rows"] == 0
    assert _count("chase_pdf") == 2
    assert webdb.one("donations", "donation_id", dep["donation_id"])["account_id"] == "ACC-NH"


def test_boa_pdf_idempotent_and_tag_preserved(db, monkeypatch):
    parsed = [{"date": "2026-03-10", "amount": 5000.0, "description": "ACH CREDIT ACME"}]
    monkeypatch.setattr(boa_pdf_import, "parse_pdf", lambda p: parsed)
    assert boa_pdf_import.ingest_one("/x/eStmt_2026-03.pdf")["inserted"] == 1
    assert _count("boa_pdf") == 1

    dep = webdb.rows("donations")[0]
    webdb.update_fields("donations", "donation_id", dep["donation_id"], {"account_id": "ACC-ACME"})

    assert boa_pdf_import.ingest_one("/x/boa_march_copy.pdf")["inserted"] == 0
    assert _count("boa_pdf") == 1
    assert webdb.one("donations", "donation_id", dep["donation_id"])["account_id"] == "ACC-ACME"


def test_stable_ids_are_filename_independent():
    a = chase_pdf_import._stable_id("2026-04-24", 25000.0, "Remote Online Deposit", 0)
    b = chase_pdf_import._stable_id("2026-04-24", 25000.0, "Remote Online Deposit", 0)
    assert a == b and "CHASEPDF" in a
    x = boa_pdf_import._donation_id("2026-03-10", 5000.0, 1)
    y = boa_pdf_import._donation_id("2026-03-10", 5000.0, 1)
    assert x == y and "BOAPDF" in x
