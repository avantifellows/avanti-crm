"""Regression guard for the shared importer tag-preservation helpers
(donations_ingest.snapshot_manual_tags / restore_manual_tags).

Every CSV importer re-ingests by DELETE-ing a source and re-inserting. These
helpers preserve MANUAL account assignments across that cycle while letting
auto-matched rows be re-derived — so a re-upload never wipes a human tag, and a
stale auto tag_type never gets frozen onto a row the importer now reclassifies.
"""
from __future__ import annotations

import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import donations_ingest as di  # noqa: E402


def test_restore_applies_manual_tag():
    snap = {"DON-1": {"account_id": "ACC-REAL", "contact_id": "C-9",
                      "account_name": "Jane Co", "donor_name": "Jane",
                      "company": "Google", "tag_type": "Workplace-Match",
                      "tag_source": "manual_audit", "tag_reason": "verified",
                      "tagged_by": "owner", "tagged_at": "2026-06-01"}}
    row = {"donation_id": "DON-1", "account_id": "", "tag_type": "Individual",
           "account_name": "raw descriptor"}
    di.restore_manual_tags(row, snap)
    assert row["account_id"] == "ACC-REAL"          # manual account restored
    assert row["tag_type"] == "Workplace-Match"     # manual tag wins over auto
    assert row["account_name"] == "Jane Co"
    assert row["tag_source"] == "manual_audit"      # provenance kept


def test_restore_ignores_auto_tag():
    # Auto-matched prior row (csv_donor) must NOT be frozen — the importer's fresh
    # logic + match_donation re-derive it deterministically.
    snap = {"DON-1": {"account_id": "ACC-OLD", "tag_type": "Individual",
                      "tag_source": "csv_donor", "contact_id": "",
                      "account_name": "", "donor_name": "", "company": "",
                      "tag_reason": "", "tagged_by": "", "tagged_at": ""}}
    row = {"donation_id": "DON-1", "account_id": "ACC-NEW",
           "tag_type": "Workplace-Match"}
    di.restore_manual_tags(row, snap)
    assert row["account_id"] == "ACC-NEW"           # not overwritten
    assert row["tag_type"] == "Workplace-Match"     # not frozen back


def test_restore_noop_when_no_prior():
    row = {"donation_id": "DON-X", "account_id": "ACC-NEW", "tag_type": "Individual"}
    di.restore_manual_tags(row, {})
    assert row == {"donation_id": "DON-X", "account_id": "ACC-NEW", "tag_type": "Individual"}


def test_snapshot_captures_tag_columns():
    c = sqlite3.connect(":memory:")
    cols = ", ".join(("donation_id", "source") + di._PRESERVE_COLS)
    c.execute(f"CREATE TABLE donations ({cols})")
    c.execute(
        "INSERT INTO donations (donation_id, source, account_id, tag_source) "
        "VALUES ('DON-1', 'csv:x', 'ACC-REAL', 'manual_audit')")
    c.execute(
        "INSERT INTO donations (donation_id, source, account_id, tag_source) "
        "VALUES ('DON-2', 'csv:other', 'ACC-Z', 'manual_audit')")
    snap = di.snapshot_manual_tags(c, "csv:x")
    assert set(snap) == {"DON-1"}                   # only the requested source
    assert snap["DON-1"]["account_id"] == "ACC-REAL"
    assert snap["DON-1"]["tag_source"] == "manual_audit"


def test_restore_keeps_a_manual_not_a_gift():
    # A person untagged a mistagged gift (an event-cost reimbursement, Dec 2026): manual
    # Reimbursement, no account. Re-import re-matched the donor by name; restore must undo that.
    snap = {"DON-1": {"account_id": "", "contact_id": "", "account_name": "Example Foundation",
                      "donor_name": "", "company": "", "tag_type": "Reimbursement",
                      "tag_source": "manual_ui", "tag_reason": "event cost reimbursement",
                      "tagged_by": "v@x", "tagged_at": "2026-12-04"}}
    row = {"donation_id": "DON-1", "account_id": "ACC-EXAMPLE", "contact_id": "C-1",
           "tag_type": "Institution", "account_name": "Example Foundation"}
    di.restore_manual_tags(row, snap)
    assert row["tag_type"] == "Reimbursement"
    assert row["account_id"] == "" and row["contact_id"] == ""
    assert row["tag_reason"] == "event cost reimbursement" and row["tagged_by"] == "v@x"


def test_every_reconcile_pass_uses_the_one_noise_set():
    # Six importers each kept their own copy of the noise tags and none had "Not a donation",
    # so a credit set to it got its donor re-attached on the next pull. They read the constant now.
    import pathlib
    root = pathlib.Path(di.__file__).parent
    for f in ("server.py", "stripe_fc_import.py", "stripe_api_import.py", "donations_ingest.py",
              "chase_csv_import.py", "razorpay_api_import.py"):
        assert '_NOISE = {"Reimbursement"' not in (root / f).read_text(), f
