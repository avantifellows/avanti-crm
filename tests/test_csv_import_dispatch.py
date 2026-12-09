"""Pins the plain-CSV import RPCs to their shared `_csv_import` tail.

The Chase-CSV / GiveFreely / Bonterra / Fidelity importers are thin shims that
all defer to `_csv_import(module_name, log_id, user, csvText, filename)`. This
test monkeypatches that helper to capture its args, so a future rename of a
module or a wrong log-id tag is caught without needing real CSV fixtures or a DB.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import server  # noqa: E402

from tests.conftest import USER  # noqa: E402

# RPC -> (expected module_name, expected log_id)
CASES = {
    "importChaseCSV":     ("chase_csv_import", "chase-csv"),
    "importGiveFreelyCSV": ("givefreely_csv_import", "givefreely-csv"),
    "importBonterraCSV":  ("bonterra_csv_import", "bonterra-csv"),
    "importFidelityCSV":  ("fidelity_csv_import", "fidelity-csv"),
}


@pytest.mark.parametrize("rpc_name,expected", CASES.items())
def test_csv_import_dispatch(rpc_name, expected, monkeypatch):
    captured = {}

    def fake(module_name, log_id, user, csvText, filename):
        captured.update(module_name=module_name, log_id=log_id, user=user,
                        csvText=csvText, filename=filename)
        return {"rows_inserted": 3}

    monkeypatch.setattr(server, "_csv_import", fake)
    res = getattr(server, rpc_name)(USER, "a,b,c\n1,2,3", "file.csv")

    assert res == {"rows_inserted": 3}                       # return passes through
    assert (captured["module_name"], captured["log_id"]) == expected
    assert captured["user"] == USER
    assert captured["csvText"] == "a,b,c\n1,2,3"
    assert captured["filename"] == "file.csv"
