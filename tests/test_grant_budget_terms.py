"""Line-item adherence + utilisation: the fields are validated, inline-editable and in the feed.

(Finance's first list of per-grant terms was loaded once on 2026-10-01 by a run-once
migration that has since been retired; these tests cover the fields themselves.)"""
import pytest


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
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Example Foundation",
                              "archived": ""})
    webdb.insert("grants", {"grant_id": "GR-other", "grant_code": "OTH-X",
                            "account": "Example Foundation", "grant_name": "GR-other",
                            "status": "Approved", "entity": "AF India", "currency": "INR",
                            "archived": ""})
    return webdb


def test_the_two_enums_hold_the_documented_values():
    import server
    assert {"Yes", "No"} <= set(server.ENUMS["line_item_adherence"])
    assert {"Full utilisation", "Carry forward allowed"} <= set(server.ENUMS["utilisation"])


def test_utilisation_is_inline_editable_validated_and_in_the_feed(db):
    import budget_feed
    import server
    assert server.setInlineField("u", "grant", "GR-other", "utilisation", "Carry forward allowed")["ok"]
    with pytest.raises(ValueError):
        server.setInlineField("u", "grant", "GR-other", "utilisation", "Partial")
    row = {g["crm_grant_id"]: g for g in budget_feed.grants_feed()["grants"]}["GR-other"]
    assert row["utilisation"] == "Carry forward allowed"
    assert row["line_item_adherence"] == ""
