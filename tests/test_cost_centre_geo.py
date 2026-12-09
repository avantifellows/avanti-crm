"""Cost-centre state/district derived from the centre name (for the funding filter)."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server


def _g(n):
    return server._cc_geo(n)


def test_pmu_maps_to_state():
    assert _g("Chattisgarh PMU") == {"state": "Chhattisgarh", "district": ""}
    assert _g("HP PMU")["state"] == "Himachal Pradesh"
    assert _g("UK PMU")["state"] == "Uttarakhand"
    # shared PMUs carry no state
    assert _g("JNV PMU")["state"] == "" and _g("Govt PMU Shared")["state"] == ""


def test_jnv_emrs_district_maps_to_state():
    assert _g("JNV Adilabad - CoE") == {"state": "Telangana", "district": "Adilabad"}
    assert _g("JNV South Canara - CoE")["state"] == "Karnataka"
    assert _g("JNV Nandurbar 2 - CoE") == {"state": "Maharashtra", "district": "Nandurbar"}   # trailing num dropped
    assert _g("EMRS Bhopal - CoE")["state"] == "Madhya Pradesh"
    assert _g("RGJNV Dehradun - CoE")["state"] == "Uttarakhand"
    assert _g("Meritorious School Mohali 2 - CoE")["state"] == "Punjab"


def test_city_nodals_and_foundations():
    assert _g("Mumbai - Andheri - Nodal") == {"state": "Maharashtra", "district": "Mumbai"}
    assert _g("Pune - FC Road - Nodal")["state"] == "Maharashtra"
    assert _g("Nagaland Foundation")["state"] == "Nagaland"
    assert _g("Online / Boot Camp - JNV Hyderabad Region")["state"] == "Telangana"


def test_functional_centres_have_no_state():
    for n in ("Admin", "Finance", "Tech", "CEO Office", "Fundraising"):
        assert _g(n) == {"state": "", "district": ""}
