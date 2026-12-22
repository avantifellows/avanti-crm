"""asks_retire.py, the one-shot that carries over what people recorded on individual asks."""
from __future__ import annotations

import datetime as dt

import pytest

import asks_retire as ar

USER = "asha@example.org"
TODAY = dt.date.today()
US = "AF USA"


@pytest.fixture()
def db(tmp_path, monkeypatch):
    import datastore
    import server
    import webdb
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setenv("AVANTI_DATASTORE", "sqlite")
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setattr(datastore, "TABLES_DIR", tmp_path, raising=False)
    webdb.ensure_schema()
    monkeypatch.setattr(server, "_is_editor", lambda u: u == USER)
    return webdb


def _acct(db, aid, gift=None, typ="Individual"):
    db.insert("accounts", {"account_id": aid, "account_name": f"{aid} Example", "type": typ})
    if gift:
        db.insert("donations", {"donation_id": f"D-{aid}", "account_id": aid, "entity": US, "currency": "USD",
                                "date": gift, "amount": "1000"})


def _ask(db, aid, status="open", manual="1", amount="1000", when="", updated="2026-01-01"):
    db.insert("target_gifts", {"target_id": f"{aid}:{US}", "account_id": aid, "entity": US, "amount": amount,
                               "currency": "USD", "status": status, "manual": manual, "expected_date": when,
                               "updated_at": updated})


def _seed(db):
    this, last = f"{TODAY.year}-01-02", f"{TODAY.year - 1}-06-01"
    nxt = f"{TODAY.year + 1}-06-01"
    _acct(db, "NEW"); _ask(db, "NEW", "asked", when=nxt, amount="5000")
    _acct(db, "MEET"); _ask(db, "MEET", "open", amount="0")
    _acct(db, "MORE", this); _ask(db, "MORE", amount="2500", when=nxt)
    _acct(db, "SAME", this); _ask(db, "SAME", amount="1000", when=nxt)
    _acct(db, "COPY", this); _ask(db, "COPY", manual="", when=nxt)
    _acct(db, "NO", "2024-03-01"); _ask(db, "NO", "skipped")
    _acct(db, "BACK", this); _ask(db, "BACK", "skipped", updated="2020-01-01")
    _acct(db, "STALE", last); _ask(db, "STALE", amount="9000", when="2020-01-01")
    _acct(db, "OLD", f"{TODAY.year - 2}-06-01"); _ask(db, "OLD", "asked", amount="200", when=f"{TODAY.year}-12-31")
    _acct(db, "HAS"); _ask(db, "HAS", "asked")
    db.insert("grants", {"grant_id": "G-1", "grant_code": "HAS-X", "account": "HAS Example", "grant_name": "X",
                         "status": "Sent", "entity": US, "currency": "USD"})
    _ask(db, "GONE")


def _moves():
    return {r["ask"]["account_id"]: r["move"] for r in ar.plan()}


def test_the_plan_and_a_dry_run_writes_nothing(db, capsys):
    _seed(db)
    assert _moves() == {"NEW": "grant", "MEET": "grant", "MORE": "expected", "SAME": "drop", "COPY": "drop",
                        "NO": "no_renewal", "BACK": "drop", "STALE": "drop", "HAS": "drop", "GONE": "drop", "OLD": "drop"}
    assert ar.main(["--user", USER]) == 0
    assert "Dry run" in capsys.readouterr().out
    assert len(db.rows("grants")) == 1
    assert not any(a.get("renewal_amount") or a.get("no_renewal") for a in db.rows("accounts"))


def test_apply_writes_each_move_once(db):
    _seed(db)
    assert ar.main(["--user", USER, "--apply"]) == 0
    gs = {g["account"]: g for g in db.rows("grants")}
    new, meet = gs["NEW Example"], gs["MEET Example"]
    assert (new["status"], new["entity"], new["currency"]) == ("Sent", US, "USD")
    assert float(new[f"fy{(TODAY.year + 1) % 100}_amount"]) == 5000 and new["grant_code"]
    assert meet["status"] == "Qualified lead"
    a = {x["account_id"]: x for x in db.rows("accounts")}
    assert a["MORE"]["renewal_amount"] == "2500" and a["NO"]["no_renewal"] == "1"
    assert set(_moves().values()) == {"drop"}, "a second run finds nothing left to do"
    assert len(db.rows("target_gifts")) == 11, "the old rows stay"
