"""A new gift brings an archived donor's account back (donor_revive.py), so their giving page
(/donor/<token>) works again and the gift shows in the lists."""
from datetime import datetime, timezone

import pytest

import donor_revive
import giving
import server
import webdb
from test_giving import FakeStripe, _charge, db  # noqa: F401  (db is a fixture)

AID = "ACC-IND-MEERAPATEL"
TOKEN = "tok_" + "x" * 24


def _account(archived_on="2026-08-11 14:21"):
    with webdb._conn() as c:
        c.execute("INSERT INTO accounts (account_id, account_name, type, archived, public_token) "
                  "VALUES (?, 'Meera Patel', 'Individual', '1', ?)", (AID, TOKEN))
        c.execute("INSERT INTO contacts (contact_id, full_name, primary_email, account) "
                  "VALUES ('C-MP', 'Meera Patel', 'meera@example.com', 'Meera Patel')")
    if archived_on:
        with webdb._conn() as c:
            c.execute("INSERT INTO changelog (ts, user, table_name, row_id, action, field, old, new) "
                      "VALUES (?, 'cleanup-aug11-2026', 'accounts', ?, 'archive', 'archived', '', '1')",
                      (archived_on, AID))


def _gift(did, date, **kw):
    with webdb._conn() as c:
        c.execute("INSERT INTO donations (donation_id, account_id, date, amount, currency, source, tag_type) "
                  "VALUES (?,?,?,?,?,?,?)", (did, AID, date, kw.get("amount", 100), "USD",
                                             kw.get("source", "stripe_api"), kw.get("tag_type", "")))


def _archived():
    return webdb.one("accounts", "account_id", AID)["archived"]


def test_a_gift_after_the_archive_brings_the_account_back(db):
    _account()
    assert server._account_by_token(TOKEN) is None             # the giving page refuses it
    _gift("DON-1", "2026-12-08")
    assert donor_revive.revive(["DON-1"]) == {"revived": [AID]}
    assert _archived() == "" and server._account_by_token(TOKEN)["account_id"] == AID
    log = webdb.rows("changelog", f"row_id='{AID}' AND action='unarchive'")
    assert any("DON-1" in (r["new"] or "") for r in log) and all(r["user"] == "system" for r in log)
    assert donor_revive.revive() == {"revived": []}           # nothing left to do


@pytest.mark.parametrize("why,setup", [
    ("gift from before the archive", lambda: _gift("DON-1", "2026-07-01")),
    ("not giving (reimbursement)", lambda: _gift("DON-1", "2026-12-08", tag_type="Reimbursement")),
])
def test_old_or_non_gifts_leave_it_archived(db, why, setup):
    _account()
    setup()
    assert donor_revive.revive() == {"revived": []}, why
    assert _archived() == "1"


def test_no_recorded_archive_date_is_left_alone(db):
    _account(archived_on="")
    _gift("DON-1", "2026-12-08")
    assert donor_revive.revive() == {"revived": []} and _archived() == "1"


def test_a_transfer_still_clearing_counts(db):
    import stripe_api_import
    _account()
    _gift("DON-1", "2026-12-08", source=stripe_api_import.PENDING_SOURCE)
    assert donor_revive.revive(["DON-1"]) == {"revived": [AID]}


def test_only_the_gifts_named(db):
    _account()
    _gift("DON-1", "2026-12-08")
    assert donor_revive.revive(["DON-OTHER"]) == {"revived": []} and _archived() == "1"
    assert donor_revive.revive([]) == {"revived": []}


def test_the_stripe_webhook_revives_before_the_receipt(db, monkeypatch):
    _account()
    sent = []
    import giving_receipts
    monkeypatch.setattr(giving_receipts, "later", lambda ids: sent.append((list(ids), _archived())))
    when = int(datetime(2026, 12, 9, 15, tzinfo=timezone.utc).timestamp())
    ch = dict(_charge(method="card"), created=when)
    monkeypatch.setattr(giving, "_stripe", FakeStripe({("GET", f"/charges/{ch['id']}"): ch}))
    giving.handle_event({"type": "charge.succeeded", "data": {"object": {"id": ch["id"]}}})
    assert webdb.one("donations", "donation_id", "DON-STRIPE-ch_1")["account_id"] == AID
    assert sent == [(["DON-STRIPE-ch_1"], "")]                   # live again when the receipt goes


def test_money_chain_step_is_wired():
    import housekeeping
    assert "revive_donors" in housekeeping.STEPS
    assert "housekeeping step revive_donors" in open("vm/cron/chains/money.sh").read()
