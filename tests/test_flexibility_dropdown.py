"""`grants.grant_flexibility` is picked, not typed: Flexible, Restricted, or blank (nobody has said).

It was a text box, so the same answer could be stored two ways and the Giving filter showed two
pills for it. `grant_guards.FLEXIBILITY` is the list. `tidy_flexibility` runs once per database and
only fixes spelling (spaces, capitals): it never turns a blank or a sentence into an answer.
"""
from __future__ import annotations

import pytest

import grant_guards as gg
from tests.conftest import USER
from tests.test_field_stages import _node, _page, needs_node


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


def _add(webdb, gid, flex, desc="", **kw):
    webdb.insert("grants", {"grant_id": gid, "grant_code": gid.replace("GR-", "EXF-"), "account": "Example Foundation",
                            "grant_name": gid, "status": "Approved", "entity": "AF India", "currency": "INR",
                            "grant_flexibility": flex, "flexibility_description": desc,
                            "created_by": "t", "created_at": webdb.now_iso(), **kw})


def _row(webdb, gid):
    return webdb.one("grants", "grant_id", gid)


# ---- saving ----

def test_the_form_field_is_a_list_of_two():
    import server
    f = next(f for f in server.SCHEMA["Grants"]["fields"] if f["name"] == "grant_flexibility")
    assert f["type"] == "enum"
    assert server._allowed_values(f["enum"]) == ["Flexible", "Restricted"]


@pytest.mark.parametrize("value", ["Flexible", "Restricted", ""])
def test_each_choice_saves_on_the_grant_page(db, value):
    import server
    _add(db, "GR-ONE", "Restricted" if value != "Restricted" else "", "Programme: teaching only.")
    assert server.setInlineField(USER, "grant", "GR-ONE", "grant_flexibility", value)["ok"]
    assert _row(db, "GR-ONE")["grant_flexibility"] == value
    assert _row(db, "GR-ONE")["flexibility_description"] == "Programme: teaching only."


@pytest.mark.parametrize("value", ["Flexible ", "flexible", "Only for the example school"])
def test_anything_else_is_refused_and_the_old_answer_stays(db, value):
    import server
    _add(db, "GR-ONE", "Restricted")
    with pytest.raises(ValueError, match="Flexible, Restricted"):
        server.setInlineField(USER, "grant", "GR-ONE", "grant_flexibility", value)
    assert _row(db, "GR-ONE")["grant_flexibility"] == "Restricted"


def test_the_connector_uses_the_same_list(db):
    import agent_rpc
    import server
    assert agent_rpc._clean(server, "Grants", "grant_flexibility", "Flexible") == "Flexible"
    with pytest.raises(ValueError, match="Flexible, Restricted"):
        agent_rpc._clean(server, "Grants", "grant_flexibility", "Only for the example school")


# ---- what was stored before ----

@pytest.mark.parametrize("stored,after", [
    ("Flexible ", "Flexible"), (" restricted", "Restricted"),
    ("Flexible", "Flexible"), ("Restricted", "Restricted"),
    ("", ""),                                                      # not an answer: stays blank
    ("Only for the example school", "Only for the example school"),  # a person has to read this one
])
def test_tidy_fixes_spelling_and_guesses_nothing(db, stored, after):
    _add(db, "GR-ONE", stored, "Kept as it is.")
    gg.tidy_flexibility()
    gg.tidy_flexibility()
    assert _row(db, "GR-ONE")["grant_flexibility"] == after
    assert _row(db, "GR-ONE")["flexibility_description"] == "Kept as it is."


def test_tidy_says_how_many_it_could_not_read(db, capsys):
    _add(db, "GR-ONE", "Only for the example school")
    gg.tidy_flexibility()
    out = capsys.readouterr().out
    assert "1 not on the list" in out and "example school" not in out


def test_tidy_has_run_on_a_database_that_has_started(db):
    with db._conn() as c:
        assert c.execute("SELECT 1 FROM app_config WHERE key='migration_done:grant_flexibility_tidy'").fetchone()


def test_both_choices_mean_what_they_say():
    assert gg.is_flexible({"grant_flexibility": "Flexible"})
    assert not gg.is_flexible({"grant_flexibility": "Restricted"})
    assert not gg.is_flexible({"grant_flexibility": ""})


# ---- the grant page ----

@needs_node
@pytest.mark.parametrize("flex", ["", "Flexible", "Restricted"])
def test_the_page_draws_a_dropdown_for_flexibility(flex):
    h = _node("(_inlineSelKV=function(k,i,f,v,o){return '<select '+f+'='+v+'>'+o.map(function(x){return x.value;}).join('|');},"
              "_gField({key:'grant_flexibility',cols:['grant_flexibility']},P,_gOpts(P.grant)))",
              _page(status="Signed", grant_flexibility=flex))
    assert f"<select grant_flexibility={flex}>Flexible|Restricted" in h


@needs_node
def test_the_page_offers_the_same_two_choices_as_the_server():
    assert [o["value"] for o in _node("_gOpts(P.grant).FLX", _page())] == gg.FLEXIBILITY


@needs_node
@pytest.mark.parametrize("flex,desc,picked,drawn", [
    ("", "", "Restricted", True),       # picking an answer brings the line to fill in
    ("", "", "", False),
    ("Restricted", "", "Flexible", False),   # already on the page: not a second one
    ("", "Any centre", "Flexible", False),
])
def test_picking_an_answer_brings_what_it_can_be_used_for(flex, desc, picked, drawn):
    p = _page(status="Signed", grant_flexibility=flex, flexibility_description=desc)
    assert ("What it can be used for" in _node(f"_gFlexRowOnPick(P.grant,{picked!r})", p)) is drawn
