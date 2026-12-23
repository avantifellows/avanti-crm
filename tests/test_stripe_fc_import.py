"""Stripe FC nightly import (Phase 3): the parse/classify/dedup half that needs no
network. The Stripe API calls (subscribe/list) aren't exercised here — import_transactions
takes already-fetched transaction dicts.
"""
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402
import stripe_fc_import as fc  # noqa: E402
import webdb  # noqa: E402


@pytest.fixture
def db(tmp_path, monkeypatch):
    p = str(tmp_path / "crm.sqlite")
    monkeypatch.setattr(webdb, "DB_PATH", p, raising=False)
    monkeypatch.setenv("AVANTI_SQLITE_PATH", p)
    webdb.ensure_schema()
    return p


def _txn(tid, cents, at, desc="REMOTE ONLINE DEPOSIT", status="posted"):
    # 2026-05-01T00:00:00Z ≈ 1777593600
    return {"id": tid, "amount": cents, "transacted_at": at, "status": status,
            "currency": "usd", "description": desc}


AT = 1777593600  # 2026-05-01 UTC


def _fc_rows():
    return webdb.rows("donations", "source=?", (fc.SOURCE,))


def test_classify():
    assert fc._classify("CD MATURITY") == "Reconciliation"
    assert fc._classify("BOOK TRANSFER TO SAVINGS") == "Reconciliation"
    assert fc._classify("SWEEP") == "Reconciliation"
    assert fc._classify("ACH REFUND") == "Reimbursement"
    assert fc._classify("REMOTE ONLINE DEPOSIT") == "Institution"


def test_inserts_posted_credits_and_debits(db):
    """Debits are KEPT (money out is a fact worth recording) but can never read as giving.

    They used to be dropped, which is how the AF USA → AF India transfers went ten months
    unrecorded with nothing reporting the absence."""
    txns = [
        _txn("fctxn_a", 250000, AT),                       # $2500 credit → in
        _txn("fctxn_b", -5000, AT),                        # $50 debit  → in, as Bank-Debit
        _txn("fctxn_c", 100000, AT, status="pending"),     # pending    → out
        _txn("fctxn_d", 0, AT),                            # $0 poke    → out
    ]
    st = fc.import_transactions(txns)
    assert st["inserted"] == 2 and st["debits"] == 1
    rows = {r["donation_id"]: r for r in _fc_rows()}
    assert set(rows) == {"DON-STRIPEFC-fctxn_a", "DON-STRIPEFC-fctxn_b"}

    credit = rows["DON-STRIPEFC-fctxn_a"]
    assert credit["amount"] == 2500.0
    assert credit["platform"] == "Chase" and credit["entity"] == "AF USA"

    debit = rows["DON-STRIPEFC-fctxn_b"]
    assert debit["amount"] == -50.0                        # negative: money left the bank
    assert debit["tag_type"] == "Bank-Debit"
    # The giving filter is a DENY-list, so a tag missing from it counts as a donation — and a
    # negative one would subtract from every total. This is the assertion that matters.
    from constants import NON_DONATION_TAGS
    assert "Bank-Debit" in NON_DONATION_TAGS


def test_idempotent_reimport(db):
    txns = [_txn("fctxn_a", 250000, AT)]
    fc.import_transactions(txns)
    st = fc.import_transactions(txns)  # same txn again
    assert st["inserted"] == 0 and st["skipped_existing"] == 1
    assert len(_fc_rows()) == 1


def test_reimport_preserves_manual_donor_mapping(db):
    """The nightly re-pull must NEVER clobber a mapping a human set — insert-only-new
    leaves the existing row (donor/tag/deposit) exactly as tagged."""
    fc.import_transactions([_txn("fctxn_a", 250000, AT)])
    did = "DON-STRIPEFC-fctxn_a"
    webdb.update_fields("donations", "donation_id", did,
                        {"account_id": "ACC-DONOR", "tag_type": "Institution",
                         "bank_deposit_id": "DON-CHASE-dep", "tag_source": "manual_ui"})
    st = fc.import_transactions([_txn("fctxn_a", 250000, AT)])   # same txn, re-pulled
    assert st["inserted"] == 0 and st["skipped_existing"] == 1
    row = webdb.one("donations", "donation_id", did)
    assert row["account_id"] == "ACC-DONOR"
    assert row["tag_type"] == "Institution"
    assert row["bank_deposit_id"] == "DON-CHASE-dep"
    assert len(_fc_rows()) == 1


def test_cd_transfer_tagged_reconciliation(db):
    fc.import_transactions([_txn("fctxn_cd", 1520000_0, AT, desc="CD MATURITY REDEMPTION")])
    row = _fc_rows()[0]
    assert row["tag_type"] == "Reconciliation"   # the $1.52M-trap guard


def test_cross_source_dedup_vs_chase_csv(db):
    # An existing Chase CSV row for the same date+amount must suppress the FC insert.
    webdb.insert("donations", {
        "donation_id": "DON-CHASE-x", "source": "chase_csv:act.csv",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-01",
        "amount": 2500.0, "tag_type": "Institution"})
    st = fc.import_transactions([_txn("fctxn_a", 250000, AT)])
    assert st["inserted"] == 0 and st["skipped_cross_source"] == 1
    assert _fc_rows() == []


def test_cross_source_dedup_tolerates_date_drift(db):
    # Chase CSV posts the deposit 2 days after the FC transacted_at → still the same
    # deposit; the windowed dedup must skip it (the $2839.49 04-25/04-27 bug).
    webdb.insert("donations", {
        "donation_id": "DON-CHASE-y", "source": "chase_csv:act.csv",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-03",
        "amount": 2500.0, "tag_type": "Bank-Deposit"})
    st = fc.import_transactions([_txn("fctxn_a", 250000, AT)])  # AT = 2026-05-01
    assert st["inserted"] == 0 and st["skipped_cross_source"] == 1


def test_cross_source_dedup_keeps_out_of_window(db):
    # Same amount but 10 days apart → a genuinely different deposit; must NOT dedup.
    webdb.insert("donations", {
        "donation_id": "DON-CHASE-z", "source": "chase_csv:act.csv",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-20",
        "amount": 2500.0, "tag_type": "Bank-Deposit"})
    st = fc.import_transactions([_txn("fctxn_a", 250000, AT)])
    assert st["inserted"] == 1


def test_purge_removes_near_dup_keeps_unique_and_tagged(db):
    webdb.insert("donations", {
        "donation_id": "DON-CHASE-p", "source": "chase_csv:act.csv",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-03",
        "amount": 2839.49, "tag_type": "Bank-Deposit"})
    # a near-dup untagged FC row (should purge), a unique FC row (keep), a tagged FC
    # dup (keep — never delete a manually-attributed gift)
    webdb.insert("donations", {"donation_id": "DON-STRIPEFC-dup", "source": "stripe_fc",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-01", "amount": 2839.49,
        "tag_type": "Bank-Deposit", "account_id": ""})
    webdb.insert("donations", {"donation_id": "DON-STRIPEFC-uniq", "source": "stripe_fc",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-01", "amount": 9999.0,
        "tag_type": "Institution", "account_id": ""})
    webdb.insert("donations", {"donation_id": "DON-STRIPEFC-tagged", "source": "stripe_fc",
        "platform": "Chase", "entity": "AF USA", "date": "2026-05-02", "amount": 2839.49,
        "tag_type": "Institution", "account_id": "ACC-X"})
    removed = fc.purge_chase_duplicates()
    assert removed == 1
    ids = {r["donation_id"] for r in webdb.rows("donations", "source=?", ("stripe_fc",))}
    assert ids == {"DON-STRIPEFC-uniq", "DON-STRIPEFC-tagged"}


def test_reconcile_reapplies_stripe_ledger_links(db):
    # reconcile_bank_deposits clobbers Stripe's ledger links; _reconcile must re-run
    # link_payouts afterwards. (Guarded in tests → returns the skip marker, proving
    # the call is wired without hitting the Stripe API.)
    fc.import_transactions([_txn("fctxn_a", 250000, AT)])
    out = fc._reconcile({"inserted": 1})
    assert out["stripe_relink"] == {"skipped": "test env"}


def test_relink_helper_guarded_in_tests():
    import stripe_api_import
    assert stripe_api_import.relink_stripe_payouts() == {"skipped": "test env"}


def test_run_no_linked_accounts(db, monkeypatch):
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "linked_accounts", lambda: [])
    out = fc.run()
    assert out["inserted"] == 0 and "error" in out


def test_rpc_admin_gated_and_registered(db, monkeypatch):
    import server
    assert "importStripeFC" in server.RPC
    assert "importStripeFC" not in server._READ_OK
    monkeypatch.setattr(server, "_is_admin", lambda u: False)
    with pytest.raises(PermissionError):
        server.importStripeFC("viewer@x")


# Wire memos in the bank's real shape, with FAKE account numbers and a fake bank. The test is
# the matching rule (beneficiary account, never the name), not any real account.
FAKE_BEN = "12345678901"
AF_INDIA_MEMO = ("ONLINE INTERNATIONAL WIRE TRANSFER A/C: EXAMPLE BANK MUMBAI INDIA "
                 f"00000-0 IN BEN:/{FAKE_BEN} AVANTI FELLOWS REF: GRANT REQUEST FROM AVANTI FELLOWS")
# AF USA is the ORIGINATOR here — the name matches, the beneficiary account does not.
BREAKTHROUGH_MEMO = ("ONLINE INTERNATIONAL WIRE TRANSFER A/C: FOREIGN CUR BUS ACCT BK 1 US "
                     "ORG: 00000000000000001 AVANTI FELLOWS USA BEN:/98765432109 BREAKTHROUGH "
                     "TRUST REF: GRANT TO BREAKTHROUGH TRUST")


@pytest.fixture
def fake_ben():
    """Point the matcher at the fake beneficiary account above."""
    import org_config
    with org_config.override(afusa_india_beneficiary_account=FAKE_BEN):
        yield


@pytest.mark.parametrize("bad", [None, "", "   ", "7", "not-a-number"])
def test_an_unset_account_books_nothing_and_says_so(db, bad):
    import org_config
    fc.import_transactions([_txn("fc_india", -20000000, AT, desc=AF_INDIA_MEMO),
                            _txn("fc_pay", -90000, AT, desc="GUSTO PAYROLL")])
    with org_config.override(afusa_india_beneficiary_account=bad):
        with pytest.raises(fc.MissingOrgConfig, match="afusa_india_beneficiary_account"):
            fc.mirror_india_transfers()
    assert webdb.rows("donations", "source=?", ("afusa_india_transfer",)) == []


def test_run_finishes_the_pull_then_fails_when_the_account_is_unset(db, monkeypatch):
    monkeypatch.setattr(fc.stripe_fc, "linked_accounts", lambda: [{"id": "fca_1", "last4": "0000"}])
    monkeypatch.setattr(fc.stripe_fc, "account_status", lambda: {})
    monkeypatch.setattr(fc.stripe_fc, "record_refresh_ok", lambda a: None)
    monkeypatch.setattr(fc, "_subscribe", lambda a: None)
    monkeypatch.setattr(fc, "_refresh", lambda a: "succeeded")
    monkeypatch.setattr(fc, "_list_transactions", lambda a, s: [_txn("fc_x", -20000000, AT, desc=AF_INDIA_MEMO)])
    done = []
    monkeypatch.setattr(fc, "_reconcile", lambda t: done.append(1) or t)
    with pytest.raises(fc.MissingOrgConfig):
        fc.run()
    assert len(_fc_rows()) == 1 and done == [1]
    # the setting comes back: the transfer that was missed is booked, once
    import org_config
    with org_config.override(afusa_india_beneficiary_account=FAKE_BEN):
        assert fc.mirror_india_transfers() == 1 and fc.mirror_india_transfers() == 0


def test_only_af_india_wires_are_mirrored(db, fake_ben):
    """All debits are stored; only the affiliate ones become AF India income.

    The name is not the test — AF USA is the originator on every outbound wire, so the
    Breakthrough Trust memo also says "AVANTI FELLOWS USA". Matching on it would book a
    third-party regrant as affiliate income.
    """
    fc.import_transactions([
        _txn("fc_india", -20000000, AT, desc=AF_INDIA_MEMO),      # $200k → AF India
        _txn("fc_break", -5839000, AT, desc=BREAKTHROUGH_MEMO),   # $58,390 → NOT
    ])
    assert len(_fc_rows()) == 2                       # both debits stored

    made = fc.mirror_india_transfers()
    assert made == 1
    rows = webdb.rows("donations", "source=?", ("afusa_india_transfer",))
    assert len(rows) == 1
    r = rows[0]
    assert r["amount_usd"] == 200000.0                # positive: AF India INBOUND
    assert r["entity"] == "AF India" and r["account_id"] == "ACC-AFUSA"
    assert r["grant_id"] == ""                        # no AFU-ORG grant here: left unlinked, never guessed

    assert fc.mirror_india_transfers() == 0           # idempotent


def test_a_new_transfer_is_tagged_to_the_flexible_afusa_grant(db, fake_ben):
    """Each transfer pays an AFU-* grant (donation_grants): the nightly tags new ones to AFU-ORG."""
    webdb.insert("grants", {"grant_id": "GR-AFUORG", "grant_code": "AFU-ORG", "account": "AF USA",
                            "grant_name": "AFU Flexible", "status": "Approved", "entity": "AF India",
                            "created_by": "t", "created_at": webdb.now_iso()})
    fc.import_transactions([_txn("fc_india", -20000000, AT, desc=AF_INDIA_MEMO)])
    assert fc.mirror_india_transfers() == 1
    r = webdb.rows("donations", "source=?", ("afusa_india_transfer",))[0]
    assert r["grant_id"] == "GR-AFUORG"


class _Resp:
    def __init__(self, ok=True, body=None, status=200):
        self.ok, self._body, self.status_code, self.text = ok, body or {}, status, ""

    def json(self):
        return self._body


def _acct(status):
    return {"transaction_refresh": {"status": status}}


def test_refresh_waits_until_stripe_finishes(monkeypatch):
    """A run asks Stripe for a fresh bank fetch and waits for it, so it lists today's
    lines rather than whatever Stripe last fetched on its own (~daily) schedule."""
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "_auth", lambda: ("sk_test", ""))
    posted = []
    monkeypatch.setattr(fc.requests, "post",
                        lambda url, **kw: posted.append(url) or _Resp(body=_acct("pending")))
    polls = iter([_acct("pending"), _acct("succeeded")])
    monkeypatch.setattr(stripe_fc, "_get", lambda path: next(polls))
    slept = []
    assert fc._refresh("fca_1", sleep=slept.append) == "succeeded"
    assert posted and posted[0].endswith("/financial_connections/accounts/fca_1/refresh")
    assert len(slept) == 2


def test_refresh_gives_up_after_max_polls(monkeypatch):
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "_auth", lambda: ("sk_test", ""))
    monkeypatch.setattr(fc.requests, "post", lambda url, **kw: _Resp(body=_acct("pending")))
    monkeypatch.setattr(stripe_fc, "_get", lambda path: _acct("pending"))
    slept = []
    assert fc._refresh("fca_1", sleep=slept.append) == "pending"
    assert len(slept) == fc.REFRESH_MAX_POLLS


def test_refresh_refused_or_broken_is_not_fatal(monkeypatch):
    """Stripe rate-limits refreshes; a refused or broken one must still let the listing run."""
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "_auth", lambda: ("sk_test", ""))
    monkeypatch.setattr(fc.requests, "post",
                        lambda url, **kw: _Resp(ok=False, status=400))
    assert fc._refresh("fca_1", sleep=lambda s: None) == "skipped"

    def boom(url, **kw):
        raise ConnectionError("network down")
    monkeypatch.setattr(fc.requests, "post", boom)
    assert fc._refresh("fca_1", sleep=lambda s: None) == "error"


def test_run_refreshes_before_listing(db, monkeypatch, fake_ben):
    import stripe_fc
    calls = []
    monkeypatch.setattr(stripe_fc, "linked_accounts", lambda: [{"id": "fca_1", "last4": "2194"}])
    monkeypatch.setattr(stripe_fc, "account_status", lambda: {"needs_reconsent": False})
    monkeypatch.setattr(fc, "_subscribe", lambda a: calls.append("subscribe"))
    monkeypatch.setattr(fc, "_refresh", lambda a: calls.append("refresh") or "succeeded")
    monkeypatch.setattr(fc, "_list_transactions",
                        lambda a, since: calls.append("list") or [_txn("fctxn_r", 1000, AT)])
    monkeypatch.setattr(fc, "_reconcile", lambda t: t)
    out = fc.run()
    assert calls == ["subscribe", "refresh", "list"]
    assert out["refresh"] == {"2194": "succeeded"} and out["inserted"] == 1
    import stripe_fc
    assert "fca_1" in stripe_fc.last_refresh_ok()


def test_run_failed_refresh_keeps_last_success(db, monkeypatch, fake_ben):
    """A failed refresh must not overwrite the last good one — the health probe reads it."""
    import stripe_fc
    monkeypatch.setattr(stripe_fc, "linked_accounts", lambda: [{"id": "fca_1", "last4": "2194"}])
    monkeypatch.setattr(stripe_fc, "account_status", lambda: {"needs_reconsent": False})
    monkeypatch.setattr(fc, "_subscribe", lambda a: None)
    monkeypatch.setattr(fc, "_list_transactions", lambda a, since: [])
    monkeypatch.setattr(fc, "_reconcile", lambda t: t)
    webdb.config_set(stripe_fc.REFRESH_OK_KEY, '{"fca_1": "2026-11-05 01:00"}', "system")
    monkeypatch.setattr(fc, "_refresh", lambda a: "failed")
    fc.run()
    assert stripe_fc.last_refresh_ok() == {"fca_1": "2026-11-05 01:00"}


# ── credits Chase still shows as pending: not imported, but no longer invisible ────────────
def test_pending_credits_are_reported_not_imported(db):
    st = fc.import_transactions([_txn("fctxn_p", 75000, AT, desc="REMOTE ONLINE DEPOSIT", status="pending"),
                                 _txn("fctxn_pd", -2000, AT, status="pending")])   # pending debit: ignored
    assert st["inserted"] == 0
    assert [(p["id"], p["amount"], p["date"]) for p in st["pending"]] == [("fctxn_p", 750.0, "2026-05-01")]


def test_bank_recon_lists_pending_credits_until_they_post(db):
    import json
    import recon_pending
    webdb.config_set(fc.BANK_PENDING_KEY, json.dumps({"at": webdb.now_iso(), "rows": [
        {"id": "fctxn_p", "date": "2026-11-06", "amount": 750.0, "description": "REMOTE ONLINE DEPOSIT"}]}))
    rows = recon_pending.bank_rows(webdb.rows("donations"))
    assert [(r["status"], r["deposit"]["amount"], r["deposit"]["bank_pending"]) for r in rows] == [("pending", 750.0, True)]
    fc.import_transactions([_txn("fctxn_p", 75000, AT)])                 # now posted and imported
    assert recon_pending.bank_rows(webdb.rows("donations")) == []


def test_a_stale_pending_list_is_ignored(db):
    import json
    import recon_pending
    webdb.config_set(fc.BANK_PENDING_KEY, json.dumps({"at": "2026-01-01T00:00:00", "rows": [
        {"id": "fctxn_old", "date": "2026-01-01", "amount": 10.0, "description": "X"}]}))
    assert recon_pending.bank_rows(webdb.rows("donations")) == []


PAYOUT = "ORIG CO NAME:OURCHANGEFOUNDAT ORIG ID:0000000000"


def test_givefreely_payout_is_credited_to_the_configured_account(db):
    import org_config
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Sample Corp"})
    with org_config.override(givefreely_account_id="ACC-EXAMPLE"):
        st = fc.import_transactions([_txn("fctxn_gf", 5759, AT, desc=PAYOUT),
                                     _txn("fctxn_other", 250000, AT)])
        fc._reconcile(st)
    rows = {r["donation_id"]: r for r in _fc_rows()}
    gf = rows["DON-STRIPEFC-fctxn_gf"]
    assert (gf["account_id"], gf["account_name"], gf["tag_type"]) == \
        ("ACC-EXAMPLE", "Sample Corp", "Individual")
    assert not rows["DON-STRIPEFC-fctxn_other"]["account_id"]     # everything else stays manual


def test_givefreely_payout_with_a_bad_config_lands_untagged(db, capsys):
    import org_config
    with org_config.override(givefreely_account_id="ACC-MISSING"):
        st = fc.import_transactions([_txn("fctxn_gf", 5759, AT, desc=PAYOUT)])
    assert st["inserted"] == 1 and not _fc_rows()[0]["account_id"]
    assert "ACC-MISSING" in capsys.readouterr().err


def test_reconcile_keeps_the_donor_after_an_account_rename(db):
    webdb.insert("accounts", {"account_id": "ACC-EXAMPLE", "account_name": "Acme Trust"})
    fc.import_transactions([_txn("fctxn_a", 250000, AT)])
    webdb.update_fields("donations", "donation_id", "DON-STRIPEFC-fctxn_a",
                        {"account_id": "ACC-EXAMPLE", "account_name": "Acme Trust",
                         "donor_name": "Acme Trust", "tag_source": "manual_ui"})
    webdb.update_fields("accounts", "account_id", "ACC-EXAMPLE", {"account_name": "Acme Foundation"})
    fc._reconcile({"inserted": 1})
    assert _fc_rows()[0]["account_id"] == "ACC-EXAMPLE"
