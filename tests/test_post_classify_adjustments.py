"""_post_classify must never reclassify synthetic reconciliation rows.

Auto fee-adjustment rows (webdb.auto_fee_adjustments) are labelled
"<Platform> fee adjustment" and tagged 'Reconciliation' on purpose. The platform
name matches a POST_CLASSIFY keyword ("benevity"), so without the DON-ADJUST guard
the nightly reconcile flipped them to Platform-Payout every run.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from donations_ingest import _post_classify  # noqa: E402


def test_post_classify_skips_auto_fee_adjustment_rows():
    adj = {"donation_id": "DON-ADJUST-DON-CHASECSV-X-01",
           "donor_name": "Benevity-USA fee adjustment",
           "account_name": "Benevity-USA fee adjustment",
           "source": "auto_adjustment:benevity_fees",
           "tag_type": "Reconciliation"}
    # a genuine Benevity donor row that SHOULD be reclassified
    real = {"donation_id": "DON-CSV-ABC",
            "donor_name": "American Online Giving Foundation",
            "account_name": "", "source": "csv:ABC", "tag_type": ""}
    n = _post_classify([adj, real])
    assert adj["tag_type"] == "Reconciliation"          # untouched
    assert real["tag_type"] == "Platform-Payout"        # still reclassified
    assert n == 1                                        # only the real row counted


def test_guard_matches_by_id_or_source():
    # id-prefix alone is enough (source may be blank after a rebuild)
    r = {"donation_id": "DON-ADJUST-Y", "donor_name": "Crowdrise fee adjustment",
         "account_name": "", "source": "", "tag_type": "Reconciliation"}
    _post_classify([r])
    assert r["tag_type"] == "Reconciliation"
