"""Workplace-Match ingest credits the EMPLOYEE (donor-primary), not the employer.

Regression guard for the split-brain bug: the manual tag (mapDonation) and the
post-hoc normaliser (cleanWorkplaceMatches) both credit the individual whose gift
triggered the match, but the ingest matcher used to credit the employer — so every
re-ingest fought the normaliser. match_donation now mirrors the donor-primary model:
employee keeps the giving credit, employer is stored as text (legal_entity/company).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import donations_ingest as di


def _idx(acct=None, contact_by_email=None, alias=None):
    """A hand-built match index tuple:
    (acct_by_norm, contact_by_norm, contact_by_email, contact_account, alias_by_norm)."""
    return ({di._norm(k): v for k, v in (acct or {}).items()},
            {},
            {(e or "").lower(): c for e, c in (contact_by_email or {}).items()},
            {},
            {di._norm(k): v for k, v in (alias or {}).items()})


def test_wm_credits_employee_not_employer():
    # Both the employee and the employer have accounts; the match must land on the
    # employee, and the employer must survive only as text.
    idx = _idx(acct={"Asha Example": "USA-ASHAEXAMPLE", "Acme Match Foundation": "ACC-WAM"})
    d = {"tag_type": "Workplace-Match", "donor_name": "Asha Example",
         "account_name": "Acme Match Foundation", "company": "Acme Match Foundation",
         "legal_entity": "Acme Match Foundation"}
    di.match_donation(d, idx)
    assert d["account_id"] == "USA-ASHAEXAMPLE"      # employee credited
    assert d["contact_id"] == ""
    assert d["legal_entity"] == "Acme Match Foundation"   # employer kept as text
    assert d["company"] == "Acme Match Foundation"


def test_wm_resolves_employee_by_email():
    idx = _idx(acct={"Jane Roe": "ACC-JANE"},
               contact_by_email={"jane@corp.example.com": "CON-JANE"})
    # No account-name hit for the donor; email on the contact resolves it.
    idx[3]["CON-JANE"] = "Jane Roe"  # contact_account: cid -> account_name
    d = {"tag_type": "Workplace-Match", "donor_name": "Jane Roe",
         "donor_email": "jane@corp.example.com", "account_name": "BigCo Match Pool",
         "legal_entity": "BigCo Match Pool"}
    di.match_donation(d, idx)
    assert d["contact_id"] == "CON-JANE"
    assert d["account_id"] == "ACC-JANE"
    assert d["legal_entity"] == "BigCo Match Pool"   # employer text preserved


def test_wm_unresolved_employee_is_unmapped_never_employer():
    # Employer HAS an account but the employee doesn't resolve → the row is left
    # unmapped (blank), NOT silently credited to the employer.
    idx = _idx(acct={"Acme.org": "ACC-ACMEORG"})
    d = {"tag_type": "Workplace-Match", "donor_name": "Unknown Person",
         "account_name": "Acme.org", "legal_entity": "Acme.org"}
    di.match_donation(d, idx)
    assert d["account_id"] == ""       # NOT ACC-ACMEORG
    assert d["legal_entity"] == "Acme.org"
