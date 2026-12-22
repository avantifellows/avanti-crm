"""Donors who give without a grant (donor_renewal.py): standing, expected renewal, next move, the
account page's Renewal box, and the RPC that sets the amount."""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

import donor_renewal as dr

USER = "asha@example.org"
IN, US = "AF India", "AF USA"
T = dt.date(2026, 12, 22)          # AF India FY27, AF USA 2026
MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"


def _g(date, amount=50000, ent=IN, aid="A", **kw):
    return {"donation_id": f"D-{aid}-{ent}-{date}", "account_id": aid, "entity": ent, "date": date,
            "amount": str(amount), "currency": dr.currency(ent), **kw}


def _gave(*gifts):
    return dr.index(list(gifts)).get("A", {})


@pytest.mark.parametrize("gifts,want", [
    ([_g("2026-05-01")], "Committed"),                       # this Indian year
    ([_g("2026-03-01")], "Renewals"),                        # last Indian year
    ([_g("2025-03-01")], "Lapsed"),                          # the year before that
    ([_g("2026-03-01", 500, US)], "Committed"),              # AF USA counts calendar years
    ([_g("2025-03-01"), _g("2026-02-01", 500, US)], "Committed"),   # money in this year counts anywhere
    ([_g("2025-03-20"), _g("2025-02-01", 500, US)], "Lapsed"),      # else the entity they gave to last decides
    ([], ""),
])
def test_standing(gifts, want):
    assert dr.standing(_gave(*gifts), "", T) == want


def test_not_renewing_reads_lapsed_but_a_gift_this_year_still_counts():
    assert dr.standing(_gave(_g("2026-03-01")), "1", T) == "Lapsed"
    assert dr.standing(_gave(_g("2026-05-01")), "1", T) == "Committed"


def test_expected_is_the_last_gift_unless_someone_set_an_amount_for_that_year():
    s = _gave(_g("2025-06-01", 30000), _g("2026-01-10", 20000), _g("2026-01-11", 500, tag_type="Workplace-Match"))[IN]
    yy = dr.target_year(s["by"], IN, T)
    assert yy == 27 and dr.expected({}, s, IN, yy, T) == 20000, "the last gift, not the year's total or a match"
    a = {"renewal_amount": "80000", "renewal_entity": IN, "renewal_year": "27"}
    assert dr.expected(a, s, IN, yy, T) == 80000
    assert dr.expected(a, s, IN, 28, T) == 0, "an amount set for one year does not carry into the next"
    assert dr.expected({}, {}, US, 27, T) == 0


def test_a_regular_giver_is_expected_to_give_the_years_total():
    s = _gave(*[_g(f"2026-{m}-05", 100, US) for m in (10, 11, 12)])[US]
    assert dr.expected({}, s, US, 27, T) == 300


def _codes(acct, *gifts, today=T):
    return [(m["code"], m["level"]) for m in dr.moves(acct, _gave(*gifts), today)]


def test_moves():
    assert _codes({}, _g("2026-05-01")) == [("donor_gave", "green")]
    # AF USA's year ends in days: a donor who has not repeated is red, unless the gift was small
    assert _codes({}, _g("2025-12-28", 5000, US)) == [("donor_renew_now", "red")]
    assert _codes({}, _g("2025-12-28", 100, US)) == [("donor_renew_due", "amber")]
    # AF India's ends in March: amber once the anniversary is near, green before
    assert _codes({}, _g("2026-01-10")) == [("donor_renew_due", "amber")]
    assert _codes({}, _g("2026-03-20")) == [("donor_renew_later", "green")]
    assert _codes({}, _g("2025-01-10")) == [("donor_lapsed", "amber")]
    assert _codes({}, _g("2025-01-10", 500)) == [], "too small to chase one by one"
    assert _codes({}, _g("2022-01-10")) == [], "off the page after three years"
    assert _codes({"no_renewal": "1"}, _g("2026-01-10")) == []
    assert _codes({}, *[_g(f"2026-{m}-05", 1000) for m in (10, 11, 12)]) == [("donor_recurring", "green")]


def test_a_donor_to_both_entities_belongs_to_the_one_they_gave_to_last():
    both = _gave(_g("2026-06-10", 200000), _g("2025-12-28", 5000, US))
    assert dr.primary(both) == IN and dr.primary(both, {IN: 26, US: 26}) == US, "as things stood before"
    assert [m["code"] for m in dr.moves({}, both, T)] == ["donor_gave"], "no AF USA renewal to chase"
    assert dr.next_gift({}, both, T)["currency"] == "INR"
    assert dr.primary(_gave(_g("2026-06-10"), _g("2026-06-10", 5, US))) == IN and dr.primary({}) == ""


def test_an_anonymous_pool_is_never_due_to_renew():
    pool, last_year = {"account_id": "ACC-ANON-X", "type": "Individual"}, _gave(_g("2026-03-01"))
    assert dr.stage(pool, last_year, T) == "" and dr.stage(pool, _gave(_g("2026-05-01")), T) == "Committed"
    assert dr.stage({"account_id": "A"}, last_year, T) == "Renewals"
    assert not dr.covers(pool, [], {}, T)


def test_lines_name_dates_and_the_amount_someone_set():
    a = {"renewal_amount": "250000", "renewal_entity": IN, "renewal_year": "27"}
    line = dr.moves(a, _gave(_g("2026-01-10")), T)[0]["line"]
    assert "10 Jan 2026" in line and "₹2.5L" in line and "days" not in line


def test_box_is_for_the_primary_entity_and_absent_when_a_grant_covers_the_renewal():
    a = {"account_id": "A", "type": "Individual"}
    gifts = [_g("2026-02-01"), _g("2025-11-01", 500, US)]
    rows = dr.for_page(a, [], gifts, T)["box"]["rows"]
    assert [(r["entity"], r["state"], r["expected"], r["set"]) for r in rows] == [
        (IN, "Renewals", 50000, False)]
    assert dr.for_page(a, [{"status": "Sent"}], gifts, T)["box"]["rows"] == []
    org = {"account_id": "A", "type": "Foundation"}
    assert dr.for_page(org, [{"status": "Grant Complete / Ended", "end_date": "2026-03-31"}], gifts, T)["box"]["rows"] == []


@pytest.mark.parametrize("kind", ["Foundation", "Corporate", "Other"])
def test_an_organisation_never_has_a_renewal_box(kind):
    # Akshay, 22 Dec 2026: an organisation's renewals are on its grants. Its stage is still worked out.
    out = dr.for_page({"account_id": "A", "type": kind}, [], [_g("2026-02-01")], T)
    assert out["box"]["rows"] == [] and out["stage"] == "Renewals"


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
    webdb.insert("accounts", {"account_id": "A", "account_name": "Asha Example", "type": "Individual"})
    monkeypatch.setattr(server, "_is_editor", lambda u: u == USER)
    return webdb


def test_set_renewal_writes_logs_and_clears(db):
    out = dr.setDonorRenewal(USER, "A", US, "20,000")
    assert out["ok"] and out["renewal_amount"] == "20000" and out["renewal_entity"] == US
    assert db.one("accounts", "account_id", "A")["renewal_amount"] == "20000"
    assert any(r.get("record_id") == "A" or r.get("row_id") == "A" or "renewal_amount" in json.dumps(r, default=str)
               for r in db.rows("changelog"))
    dr.setDonorRenewal(USER, "A", US, "")
    a = db.one("accounts", "account_id", "A")
    assert (a["renewal_amount"], a["renewal_entity"], a["renewal_year"]) == ("", "", "")


@pytest.mark.parametrize("amount", ["-5", "0", "lots", "nan"])
def test_set_renewal_refuses_what_is_not_an_amount(db, amount):
    with pytest.raises(ValueError):
        dr.setDonorRenewal(USER, "A", US, amount)


def test_set_renewal_refuses_the_entity_that_does_not_renew_them(db):
    for i, (ent, date) in enumerate(((US, "2025-12-28"), (IN, "2026-06-10"))):
        db.insert("donations", {"donation_id": f"D-{i}", "account_id": "A", "entity": ent, "date": date,
                                "amount": "5000", "currency": dr.currency(ent)})
    assert dr.setDonorRenewal(USER, "A", IN, "9000")["ok"]
    with pytest.raises(ValueError, match="most recently"):
        dr.setDonorRenewal(USER, "A", US, "9000")


def test_set_renewal_needs_an_editor_and_a_real_entity(db):
    with pytest.raises(PermissionError):
        dr.setDonorRenewal("viewer@example.org", "A", US, "5")
    with pytest.raises(ValueError):
        dr.setDonorRenewal(USER, "A", "Elsewhere", "5")


def _card(rn, edit=True):
    js = ("function esc(s){return String(s==null?'':s);}function money(v,c){return c+' '+v;}"
          f"function _canEdit(){{return {json.dumps(edit)};}}function _yLabel(e,y){{return 'FY'+y;}}"
          + (MODS / "donor_renewal.js").read_text() + f"\nprocess.stdout.write(_donorRenewalCard('A',{json.dumps(rn)}));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return r.stdout


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_the_box_renders():
    row = {"entity": IN, "currency": "INR", "state": "Renewals", "last_date": "2026-02-01", "last_amount": 50000,
           "year": 27, "expected": 50000, "set": False, "around": "2027-02-01", "recurring": False}
    h = _card({"no_renewal": "", "rows": [row]})
    assert "Due to renew" in h and "INR 50000" in h and "same as last gift" in h and "around Feb 2027" in h and "_drNoRenewal('A',true)" in h
    assert "set by hand" in _card({"no_renewal": "", "rows": [dict(row, set=True)]})
    assert "Gives regularly" in _card({"no_renewal": "", "rows": [dict(row, recurring=True)]})
    lapsed = _card({"no_renewal": "", "rows": [dict(row, state="Lapsed", expected=0)]})
    assert "Lapsed" in lapsed and "expected for" not in lapsed and "Not renewing" in lapsed
    no = _card({"no_renewal": "1", "rows": [dict(row, state="Lapsed")]})
    assert "Not renewing" in no and "Undo" in no and "_drEdit(" not in no
    ro = _card({"no_renewal": "", "rows": [row]}, edit=False)
    assert "_drEdit(" not in ro and "_drNoRenewal(" not in ro
    assert _card({"no_renewal": "", "rows": []}) == "" and _card(None) == ""
