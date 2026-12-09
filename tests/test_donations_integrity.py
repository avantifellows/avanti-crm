"""Regression guard for donations-table integrity invariants.

Mirrors the queries in scripts/audit_donations.sql (the standing DB-sanity
check). Self-contained — builds a tiny synthetic DB so it runs in CI without
the prod snapshot. Asserts the invariants we established are real and that the
audit queries actually catch the bugs they're meant to.

Covered here:
  D: no donation may point to an account_id that doesn't exist (the dead-account bug)
  E: donation_ids are unique and every row has a non-blank source

A (Benevity missing WM leg) and B (orphan WM) are tracked as known-open in the
plan §4G until the match-attribution fix lands; not asserted zero here yet.
"""
from __future__ import annotations

import sqlite3

import pytest

# --- the audit queries under test (kept in sync with scripts/audit_donations.sql) ---

Q_DANGLING_ACCOUNT = """
SELECT d.account_id, COUNT(*) AS n
FROM donations d
WHERE COALESCE(d.account_id, '') <> ''
  AND NOT EXISTS (SELECT 1 FROM accounts a WHERE a.account_id = d.account_id)
GROUP BY d.account_id
"""

Q_DUP_IDS = """
SELECT COUNT(*) FROM (
  SELECT donation_id FROM donations GROUP BY donation_id HAVING COUNT(*) > 1
)
"""

Q_BLANK_SOURCE = "SELECT COUNT(*) FROM donations WHERE COALESCE(source, '') = ''"


def _db(rows, accounts=("ACC-REAL",)):
    """Build an in-memory donations+accounts DB from (donation_id, account_id,
    source) tuples."""
    c = sqlite3.connect(":memory:")
    c.execute("CREATE TABLE accounts (account_id TEXT PRIMARY KEY)")
    c.executemany("INSERT INTO accounts VALUES (?)", [(a,) for a in accounts])
    c.execute("CREATE TABLE donations (donation_id TEXT, account_id TEXT, source TEXT)")
    c.executemany("INSERT INTO donations VALUES (?,?,?)", rows)
    return c


def test_clean_data_passes_all_invariants():
    c = _db([
        ("DON-1", "ACC-REAL", "csv:X"),
        ("DON-2", "", "stripe_api"),        # untagged is fine
        ("DON-3", "ACC-REAL", "chase_csv:y"),
    ])
    assert c.execute(Q_DANGLING_ACCOUNT).fetchall() == []
    assert c.execute(Q_DUP_IDS).fetchone()[0] == 0
    assert c.execute(Q_BLANK_SOURCE).fetchone()[0] == 0


def test_query_D_catches_dangling_account():
    # The dead-account bug: a donation tagged to an account that no longer exists.
    c = _db([
        ("DON-1", "ACC-REAL", "csv:X"),
        ("DON-2", "ACC-GONE", "chase_csv:y"),   # ACC-GONE not in accounts
    ])
    bad = c.execute(Q_DANGLING_ACCOUNT).fetchall()
    assert bad == [("ACC-GONE", 1)]


def test_query_E_catches_dup_ids_and_blank_source():
    c = _db([
        ("DON-1", "ACC-REAL", "csv:X"),
        ("DON-1", "ACC-REAL", "csv:X"),   # duplicate id
        ("DON-2", "ACC-REAL", ""),         # blank source
    ])
    assert c.execute(Q_DUP_IDS).fetchone()[0] == 1
    assert c.execute(Q_BLANK_SOURCE).fetchone()[0] == 1


@pytest.mark.parametrize("account_id", ["ACC-REAL", ""])
def test_valid_or_untagged_account_never_flags_D(account_id):
    c = _db([("DON-1", account_id, "csv:X")])
    assert c.execute(Q_DANGLING_ACCOUNT).fetchall() == []
