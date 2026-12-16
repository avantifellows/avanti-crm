"""A refunded (or re-tagged) gift's receipt is voided: stamped on the row, its PDF renamed VOID,
noted on the account, listed under Void in the Receipts queue (receipt_void.py)."""
import pathlib

import pytest

import housekeeping
import receipt_queue
import receipt_void
import server
import webdb
from test_giving import db  # noqa: F401  (db is a fixture)

AID = "ACC-IND-MEERAPATEL"
LINK = "https://drive.google.com/file/d/1cL-Q-kTIlDomfli6M1pjLsGZ8KI-P4SX/view?usp=drivesdk"


def _row(did="DON-STRIPE-ch_test1", tag="Reimbursement", receipt_no="AFU-2026-0042", sent="2026-12-08 05:24",
         link=LINK, amount=5.0):
    with webdb._conn() as c:
        c.execute("INSERT OR IGNORE INTO accounts (account_id, account_name, type, archived) "
                  "VALUES (?, 'Meera Patel', 'Individual', '')", (AID,))
        c.execute("INSERT INTO donations (donation_id, account_id, account_name, date, amount, currency, entity, "
                  "platform, source, tag_type, receipt_no, receipt_link, receipt_sent_at) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (did, AID, "Meera Patel", "2026-12-08", amount, "USD", "AF USA", "Stripe", "stripe_api", tag,
                   receipt_no, link, sent))
    return did


def _void(did):
    return webdb.one("donations", "donation_id", did).get("receipt_void") or ""


def _account_log():
    with webdb._conn() as c:
        return [r[0] for r in c.execute("SELECT new FROM changelog WHERE table_name='accounts' AND row_id=? "
                                        "AND action='receipt void'", (AID,))]


class FakeDrive:
    """files().get / files().update, recording renames."""
    def __init__(self, ours=True, fail=False, name="2026-12-08_meera-patel_$5.pdf"):
        self.ours, self.fail, self.name, self.renamed = ours, fail, name, []

    def files(self):
        return self

    def get(self, fileId, **kw):
        if self.fail:
            raise RuntimeError("Drive 503")
        props = {"af_receipt": "1"} if self.ours else {}
        return _Exec({"name": self.name, "appProperties": props})

    def update(self, fileId, body, **kw):
        self.renamed.append(body["name"])
        return _Exec({"id": fileId})


class _Exec:
    def __init__(self, v):
        self.v = v

    def execute(self):
        return self.v


@pytest.fixture
def prod_drive(monkeypatch):
    def make(**kw):
        drive = FakeDrive(**kw)
        monkeypatch.setattr(server, "_is_prod", lambda: True)
        monkeypatch.setattr(server, "_drive_rw_svc", lambda: drive)
        return drive
    return make


def test_a_refunded_receipt_is_voided_and_noted(db):
    did = _row()
    out = receipt_void.run()
    assert [v["donation_id"] for v in out["voided"]] == [did] and out["failed"] == []
    assert _void(did).endswith("— gift refunded")
    assert webdb.one("donations", "donation_id", did)["receipt_no"] == "AFU-2026-0042"   # the number stays
    (note,) = _account_log()
    assert "AFU-2026-0042 void" in note and "emailed 2026-12-08" in note and "not been told" in note
    assert receipt_void.run() == {"voided": [], "reinstated": [], "failed": []}   # once only


def test_off_prod_the_pdf_is_left_alone(db, monkeypatch):
    monkeypatch.setattr(server, "_drive_rw_svc", lambda: pytest.fail("Drive touched off prod"))
    did = _row()
    assert receipt_void.run()["voided"][0]["receipts"] == {"AFU-2026-0042": "off"}
    assert _void(did)


def test_on_prod_our_pdf_is_renamed_void(db, prod_drive):
    drive = prod_drive()
    _row()
    receipt_void.run()
    assert drive.renamed == ["VOID 2026-12-08_meera-patel_$5.pdf"]


def test_a_hand_filed_receipt_is_not_renamed_but_flagged(db, prod_drive):
    drive = prod_drive(ours=False)
    _row(sent="")
    receipt_void.run()
    assert drive.renamed == []
    (note,) = _account_log()
    assert "never emailed" in note and "filed by hand" in note


def test_a_drive_failure_leaves_it_due_for_the_next_run(db, prod_drive):
    prod_drive(fail=True)
    did = _row()
    assert receipt_void.run() == {"voided": [], "reinstated": [], "failed": [did]}
    assert _void(did) == "" and _account_log() == []
    prod_drive()
    assert receipt_void.run()["voided"][0]["donation_id"] == did


@pytest.mark.parametrize("kw", [
    {"tag": "Individual"},                 # still a gift (a partial refund stays one)
    {"receipt_no": ""},                    # a refund that never had a receipt
])
def test_rows_that_need_nothing_are_left_alone(db, kw):
    did = _row(**kw)
    assert receipt_void.run()["voided"] == [] and _void(did) == ""


def test_a_retag_says_so_rather_than_refund(db):
    did = _row(did="DON-CHASECSV-20250310-0000014649", sent="")
    receipt_void.run()
    assert _void(did).endswith("re-tagged Reimbursement: not a gift")


def _retag(did, tag):
    with webdb._conn() as c:
        c.execute("UPDATE donations SET tag_type = ? WHERE donation_id = ?", (tag, did))


def test_a_gift_again_gets_its_receipt_back(db, prod_drive):
    prod_drive()
    did = _row()
    receipt_void.run()
    _retag(did, "Individual")                        # the refund failed (stripe_api_import.upsert)
    drive = prod_drive(name="VOID 2026-12-08_meera-patel_$5.pdf")
    out = receipt_void.run()
    assert [v["donation_id"] for v in out["reinstated"]] == [did] and out["voided"] == []
    assert _void(did) == "" and drive.renamed == ["2026-12-08_meera-patel_$5.pdf"]
    with webdb._conn() as c:
        (note,) = [r[0] for r in c.execute("SELECT new FROM changelog WHERE table_name='accounts' AND row_id=? "
                                           "AND action='receipt reinstated'", (AID,))]
    assert "AFU-2026-0042 stands again" in note
    assert receipt_void.run() == {"voided": [], "reinstated": [], "failed": []}   # once only
    q = receipt_queue._queue("2026-01-01")["items"]
    assert [it["donation_id"] for it in q["sent"]] == [did] and q["void"] == []


def test_another_not_a_gift_tag_keeps_it_void(db):
    did = _row()
    receipt_void.run()
    for tag in ("Not a donation", ""):
        _retag(did, tag)
        assert receipt_void.run()["reinstated"] == [] and _void(did)


def test_a_drive_failure_leaves_it_void_for_the_next_run(db, prod_drive):
    prod_drive()
    did = _row()
    receipt_void.run()
    _retag(did, "Individual")
    prod_drive(fail=True)
    assert receipt_void.run()["failed"] == [did] and _void(did)
    prod_drive(name="VOID x.pdf")
    assert receipt_void.run()["reinstated"][0]["donation_id"] == did


def test_the_receipts_queue_lists_it_under_void(db):
    did = _row()
    receipt_void.run()
    q = receipt_queue._queue("2026-01-01")
    assert [it["donation_id"] for it in q["items"]["void"]] == [did]
    assert q["items"]["void"][0]["receipt_no"] == "AFU-2026-0042"
    assert not any(it["donation_id"] == did for s in ("ready", "sent", "skipped") for it in q["items"][s])


def test_wired_into_the_money_chain_as_production():
    assert "void_receipts" in housekeeping.STEPS
    sh = (pathlib.Path(__file__).parent.parent / "vm/cron/chains/money.sh").read_text()
    assert "fenced void_receipts env AVANTI_ENV=production ./venv/bin/python -m housekeeping step void_receipts" in sh
    assert "fenced us_giving_receipts env AVANTI_ENV=production" in sh
