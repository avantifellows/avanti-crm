"""Tests for the read-only finance ingestion transforms (pure, no Sheets)."""

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_model as bf


def test_month_key():
    assert bf.month_key("Apr 26") == "2026-04"
    assert bf.month_key("Jan 27") == "2027-01"
    assert bf.month_key("Mar 27") == "2027-03"
    assert bf.month_key("garbage") is None
    assert bf.month_key("") is None


def test_unpivot_cashflows():
    grants = pd.DataFrame({
        "Grant Code": ["G1", "G2"],
        "Name of the Donor": ["Acme", "Sample Corp"],
        "Grant Name": ["GenEd", "STEM"],
        "Funds_Expected_Apr 26": [100, 0],     # G2 zero → dropped
        "Funds_Expected_May 26": [200, 50],
        "Budgeted_Spend_Apr 26": [10, 0],
    })
    cf = bf.unpivot_cashflows(grants)
    assert len(cf) == 4  # 3 expected + 1 budgeted_spend
    assert set(cf["kind"]) == {"expected", "budgeted_spend"}
    assert set(cf.loc[cf.kind == "expected", "month"]) == {"2026-04", "2026-05"}
    g1apr = cf[(cf.kind == "expected") & (cf.month == "2026-04")].iloc[0]
    assert g1apr["amount"] == 100 and g1apr["grant_code"] == "G1" and g1apr["donor"] == "Acme"
    # identity columns renamed to snake_case
    assert {"grant_code", "donor", "grant_name", "month", "kind", "amount"} <= set(cf.columns)


