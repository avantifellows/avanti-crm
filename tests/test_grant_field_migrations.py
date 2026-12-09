"""Grant money columns store plain digits (`webdb._migrate_grant_money_format`).

`grants.fyNN_amount` is TEXT. A grant once held "6,03,66,800": the app reads money through
`server._num`, which strips commas, so the UI showed ₹6.03 cr while SQL, the MCP connector and
every CSV consumer read ₹6. The migration strips the decoration; anything it cannot parse is
left where a human sees it.
"""
import pytest

USER = "owner@example.org"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    import datastore
    import webdb

    path = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", path)
    monkeypatch.setattr(webdb, "DB_PATH", path, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    return webdb


def _add(webdb, gid, code, **fields):
    webdb.insert("grants", dict({"grant_id": gid, "grant_code": code, "account": "X",
                                 "grant_name": code, "status": "Approved",
                                 "entity": "AF India", "created_by": "t",
                                 "created_at": webdb.now_iso()}, **fields))


def test_indian_grouping_is_stripped_from_grant_money(db):
    _add(db, "GR-ctd", "EXF-ALM", fy27_amount="6,03,66,800", fy27_carry="1,000")
    db._migrate_grant_money_format()
    row = db.one("grants", "grant_id", "GR-ctd")
    assert row["fy27_amount"] == "60366800" and row["fy27_carry"] == "1000"


def test_it_is_idempotent_and_leaves_clean_values_alone(db):
    _add(db, "GR-ok", "ACM-SCH", fy27_amount="47948550")
    db._migrate_grant_money_format()
    db._migrate_grant_money_format()
    assert db.one("grants", "grant_id", "GR-ok")["fy27_amount"] == "47948550"


def test_currency_symbols_are_stripped_too(db):
    """The gap the first version left: it stripped commas only, so one grant's comma-only
    fy27 was cleaned while its ₹-prefixed fy28-fy30 — ₹13.7 cr of a funder's money — survived
    unreadable. One strip rule now, shared with the write path."""
    _add(db, "GR-ctd", "EXF-ALM", fy27_amount="6,03,66,800",
         fy28_amount="\u20b958,967,875", fy29_amount="\u20b943,223,750")
    db._migrate_grant_money_format()
    row = db.one("grants", "grant_id", "GR-ctd")
    assert row["fy27_amount"] == "60366800"
    assert row["fy28_amount"] == "58967875" and row["fy29_amount"] == "43223750"


def test_the_write_path_and_the_migration_agree(db):
    """Two definitions of "decoration" is how the ₹ rows survived. One owner now."""
    import grant_guards as gg

    for raw in ("\u20b958,967,875", "6,03,66,800", " 1 000 ", "$4,500"):
        assert gg.clean_amount("fy27_amount", raw) == gg.normalise_amount(raw)


def test_money_that_is_not_a_number_is_left_visible(db, capsys):
    """Rewriting money nobody can parse is worse than leaving it where a human sees it."""
    _add(db, "GR-junk", "JNK-ORG", fy27_amount="about 6,00,000")
    # Live on prod: one US grant holds the literal "set" in fy29_amount.
    _add(db, "GR-set", "USA-EXAMPLE", fy29_amount="set")
    db._migrate_grant_money_format()
    assert db.one("grants", "grant_id", "GR-junk")["fy27_amount"] == "about 6,00,000"
    assert "LEFT ALONE" in capsys.readouterr().out


def test_surplus_use_is_a_grant_form_enum():
    import server
    f = next(f for f in server.SCHEMA["Grants"]["fields"] if f["name"] == "surplus_use")
    assert f["type"] == "enum" and server.ENUMS["surplus_use"] == ["Yes", "No"]


