"""Nightly pull of AF USA bank transactions via Stripe Financial Connections →
donations rows (the Bank Recon "bank deposit" side), replacing the manual Chase CSV
upload.

Reads the accounts linked at /admin/stripe-fc (stripe_fc.linked_accounts()). For each,
it subscribes to transactions (keeps Stripe refreshing them), asks Stripe for a fresh
fetch from the bank and waits for it (`_refresh` — the subscription alone refreshes about
once a day, which was a day of the feed's lag), then lists posted transactions since a
watermark — credits AND debits.

Debits (money out: outbound wires, payroll, vendor payments) are stored with a NEGATIVE
`amount` and tag_type='Bank-Debit', which sits in constants.NOISE_TAG_SET so every giving
path already excludes them. They used to be dropped on the floor (`if amt_cents <= 0:
continue`), which is why the AF USA → AF India affiliate transfers went ten months
unrecorded and nothing anywhere reported their absence: the money left the bank and the
CRM had no idea. Keeping them makes an outbound grant visible the day it clears.

Idempotency: donation_id = DON-STRIPEFC-<fctxn id> (Stripe's own stable txn id),
insert-only-new — a re-run never duplicates and never touches an existing row's donor
tag. Cross-source guard: a credit already recorded as a chase_csv / chase_pdf row for
the same date+amount is skipped, so a period also covered by a manual CSV isn't
double-counted.

Transfer/CD guard: internal CD/sweep/book-transfer/maturity credits are tagged
Reconciliation (never a gift — the $1.52M Q2-2026 trap, see the internal QBO-LIVE-FORWARD-FLOW doc, not in this repo).

Donor tagging stays the one manual step: genuine gift credits land untagged
(account_id blank, tag_type Institution) in Bank Recon for the FR team to tag. The one
exception is a Give Freely payout, which always has the same donor (`_givefreely_account`).

These rows are platform='Chase', entity='AF USA' (they ARE the Chase account, just
pulled via Stripe instead of a CSV), source='stripe_fc', so they reconcile exactly
like the chase_csv rows do.
"""
from __future__ import annotations

import collections
import json
import re
import sys
import time
import traceback
from datetime import datetime, timezone

import requests

import org_config
import stripe_fc
import webdb

# Org config key for AF India's bank account, a JSON string of digits (see mirror_india_transfers).
INDIA_BEN_KEY = "afusa_india_beneficiary_account"


class MissingOrgConfig(RuntimeError):
    """A setting this job cannot safely run without is blank or malformed."""


def india_beneficiary_account() -> str:
    """AF India's account as a wire memo shows it. Raises unless it is 9-18 digits: a blank
    value is a substring of every memo and would book every debit as AF India income."""
    acct = str(org_config.get(INDIA_BEN_KEY, "") or "").replace(" ", "")
    if not re.fullmatch(r"\d{9,18}", acct):
        raise MissingOrgConfig(f"org config '{INDIA_BEN_KEY}' is not set to a 9-18 digit account; "
                               "no AF USA to AF India transfer was booked")
    return acct


SOURCE = "stripe_fc"
OVERLAP_DAYS = 7  # re-scan a week back each run; idempotency de-dupes the overlap.
# The FC feed pulls the WHOLE Chase bank feed (Benevity/Amer-Online payouts, wires —
# not just Stripe), overlapping everything the manual Chase CSV/PDF import already has.
# FC dates each credit by transacted_at; the CSV by posting date — they drift a day or
# two. So cross-source dedup matches same-amount within this window, not exact-date, or
# a near-dup deposit slips in and corrupts reconciliation (it did: a $2839.49 Amer
# Online Giv payout came in as FC 04-25 vs CSV 04-27 and orphaned a sibling deposit).
CROSS_WINDOW_DAYS = 5
# On-demand refresh: the subscription alone lets Stripe re-fetch from Chase about once a
# day on its own schedule, so a run could list a day-old snapshot. Each run asks for a
# fresh fetch and waits (bounded) for it before listing.
REFRESH_POLL_SECONDS = 5
REFRESH_MAX_POLLS = 24  # ≤ 2 minutes per account, then list whatever Stripe has


def _daynum(iso: str) -> int:
    y, m, d = iso[:10].split("-")
    return datetime(int(y), int(m), int(d)).toordinal()


def _chase_amount_dates(c) -> dict:
    """amount(2dp) → sorted list of dates for every Chase CSV/PDF row — the pool we
    dedup FC credits against (same amount, within CROSS_WINDOW_DAYS)."""
    out: dict = collections.defaultdict(list)
    for _d, _a in c.execute("SELECT date, amount FROM donations WHERE source LIKE 'chase_%'"):
        if _d:
            out[round(float(_a or 0), 2)].append(str(_d)[:10])
    for v in out.values():
        v.sort()
    return out


def _claim_chase_match(pool: dict, consumed: dict, amount: float, date_iso: str) -> bool:
    """True (and consumes) if an as-yet-unclaimed Chase row of the same amount sits
    within CROSS_WINDOW_DAYS of date_iso — i.e. this FC credit is that same deposit."""
    amt = round(amount, 2)
    dn = _daynum(date_iso)
    for i, cd in enumerate(pool.get(amt, [])):
        if i in consumed[amt]:
            continue
        if abs(_daynum(cd) - dn) <= CROSS_WINDOW_DAYS:
            consumed[amt].add(i)
            return True
    return False

# Internal money movement that credits the account but isn't a gift. Keyword-based —
# FC descriptions vary by bank; err toward flagging (a mis-flagged gift is caught by
# the FR team when a real deposit doesn't show as untagged, and can be re-tagged).
_TRANSFER_RE = re.compile(
    r"\b(cd\b|certificate of deposit|sweep|book transfer|telephone transfer|"
    r"internal transfer|transfer (to|from)|to (checking|savings)|money market|"
    r"maturit|redeem|redemption|principal)\b", re.I)
_REFUND_RE = re.compile(r"\b(refund|reversal|return)\b", re.I)


def _classify(desc: str) -> str:
    low = (desc or "").lower()
    if _TRANSFER_RE.search(low):
        return "Reconciliation"   # internal CD/sweep/transfer — not a gift
    if _REFUND_RE.search(low):
        return "Reimbursement"
    return "Institution"          # candidate gift, donor untagged


def _since_unix() -> int:
    """Watermark: OVERLAP_DAYS before the newest stripe_fc row (0 = full history)."""
    dates = [str(r.get("date"))[:10] for r in webdb.rows("donations", "source=?", (SOURCE,))
             if r.get("date")]
    if not dates:
        return 0
    try:
        newest = datetime.strptime(max(dates), "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return 0
    return int(newest.timestamp()) - OVERLAP_DAYS * 24 * 3600


def _subscribe(acct: str) -> None:
    """Subscribe the account to transactions so Stripe keeps them refreshed. Safe to
    call every run; tolerated if already subscribed."""
    r = requests.post(
        f"{stripe_fc.STRIPE_API}/financial_connections/accounts/{acct}/subscribe",
        auth=stripe_fc._auth(), data={"features[]": "transactions"}, timeout=30)
    if not r.ok:
        # Non-fatal: if it was already subscribed (or the account only supports a
        # one-shot refresh), listing below still returns whatever Stripe has.
        print(f"[stripe_fc] subscribe {acct}: {r.status_code} {r.text[:200]}",
              file=sys.stderr)


def _refresh_status(acct_obj: dict) -> str:
    return ((acct_obj.get("transaction_refresh") or {}).get("status") or "").lower()


def _refresh(acct: str, sleep=time.sleep) -> str:
    """Ask Stripe to fetch this account's transactions from the bank now, and wait until
    that fetch finishes. Returns the final status: 'succeeded' / 'failed' / 'pending'
    (still running when the wait ran out) / 'skipped' (Stripe refused the request) /
    'error' (the request or a poll broke).

    Never fatal: on anything but success the listing below still returns whatever Stripe
    last fetched, which is what every run got before this existed. Stripe rate-limits
    refreshes (`next_refresh_available_at`), so a refused request is expected now and then."""
    try:
        r = requests.post(
            f"{stripe_fc.STRIPE_API}/financial_connections/accounts/{acct}/refresh",
            auth=stripe_fc._auth(), data={"features[]": "transactions"}, timeout=30)
        if not r.ok:
            print(f"[stripe_fc] refresh {acct}: {r.status_code} {r.text[:200]}",
                  file=sys.stderr)
            return "skipped"
        status = _refresh_status(r.json())
        for _ in range(REFRESH_MAX_POLLS):
            if status != "pending":
                break
            sleep(REFRESH_POLL_SECONDS)
            status = _refresh_status(stripe_fc._get(f"financial_connections/accounts/{acct}"))
    except Exception as e:  # noqa: BLE001 — a refresh glitch must not block the listing
        print(f"[stripe_fc] refresh {acct} failed: {e}", file=sys.stderr)
        return "error"
    if status != "succeeded":
        print(f"[stripe_fc] refresh {acct} ended {status or 'unknown'} — listing what "
              f"Stripe already has", file=sys.stderr)
    return status or "unknown"


def _list_transactions(acct: str, since_unix: int) -> list[dict]:
    out: list[dict] = []
    after: str | None = None
    while True:
        params: dict = {"account": acct, "limit": 100}
        if since_unix:
            params["transacted_at[gte]"] = since_unix
        if after:
            params["starting_after"] = after
        r = requests.get(f"{stripe_fc.STRIPE_API}/financial_connections/transactions",
                         auth=stripe_fc._auth(), params=params, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Stripe API {r.status_code}: {r.text[:300]}")
        data = r.json()
        items = data.get("data", [])
        out.extend(items)
        if not data.get("has_more") or not items:
            break
        after = items[-1]["id"]
    return out


def _iso(unix: int) -> tuple[str, str]:
    d = datetime.fromtimestamp(int(unix), tz=timezone.utc)
    return d.strftime("%Y-%m-%d"), str(d.year)


def _is_givefreely(desc: str) -> bool:
    from donations_ingest import PLATFORM_BANK_KEYWORDS
    low = (desc or "").lower()
    return any(k in low for k in PLATFORM_BANK_KEYWORDS["Give-Freely"])


def _givefreely_account(txns: list[dict]) -> tuple[str, str] | None:
    """The donor account for Give Freely payouts, looked up only when `txns` holds one.
    A misconfigured account is logged and the payout lands untagged for a person to tag:
    it must not stop the rest of the bank feed."""
    if not any(int(t.get("amount") or 0) > 0 and _is_givefreely(t.get("description") or "")
               for t in txns):
        return None
    import givefreely_csv_import
    try:
        return givefreely_csv_import.payout_account()
    except LookupError:
        traceback.print_exc()
        return None


BANK_PENDING_KEY = "bank_pending_credits"   # app_config: credits Chase still shows as pending


def import_transactions(txns: list[dict], last4: str = "") -> dict:
    """Insert posted transactions as donations rows (insert-only-new).

    Credits keep their existing classification. Debits land as tag_type='Bank-Debit' with a
    negative `amount` — a deny-listed tag, so they are money OUT on the record without ever
    reaching a giving total. `txns` are Stripe FinancialConnectionsTransaction dicts."""
    now = webdb.now_iso()
    inserted = skipped_existing = skipped_cross = 0
    debits = 0
    pending: list[dict] = []
    givefreely = _givefreely_account(txns)     # before the write below: it may create the account
    with webdb._conn() as c:
        have_fc = {r[0] for r in c.execute(
            "SELECT donation_id FROM donations WHERE source=?", (SOURCE,))}
        # Cross-source: same-amount within CROSS_WINDOW_DAYS of a Chase CSV/PDF row →
        # that deposit is already recorded; don't re-import it (date drifts by a day
        # or two between the FC transacted_at and the CSV posting date).
        chase_pool = _chase_amount_dates(c)
        consumed: dict = collections.defaultdict(set)
        for t in txns:
            if t.get("status") == "pending" and int(t.get("amount") or 0) > 0:
                # Not imported until Chase posts it (a pending line can change or vanish), but
                # no longer silent: kept for Bank Recon's On its way and the pull's message.
                pdate, _ = _iso(t.get("transacted_at") or 0)
                pending.append({"id": t["id"], "date": pdate, "amount": int(t["amount"]) / 100.0,
                                "description": (t.get("description") or "").strip()[:80]})
            if t.get("status") != "posted":
                continue
            amt_cents = int(t.get("amount") or 0)
            if amt_cents == 0:                     # $0 verification pokes carry no information
                continue
            is_debit = amt_cents < 0
            amount = amt_cents / 100.0             # NEGATIVE for a debit, deliberately
            rid = f"DON-STRIPEFC-{t['id']}"
            if rid in have_fc:
                skipped_existing += 1
                continue
            date_iso, year = _iso(t.get("transacted_at") or 0)
            if not date_iso:
                continue
            # Cross-source dedup applies to CREDITS only: the Chase CSV/PDF importer parses
            # the deposits section and stops at "Withdrawals and Debits", so no debit can
            # already be present from that path and matching one would be a false positive.
            if not is_debit and _claim_chase_match(chase_pool, consumed, amount, date_iso):
                skipped_cross += 1                 # already imported via Chase CSV/PDF
                continue
            desc = (t.get("description") or "").strip()
            tag = "Bank-Debit" if is_debit else _classify(desc)
            notes = [f"fctxn={t['id']}"]
            if last4:
                notes.append(f"acct=····{last4}")
            if is_debit:
                # bank_ref truncates at 80 chars, which cuts the memo off before the
                # BEN:/<account> that identifies the payee — the only reliable way to tell an
                # affiliate transfer from a third-party regrant. Keep the whole thing.
                notes.append(f"memo={desc}")
            row = {
                "donation_id": rid, "platform": "Chase", "entity": "AF USA",
                "date": date_iso, "year": year, "currency": (t.get("currency") or "usd").upper(),
                "amount": amount, "amount_usd": amount,
                "donor_name": "", "donor_email": "", "donor_phone": "", "company": "",
                "bank_ref": desc[:80],
                "payment_method": "Bank (Stripe FC)",
                "account_name": desc[:80] or ("Chase Debit" if is_debit else "Chase Credit"),
                "tag_type": tag, "legal_entity": "",
                "match_amount": 0.0, "fees": 0.0, "net_amount": amount,
                "source_link": "", "source_tab": "Stripe Financial Connections",
                "source_row": 0, "poc": "",
                "notes": " · ".join(notes), "ingested_at": now, "source": SOURCE,
            }
            if givefreely and tag == "Institution" and _is_givefreely(desc):
                # Individual, as givefreely_csv_import tags them: a pool of shoppers' gifts.
                row.update(account_id=givefreely[0], account_name=givefreely[1],
                           donor_name=givefreely[1], tag_type="Individual",
                           tag_source="givefreely_payout", tagged_by="system", tagged_at=now)
            cols = ",".join(row.keys()); qs = ",".join("?" * len(row))
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(row.values()))
            have_fc.add(rid)
            inserted += 1
            debits += 1 if is_debit else 0
    return {"inserted": inserted, "debits": debits,
            "skipped_existing": skipped_existing,
            "skipped_cross_source": skipped_cross, "pending": pending}


def purge_chase_duplicates() -> int:
    """Delete untagged FC rows that duplicate a Chase CSV/PDF deposit (same amount
    within CROSS_WINDOW_DAYS) — cleans up near-dups inserted before the windowed
    dedup existed (they corrupt reconciliation). Only untagged aggregator rows
    (no account_id) are removed, so a manually-tagged FC gift is never deleted."""
    removed = 0
    with webdb._conn() as c:
        chase_pool = _chase_amount_dates(c)
        consumed: dict = collections.defaultdict(set)
        fc_rows = c.execute(
            # amount > 0: debits can't duplicate a Chase CSV/PDF row (that importer reads the
            # deposits section only), and the pool holds positive amounts, so a debit could only
            # ever match by accident.
            "SELECT donation_id, date, amount FROM donations "
            "WHERE source=? AND COALESCE(account_id,'')='' AND amount > 0 ORDER BY date", (SOURCE,)
        ).fetchall()
        for did, d, a in fc_rows:
            if d and _claim_chase_match(chase_pool, consumed, float(a or 0), str(d)[:10]):
                c.execute("DELETE FROM donations WHERE donation_id=?", (did,))
                removed += 1
    return removed


def _reconcile(stats: dict) -> dict:
    """Run the shared post-insert pass so the new rows classify, match donors, and
    reconcile into Bank Recon exactly like the CSV path (chase_csv_import tail)."""
    if not (stats.get("inserted") or stats.get("purged_duplicates")):
        return stats
    from donations_ingest import (_post_classify, build_match_indexes,
                                  match_donation, reconcile_bank_deposits)
    from constants import NOISE_TAG_SET as _NOISE   # the one owner; includes "Not a donation"
    all_rows = webdb.rows("donations")
    stats["reclassified_noise"] = _post_classify(all_rows)
    idx = build_match_indexes()
    for r in all_rows:
        if r.get("source") == SOURCE:
            # Only rows with no donor yet. Matching goes by name, and a gift keeps the name it
            # was tagged with, so re-matching a tagged gift after its account was renamed found
            # nothing and blanked the donor.
            if not r.get("account_id"):
                match_donation(r, idx)
            if r.get("tag_type") in _NOISE:
                r["account_id"] = ""
    stats["reconciliation"] = reconcile_bank_deposits(all_rows)
    with webdb._conn() as c:
        for r in all_rows:
            c.execute("UPDATE donations SET bank_deposit_id=?, tag_type=?, "
                      "account_id=? WHERE donation_id=?",
                      (r.get("bank_deposit_id"), r.get("tag_type"),
                       r.get("account_id"), r["donation_id"]))
    stats["contacts_linked"] = webdb.backfill_contact_ids(source_like=SOURCE)
    # reconcile_bank_deposits above re-matched Stripe children by date-greedy: restore the
    # ledger links, then book fees against them (stripe_api_import.settle_links).
    import stripe_api_import
    stats.update(stripe_api_import.settle_links())
    return stats


def mirror_india_transfers() -> int:
    """Book each AF USA → Avanti Fellows India wire as AF India inbound income.

    The affiliate transfers used to be a hand-transcribed list in
    `webdb._migrate_afusa_india_transfers`, refreshed whenever someone remembered to read
    the accountant's GL — which is why April 2026's $250,000 sat unrecorded for months.
    Now that debits are captured, the nightly can do it: every such wire goes to the SAME
    beneficiary account, so it is identifiable without judgement.

    Matched on the BENEFICIARY ACCOUNT, never the name. AF USA is the originator on every
    outbound wire, so "AVANTI FELLOWS USA" also appears in the memos of wires to
    Breakthrough Trust and Udhyam Learning Foundation — matching the name would book a
    third-party regrant as affiliate income.

    The mirrored row uses the same `DON-AFUSAIND-<date>-<amount>` id as the migration, so
    the two can never double-count: whichever runs first wins and the other is ignored.
    Returns the number of new rows."""
    made = 0
    ben = india_beneficiary_account()      # raises before anything is read or written
    with webdb._conn() as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(donations)").fetchall()]
        debits = c.execute(
            "SELECT date, amount, bank_ref, notes FROM donations "
            "WHERE source=? AND tag_type='Bank-Debit' AND amount < 0", (SOURCE,)).fetchall()
        have = {r[0] for r in c.execute(
            "SELECT donation_id FROM donations WHERE source='afusa_india_transfer'").fetchall()}
        ts = webdb.now_iso()
        import donation_grants
        tgrant = donation_grants.transfer_grant()   # the AFU grant a transfer pays (donations.grant_id)
        for d in debits:
            memo = f"{d[2] or ''} {d[3] or ''}"
            if ben not in memo.replace(" ", ""):
                continue
            usd = abs(float(d[1] or 0))
            rid = f"DON-AFUSAIND-{str(d[0]).replace('-', '')}-{int(usd)}"
            if rid in have:
                continue
            row = {k: "" for k in cols}
            row.update(donation_id=rid, date=d[0], year=str(d[0])[:4], currency="USD",
                       amount=usd, amount_usd=usd, donor_name="Avanti Fellows USA",
                       account_id="ACC-AFUSA", account_name="AF USA", tag_type="Institution",
                       platform="Bank-Wire", entity="AF India", source="afusa_india_transfer",
                       tag_source="stripe_fc_mirror", tagged_by="system", tagged_at=ts, grant_id=tgrant,
                       ingested_at=ts,
                       notes="AF USA → AF India operating transfer, matched automatically on "
                             f"beneficiary a/c ····{ben[-5:]}. "
                             "Tagged to AFU-ORG (flexible org-wide funding).")
            ic = [k for k in cols if k in row]
            c.execute(f"INSERT OR IGNORE INTO donations ({','.join(ic)}) "
                      f"VALUES ({','.join('?' * len(ic))})", [row[k] for k in ic])
            have.add(rid)
            made += 1
    if made:
        print(f"[stripe_fc] mirrored {made} AF USA → AF India transfer(s) as AF India income")
    return made


def run(full_history: bool = False) -> dict:
    """Pull every linked account since the watermark. Returns aggregate stats."""
    accounts = stripe_fc.linked_accounts()
    if not accounts:
        return {"error": "no linked accounts — link one at /admin/stripe-fc first",
                "inserted": 0}
    # Refresh the consent flag up front (sets stripe_fc_needs_reconsent for the nav
    # badge / Bank Recon banner) so a lapsed feed is flagged even if its pull below fails.
    try:
        status = stripe_fc.account_status()
        if status.get("needs_reconsent"):
            print("[stripe_fc] consent lapsed — reconnect at /admin/stripe-fc",
                  file=sys.stderr)
    except Exception as e:  # noqa: BLE001 — status is best-effort; don't block the pull
        print(f"[stripe_fc] status check failed: {e}", file=sys.stderr)
    # Clean up any near-dup FC rows a prior (exact-date) dedup let through, so a
    # duplicate Chase deposit can't distort reconciliation.
    purged = purge_chase_duplicates()
    since = 0 if full_history else _since_unix()
    total = {"inserted": 0, "skipped_existing": 0, "skipped_cross_source": 0,
             "purged_duplicates": purged,
             "accounts": len(accounts), "fetched": 0, "errors": 0, "refresh": {}}
    pending: list[dict] = []
    for a in accounts:
        aid = a.get("id")
        if not aid:
            continue
        try:
            _subscribe(aid)
            refreshed = _refresh(aid)
            total["refresh"][a.get("last4") or aid] = refreshed
            if refreshed == "succeeded":
                stripe_fc.record_refresh_ok(aid)
            txns = _list_transactions(aid, since)
        except Exception as e:  # noqa: BLE001 — a lapsed account can't list; flag is set,
            # keep going so other accounts still pull.
            print(f"[stripe_fc] pull failed for {aid}: {e}", file=sys.stderr)
            total["errors"] += 1
            continue
        total["fetched"] += len(txns)
        st = import_transactions(txns, a.get("last4") or "")
        for k in ("inserted", "skipped_existing", "skipped_cross_source"):
            total[k] += st[k]
        pending += st["pending"]
    # Credits Chase shows as pending: replaced on every pull that read all accounts, so a line
    # drops off once it posts (and is imported) or disappears (recon_pending.bank_rows reads it).
    if not total["errors"]:
        webdb.config_set(BANK_PENDING_KEY, json.dumps({"at": webdb.now_iso(), "rows": pending}), "system")
    total["pending"] = len(pending)
    # Affiliate transfers are the one debit we also book as AF India income (see
    # mirror_india_transfers). Every other debit stays a Bank-Debit and nothing else.
    config_error = None
    try:
        total["india_transfers_mirrored"] = mirror_india_transfers()
    except MissingOrgConfig as e:          # finish the pull, then fail the job (below)
        config_error = e
    total = _reconcile(total)
    # Record a successful pull so the admin page can show "last synced" + flag staleness.
    webdb.config_set(stripe_fc.LAST_PULL_KEY, webdb.now_iso(), "system")
    webdb.log("donations", "stripe-fc", "fc-import",
              f"accounts={total['accounts']} fetched={total['fetched']} "
              f"inserted={total['inserted']} skipped_existing={total['skipped_existing']} "
              f"skipped_cross={total['skipped_cross_source']} refresh={total['refresh']}", "system")
    if config_error:
        raise config_error
    return total


if __name__ == "__main__":
    print(run(full_history="--full" in sys.argv))
