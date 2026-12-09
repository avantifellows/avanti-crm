"""Phase 2A/2B — employer_account_id FK + employer soft-credit view.

A workplace match is credited to the EMPLOYEE (donor-primary); employer_account_id
links it to the employer's account for a display-only soft-credit view. The match must
NOT count in the employer's giving totals (no double-count) — it counts once, under the
individual.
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

    monkeypatch.setenv("AVANTI_FAKE_LLM", "1")
    monkeypatch.setenv("AVANTI_FAKE_DRIVE", "1")
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    # An archived duplicate of the employer, inserted FIRST — must never win the name join.
    webdb.insert("accounts", {"account_id": "ACC-EMP-OLD", "account_name": "Acme Match Foundation",
                              "type": "Foundation", "archived": "1"})
    webdb.insert("accounts", {"account_id": "ACC-EMP", "account_name": "Acme Match Foundation",
                              "type": "Foundation", "archived": ""})
    webdb.insert("accounts", {"account_id": "ACC-ASHAEX", "account_name": "Asha Example",
                              "type": "Individual", "archived": ""})
    # Workplace-Match credited to the EMPLOYEE, employer as text, employer_account_id blank.
    webdb.insert("donations", {"donation_id": "DON-WM", "account_id": "ACC-ASHAEX",
                               "tag_type": "Workplace-Match", "amount": 50000, "currency": "USD",
                               "date": "2026-05-12", "legal_entity": "Acme Match Foundation",
                               "company": "Acme Match Foundation", "entity": "AF USA",
                               "donor_name": "Acme Match Foundation"})
    return p


def test_backfill_links_live_employer_not_archived(db):
    import webdb
    webdb._migrate_wm_employer_account()
    row = webdb.one("donations", "donation_id", "DON-WM")
    assert row["employer_account_id"] == "ACC-EMP"      # live, never the archived dup
    # idempotent — re-running changes nothing
    webdb._migrate_wm_employer_account()
    assert webdb.one("donations", "donation_id", "DON-WM")["employer_account_id"] == "ACC-EMP"


def test_getdonorfull_employer_soft_credit(db):
    import server
    import webdb
    webdb._migrate_wm_employer_account()
    p = server.getDonorFull("tester", "ACC-EMP")
    wm = p.get("workplace_matches") or []
    assert len(wm) == 1
    assert wm[0]["employee_account_id"] == "ACC-ASHAEX"
    assert wm[0]["employee_name"] == "Asha Example"
    assert wm[0]["amount"] == 50000
    # the match is soft credit — NOT in the employer's own donation rows
    dons = (p.get("donations") or {}).get("rows") or []
    assert all(d.get("donation_id") != "DON-WM" for d in dons)


def test_getpipeline_no_double_count(db):
    import server
    import webdb
    webdb._migrate_wm_employer_account()
    usa = server.getPipeline("tester").get("AF USA", {})
    inst_ids = {i.get("account_id") for i in usa.get("institutions", [])}
    assert "ACC-EMP" not in inst_ids     # employer's institution total excludes the match
