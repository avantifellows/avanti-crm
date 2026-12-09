"""Live cashflow/grant pull from Google Sheets, with a CSV fallback. We don't hit the
network in tests — pin the fallback wiring and the blank-row drop only."""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import build_model  # noqa: E402
import sheets_pull  # noqa: E402


def test_fetch_none_without_creds(monkeypatch):
    monkeypatch.setattr(sheets_pull, "_credentials", lambda: None)
    assert sheets_pull.fetch_grants_df() is None


def test_load_finance_falls_back_to_csv(monkeypatch, tmp_path):
    # No live sheet → read the CSV. Point at a temp CSV so the test doesn't depend on
    # the (gitignored, VM-only) data/sources/donor_budget.csv being present in CI.
    monkeypatch.setattr(sheets_pull, "fetch_grants_df", lambda *a, **k: None)
    import datastore
    csv = tmp_path / "donor_budget.csv"
    csv.write_text("Grant Code,Donor Code,Name of the Donor,Grant Name\nEXF-MUM,EXF,EXF,Test prep\n")
    monkeypatch.setattr(datastore, "source", lambda name: str(csv))
    g = build_model._load_finance_grants()
    assert len(g) and "Grant Code" in g.columns, "fallback reads the CSV"


def test_load_finance_prefers_live_sheet(monkeypatch):
    live = pd.DataFrame({"Grant Code": ["X-1"], "Donor Code": ["X"],
                         "Name of the Donor": ["X"], "Grant Name": ["G"],
                         "Funds_Expected_Apr 26": ["100"]})
    monkeypatch.setattr(sheets_pull, "fetch_grants_df", lambda *a, **k: live)
    g = build_model._load_finance_grants()
    assert list(g["Grant Code"]) == ["X-1"], "live sheet wins over the CSV"
