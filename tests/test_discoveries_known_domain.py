"""A new email sender at an organisation whose domain the CRM already knows must still be proposed.

The pipeline links such a sender to the account by domain (apply_contact_links) before discoveries
are built; build_discoveries used to skip every linked contact, so these people never became live
contacts.
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import webdata

NOW = pd.Timestamp("2026-10-15", tz="UTC")


def _contacts():
    return pd.DataFrame([
        {"contact_id": "C-new-linked", "full_name": "Sanjay Y", "primary_email": "sanjay@acmepharma.test",
         "account_id": "ACC-ACMEPH", "notes": "Auto-added from email enrichment (first seen 2026-10-01, domain acmepharma.test)"},
        {"contact_id": "C-new", "full_name": "New Person", "primary_email": "p@newcoorg.test",
         "account_id": "", "notes": "Auto-added from email enrichment (first seen 2026-10-02, domain newcoorg.test)"},
        {"contact_id": "C-live", "full_name": "Live Person", "primary_email": "live@acmepharma.test",
         "account_id": "ACC-ACMEPH", "notes": "Added by the contact-gate rescreen: First seen 2026-10-02."},
        {"contact_id": "C-old", "full_name": "Old", "primary_email": "old@acmepharma.test",
         "account_id": "", "notes": "Auto-added from email enrichment (first seen 2026-08-01, domain acmepharma.test)"},
    ])


def test_known_domain_sender_becomes_a_discovery():
    accounts = pd.DataFrame([{"account_id": "ACC-ACMEPH", "account_name": "Acme Pharma", "domain": "acmepharma.test"}])
    out = webdata.build_discoveries(_contacts(), accounts, pd.DataFrame(), now=NOW)
    ids = set(out["discovery_id"]) if not out.empty else set()
    assert "contact:sanjay@acmepharma.test" in ids          # linked by domain - now proposed
    assert "contact:p@newcoorg.test" in ids              # unlinked - as before
    assert "contact:live@acmepharma.test" not in ids        # a live contact is never re-proposed
    assert "contact:old@acmepharma.test" not in ids         # outside the 30-day window
