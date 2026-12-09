"""Location storage — the structured geoloc path on saveRecord.

The old free-text normalisation / Nominatim geocode-cache tests were removed with that code
(PR5); structured resolution now lives in tests/test_location_resolve.py and the gazetteer in
tests/test_gazetteer.py."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import server
import webdb


def test_save_record_resolves_geoname(crm_full):
    """saveRecord stores a geoname_id. Free text passed in the geoname_id field is resolved;
    an unmatched string is parked in location_note rather than lost. (The geoloc field
    replaced the old free-text `location` combo.)"""
    import gazetteer
    base = {"account_name": "Example Foundation"}
    # free text -> resolved to a real id whose display is canonical
    server.saveRecord(crm_full.user, {"table": "Accounts", "rowNum": "ACC-EXAMPLE",
                                      "values": dict(base, geoname_id="mumbai, maharashtra")})
    gid = webdb.one("accounts", "account_id", "ACC-EXAMPLE")["geoname_id"]
    assert gid and gazetteer.display(gid) == "Mumbai, Maharashtra"
    # a real id is stored verbatim
    server.saveRecord(crm_full.user, {"table": "Accounts", "rowNum": "ACC-EXAMPLE",
                                      "values": dict(base, geoname_id=gid)})
    assert webdb.one("accounts", "account_id", "ACC-EXAMPLE")["geoname_id"] == gid
    # unmatched free text -> parked in location_note, geoname_id cleared
    server.saveRecord(crm_full.user, {"table": "Accounts", "rowNum": "ACC-EXAMPLE",
                                      "values": dict(base, geoname_id="not shared by donor")})
    row = webdb.one("accounts", "account_id", "ACC-EXAMPLE")
    assert row["geoname_id"] == "" and row["location_note"] == "not shared by donor"
