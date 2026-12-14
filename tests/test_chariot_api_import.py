"""Chariot holds AF USA's DAF and workplace gifts in its own bank account and pays them on to Chase in
one transfer that names no donor. chariot_api_import pulls the gifts (donor, DAF sponsor, fund) from
Chariot's API, insert-only, and the reconcile hangs them under the Chase credit of the transfer,
whole deposits matched to the cent."""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import chariot_api_import as CH  # noqa: E402
import receipts  # noqa: E402
import reconcile_only  # noqa: E402
import webdb  # noqa: E402


def _don(did, cents, deposit="deposit_A", received="2026-12-11T15:00:00Z",
         status="RECEIVED_IN_CHARIOT", fee=0, sponsor="Daffy", name="Pat Example", **kw):
    d = {"id": did, "amount_gross": cents, "amount_net": cents - fee, "amount_fee": fee,
         "currency": "USD", "purpose": "For where needed most", "payment_status": status,
         "created_at": "2026-12-10T17:48:09Z", "effective_date": "2026-12-10T00:00:00Z",
         "attribution": {"primary_donor": {"full_name": name, "email": "pat@example.org"}},
         "settlement": {"deposit_id": deposit, "received_at": received}}
    if sponsor:
        d["donor_advised_fund_grant"] = {"organization_name": sponsor, "donor_fund_name": "Example Family Fund"}
    d.update(kw)
    return d


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()


def _credit(did, date, amount, ref="ORIG CO NAME:CHARIOT ORIG ID:1"):
    webdb.insert("donations", {"donation_id": did, "platform": "Chase", "entity": "AF USA",
                               "date": date, "amount": amount, "tag_type": "",
                               "bank_ref": ref, "source": "stripe_fc"})


def _set(did, **vals):
    with webdb._conn() as c:
        for k, v in vals.items():
            c.execute(f"UPDATE donations SET {k} = ? WHERE donation_id = ?", (v, did))


def _row(did):
    return (webdb.rows("donations", "donation_id = ?", (did,)) or [None])[0]


def test_a_received_daf_grant_becomes_a_gift_with_its_donor_and_sponsor():
    row = CH.to_row(_don("donation_1", 400000), "now")
    assert row["donation_id"] == "DON-CHARIOT-donation_1"
    assert (row["platform"], row["entity"], row["amount"], row["date"]) == ("Chariot", "AF USA",
                                                                           4000.0, "2026-12-10")
    assert (row["donor_name"], row["legal_entity"]) == ("Pat Example", "Example Family Fund")
    assert (row["bank_ref"], row["period_end"]) == ("deposit_A", "2026-12-11")
    # a DAF acknowledgement naming the sponsor, never a tax receipt
    assert receipts.variant_for(row) == "daf"
    assert receipts._method_label(row, "daf") == "Daffy grant"


def test_money_not_yet_in_chariot_is_not_a_gift_yet():
    assert CH.to_row(_don("d", 100, status="INCOMING_TO_CHARIOT"), "now") is None


def test_a_nameless_grant_goes_to_anonymous_and_workplace_giving_is_an_acknowledgement():
    row = CH.to_row(_don("d", 5000, name="", sponsor="", attribution={},
                         corporate_match={"company_name": "Acme Corp", "match_amount": 2500}), "now")
    assert row["account_name"] == "Anonymous (AF USA)" and row["match_amount"] == 25.0
    assert receipts.variant_for(row) == "ack"


def test_import_is_insert_only_and_skips_money_paid_outside_chariot(db):
    batch = [_don("d1", 10000), _don("d2", 2000, status="INCOMING_TO_CHARIOT"),
             _don("d3", 3000, status="RECEIVED_OUTSIDE_CHARIOT"), _don("d4", 1000, status="CANCELED")]
    res = CH.import_donations(batch)
    assert res["inserted"] == ["DON-CHARIOT-d1"]
    assert (res["waiting"], res["paid_outside_chariot"], res["canceled_after_import"]) == (1, 1, [])
    _set("DON-CHARIOT-d1", notes="tagged by the team")
    again = CH.import_donations(batch)
    assert again["inserted"] == []
    assert _row("DON-CHARIOT-d1")["notes"] == "tagged by the team"      # never rewritten


def test_a_gift_canceled_after_import_is_reported_until_tagged_reimbursement(db, monkeypatch):
    CH.import_donations([_don("d1", 10000)])
    monkeypatch.setattr(CH, "_load_key", lambda: "k")
    monkeypatch.setattr(CH, "fetch_donations", lambda k: [_don("d1", 10000, status="CANCELED")])
    res = CH.run()
    assert res["canceled_after_import"] == ["DON-CHARIOT-d1"] and "d1" in res["error"]
    _set("DON-CHARIOT-d1", tag_type="Reimbursement")
    assert "error" not in CH.run()


def test_without_a_key_the_pull_says_so_and_does_nothing(db, monkeypatch):
    monkeypatch.setattr(CH, "_load_key", lambda: "")
    assert "not configured" in CH.run()["skipped"]


def test_one_transfer_carrying_two_deposits_links_both_under_its_credit(db):
    # Deposits of 11 and 12 Dec, moved out together on 15 Dec: one Chase credit for both, net of fees.
    CH.import_donations([_don("d1", 400000, deposit="dep_1", received="2026-12-11T10:00:00Z"),
                         _don("d2", 10000, deposit="dep_2", received="2026-12-12T10:00:00Z", fee=300),
                         _don("d3", 5000, deposit="dep_3", received="2026-12-20T10:00:00Z")])
    _credit("DEP-1215", "2026-12-15", 4097.0)
    reconcile_only.run()
    assert _row("DON-CHARIOT-d1")["bank_deposit_id"] == "DEP-1215"
    assert _row("DON-CHARIOT-d2")["bank_deposit_id"] == "DEP-1215"
    assert _row("DON-CHARIOT-d3")["bank_deposit_id"] == ""            # arrived after the transfer
    credit = _row("DEP-1215")
    assert (credit["tag_type"], credit["account_id"]) == ("Bank-Deposit", "")
    assert _row("DON-CHARIOT-d1")["account_id"]                         # its own donor account


def test_a_credit_no_run_of_deposits_adds_up_to_is_left_alone(db):
    CH.import_donations([_don("d1", 400000, deposit="dep_1"), _don("d2", 10000, deposit="dep_2")])
    _credit("DEP-1215", "2026-12-15", 250.0)          # neither deposit, nor both
    reconcile_only.run()
    assert _row("DON-CHARIOT-d1")["bank_deposit_id"] == ""
    assert _row("DON-CHARIOT-d2")["bank_deposit_id"] == ""
    assert _row("DEP-1215")["tag_type"] == "Bank-Deposit"               # shown as missing its gifts


def test_fetch_walks_every_page(monkeypatch):
    pages = {None: {"results": [{"id": "a"}], "next_page_token": "p2"},
             "p2": {"results": [{"id": "b"}]}}
    seen = []

    class R:
        ok = True
        headers = {}

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    def get(url, params, timeout, headers):
        assert url.endswith("/v1/donations") and headers["Authorization"] == "Bearer k"
        seen.append(params.get("page_token"))
        return R(pages[params.get("page_token")])
    monkeypatch.setattr(CH.requests, "get", get)
    assert [d["id"] for d in CH.fetch_donations("k")] == ["a", "b"]
    assert seen == [None, "p2"]


def test_an_api_error_is_loud(monkeypatch):
    class R:
        ok, status_code, text, headers = False, 401, '{"title":"Unauthorized"}', {"X-Request-Id": "r1"}
    monkeypatch.setattr(CH.requests, "get", lambda *a, **k: R())
    with pytest.raises(RuntimeError, match="401.*r1"):
        CH.fetch_donations("bad")
