"""Nightly reconciler — runs over the current donations table to
relink platform CSV rows to Chase deposits + flip Chase aggregator rows
to Bank-Deposit + classify noise. No sheet pulls, no CSV ingests; those
happen out-of-band (UI upload or backfill scripts).

Replaces the old `donations_ingest.py` cron entry now that the legacy
Google Sheet ingest is retired (DB is canonical, CSVs are direct).
"""
from __future__ import annotations

import sys

import webdb
from donations_ingest import reconcile_bank_deposits, _post_classify


def run() -> dict:
    # Benevity gifts imported twice (same transaction under two statements) out first, so they
    # are neither counted nor linked (benevity_link.remove_duplicate_gifts; idempotent).
    import benevity_link
    dupes = benevity_link.remove_duplicate_gifts()
    rows = webdb.rows("donations")
    n_noise = _post_classify(rows)
    stats = reconcile_bank_deposits(rows)
    with webdb._conn() as c:
        for r in rows:
            c.execute(
                "UPDATE donations SET bank_deposit_id=?, tag_type=?, "
                "account_id=? WHERE donation_id=?",
                (r.get("bank_deposit_id"), r.get("tag_type"),
                 r.get("account_id"), r["donation_id"]))
    stats["reclassified_noise"] = n_noise
    stats["benevity_duplicates"] = dupes
    # reconcile_bank_deposits put Stripe gifts on date guesses: restore the ledger links, then
    # settle the fee gaps (stripe_api_import.settle_links).
    import stripe_api_import
    stats.update(stripe_api_import.settle_links())
    # Every individual gift gets its own Individual account (+ contact). Runs
    # here so it covers both the nightly reconcile and post-import reconciles.
    stats["individual_accounts"] = webdb.ensure_individual_accounts()
    return stats


if __name__ == "__main__":
    print("reconcile_only:", run())
    sys.exit(0)
