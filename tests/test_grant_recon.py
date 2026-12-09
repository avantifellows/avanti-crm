"""Grant record surgery: merging two grants, and moving a grant POC onto its account."""
from __future__ import annotations

import sqlite3

import webdb
from constants import GRANT_STATUS_ENDED


def test_merge_grant(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    c = sqlite3.connect(db)
    for t in ("grants", "grant_meetings", "reporting_timelines", "changelog"):
        c.executescript(webdb.HUMAN_DDL[t])
    c.execute("INSERT INTO grants(grant_id,account,grant_name,status,currency,fy27_amount) "
              "VALUES('EXF-ALM','Example Foundation','Example Futures Fellowship','Approved','INR',52600000)")
    c.execute("INSERT INTO grants(grant_id,account,grant_name,status,currency,fy27_amount,notes) "
              "VALUES('GR-DUP','Acme Trust','Funding for CoEs','Approved','INR',52600000,'extra context')")
    c.execute("INSERT INTO grant_meetings(grant_id) VALUES('GR-DUP')")
    c.commit(); c.close()
    monkeypatch.setattr(webdb, "DB_PATH", db)
    res = webdb.merge_grant("GR-DUP", "EXF-ALM", "tester")
    assert res["ok"] and res["keeper"] == "Example Futures Fellowship"
    c = sqlite3.connect(db)
    assert c.execute("SELECT COUNT(*) FROM grants WHERE grant_id='GR-DUP'").fetchone()[0] == 0  # dup gone
    assert float(c.execute("SELECT fy27_amount FROM grants WHERE grant_id='EXF-ALM'").fetchone()[0]) == 52600000  # not doubled
    assert "extra context" in (c.execute("SELECT notes FROM grants WHERE grant_id='EXF-ALM'").fetchone()[0] or "")  # folded
    assert c.execute("SELECT grant_id FROM grant_meetings").fetchone()[0] == "EXF-ALM"  # meeting moved
    c.close()



def test_grant_poc_moves_to_the_account(tmp_path, monkeypatch):
    """Retiring the per-grant FR POC: copy up into a blank account, never over a set one,
    then clear the column. The three cases that actually exist in the data."""
    db = str(tmp_path / "crm.sqlite")
    c = sqlite3.connect(db)
    for t in ("accounts", "grants", "changelog"):
        c.executescript(webdb.HUMAN_DDL[t])
    c.executemany("INSERT INTO accounts(account_id,account_name,fr_poc) VALUES(?,?,?)", [
        ("ACC-BLANK", "Acme Corp", ""),          # account has none → takes the grant's
        ("ACC-SET", "Sample Corp", "SP"),           # account disagrees → account wins
        ("ACC-SAME", "Acme Trust", "RK"),         # already agree
    ])
    c.executemany("INSERT INTO grants(grant_id,account,fr_poc) VALUES(?,?,?)", [
        ("G-BLANK", "Acme Corp", "SA"),
        ("G-SET", "Sample Corp", "PC"),
        ("G-SAME", "Acme Trust", "RK"),
        ("G-NONE", "Acme Trust", ""),
    ])
    c.commit(); c.close()
    monkeypatch.setattr(webdb, "DB_PATH", db); webdb._migrate_columns()

    webdb._migrate_grant_poc_to_account()
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    poc = {r["account_name"]: r["fr_poc"] for r in c.execute("SELECT account_name,fr_poc FROM accounts")}
    assert poc["Acme Corp"] == "SA"      # copied up — the only record of that owner
    assert poc["Sample Corp"] == "SP"       # NOT overwritten by the grant's PC
    assert poc["Acme Trust"] == "RK"
    assert c.execute("SELECT COUNT(*) FROM grants WHERE IFNULL(fr_poc,'')<>''").fetchone()[0] == 0
    c.close()

    webdb._migrate_grant_poc_to_account()   # idempotent: nothing left to move
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    assert {r["account_name"]: r["fr_poc"] for r in
            c.execute("SELECT account_name,fr_poc FROM accounts")}["Sample Corp"] == "SP"
    c.close()
