"""saveRecord reports when it inline-creates a new institution (so the UI can confirm)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server


def test_saverecord_flags_new_institution_then_matches(crm_full):
    r = server.saveRecord(crm_full.user, {"table": "Contacts",
                                          "values": {"full_name": "X", "institution": "Brand New Inst ABC"}})
    assert r["created_institution"] == "Brand New Inst ABC"        # created → flagged
    r2 = server.saveRecord(crm_full.user, {"table": "Contacts",
                                           "values": {"full_name": "Y", "institution": "Brand New Inst ABC"}})
    assert r2["created_institution"] == ""                         # matched existing → no flag
    assert server.saveRecord(crm_full.user, {"table": "Contacts",
                                             "values": {"full_name": "Z"}})["created_institution"] == ""  # none
