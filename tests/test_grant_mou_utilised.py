"""grants.mou_status + utilised_amount / utilised_as_of (grant_mou_utilised.py, Dec 2026)."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import grant_mou_utilised as gmu  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    import datastore
    import webdb
    path = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    webdb.insert("accounts", {"account_id": "ACC-T", "account_name": "Test Foundation", "archived": ""})
    webdb.insert("grants", {"grant_id": "GR-X", "grant_code": "GR-X", "account": "Test Foundation",
                            "grant_name": "Other", "status": "Approved", "entity": "AF India",
                            "currency": "INR", "archived": "", "fy27_amount": "5000000",
                            "fy27_carry": "1000000", "fy28_amount": "2000000"})
    return webdb


def test_mou_status_enum_matches_the_module():
    import server
    assert server.ENUMS["mou_status"] == ["Attached", "Draft", "WIP", "No MoU"] == gmu.MOU_STATUSES


# --- utilised % -------------------------------------------------------------------------------
@pytest.mark.parametrize("entity,as_of,year", [
    ("AF India", "2026-11-30", 27), ("AF India", "2027-03-31", 27), ("AF India", "2027-04-01", 28),
    ("AF USA", "2026-11-30", 26), ("AF USA", "2027-01-02", 27)])
def test_as_of_year_follows_each_entitys_calendar(entity, as_of, year):
    assert gmu.as_of_year(entity, as_of) == year


def test_pct_is_against_funds_available_of_the_as_of_year():
    import server
    g = {"entity": "AF India", "fy27_amount": "5000000", "fy27_carry": "1000000",
         "utilised_amount": "4500000", "utilised_as_of": "2026-11-30"}
    assert gmu.view(g, server._funds_available) == {"utilised_year": 27, "utilised_base": 6000000.0,
                                                    "utilised_pct": 75}
    blank = {"utilised_year": "", "utilised_base": "", "utilised_pct": ""}
    assert gmu.view({**g, "utilised_as_of": ""}, server._funds_available) == blank   # no date, no %
    assert gmu.view({**g, "utilised_amount": ""}, server._funds_available) == blank
    assert gmu.view({**g, "utilised_as_of": "2028-06-01"}, server._funds_available)["utilised_pct"] == ""   # FY29: nothing available


def test_inline_edits_validate_and_show_on_giving_and_the_grant_page(db):
    import server
    assert server.setInlineField("u", "grant", "GR-X", "utilised_amount", "₹45,00,000")["value"] == "4500000"
    with pytest.raises(Exception):
        server.setInlineField("u", "grant", "GR-X", "utilised_amount", "about half")
    server.setInlineField("u", "grant", "GR-X", "utilised_as_of", "2026-11-30")
    with pytest.raises(ValueError):
        server.setInlineField("u", "grant", "GR-X", "mou_status", "Signed")
    server.setInlineField("u", "grant", "GR-X", "mou_status", "Attached")
    row = next(g for g in server.getPipeline("u")["AF India"]["grants"] if g["grant_id"] == "GR-X")
    assert (row["mou_status"], row["utilised_pct"], row["utilised_year"]) == ("Attached", 75, 27)
    assert server.getGrantFull("u", "GR-X")["utilised"]["utilised_pct"] == 75
    assert gmu.getGrantUtilised("u", "GR-X")["utilised_pct"] == 75


def test_form_carries_the_new_fields():
    import server
    f = {x["name"]: x for x in server.SCHEMA["Grants"]["fields"]}
    assert f["mou_status"]["type"] == "enum" and f["utilised_amount"]["type"] == "number"
    assert f["utilised_as_of"]["type"] == "date" and f["utilisation"]["label"] == "Utilisation rule"


def test_connector_can_patch_them_and_the_amount_is_money():
    import agent_rpc
    assert {"mou_status", "utilised_amount", "utilised_as_of"} <= agent_rpc.FIELDS["Grants"]
    assert "utilised_amount" in agent_rpc.MONEY["Grants"] and "utilised_as_of" in agent_rpc._DATES
