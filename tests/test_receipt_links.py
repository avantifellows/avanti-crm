"""Regression guard for webdb._migrate_receipt_links.

The migration tags platform gifts (Stripe/Benevity/Fidelity/DAFs) with the
"platform-issued" sentinel and writes the AF-issued receipt URL for the matched
bank gifts from data/sources/receipt_links.json. A blank on a non-platform AF USA
gift is therefore a real receipt gap. Asserts the platform rule + idempotency
against a synthetic DB.
"""
from __future__ import annotations

import sqlite3

import webdb


def _make_db(path):
    c = sqlite3.connect(path)
    c.executescript(webdb.HUMAN_DDL["donations"])
    rows = [
        ("D-BENE", "Benevity-USA", "AF USA"),
        ("D-STRIPE", "Stripe", "AF USA"),
        ("D-FID", "Fidelity", "AF USA"),
        ("D-CHASE", "Chase", "AF USA"),     # bank gift, no link in map -> stays blank (gap)
        ("D-INDIA", "Razorpay", "AF India"),  # not AF USA -> untouched
    ]
    c.executemany(
        "INSERT INTO donations(donation_id,platform,entity,amount,tag_type) VALUES(?,?,?,1,'Institution')",
        rows)
    c.commit(); c.close()


def test_platform_sentinel_and_idempotent(tmp_path, monkeypatch):
    db = str(tmp_path / "crm.sqlite")
    _make_db(db)
    monkeypatch.setattr(webdb, "DB_PATH", db)

    webdb._migrate_receipt_links()
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    got = {r["donation_id"]: r["receipt_link"] for r in c.execute(
        "SELECT donation_id, receipt_link FROM donations")}
    assert got["D-BENE"] == "platform-issued"
    assert (got["D-STRIPE"] or "") == ""     # our own processor: AF issues the receipt
    assert got["D-FID"] == "platform-issued"
    assert (got["D-CHASE"] or "") == ""      # real gap stays blank
    assert (got["D-INDIA"] or "") == ""      # AF India untouched
    c.close()

    # idempotent: a second run changes nothing
    before = {k: v for k, v in got.items()}
    webdb._migrate_receipt_links()
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    after = {r["donation_id"]: r["receipt_link"] for r in c.execute(
        "SELECT donation_id, receipt_link FROM donations")}
    c.close()
    assert after == before
