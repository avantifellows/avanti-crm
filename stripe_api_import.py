"""Stripe API importer — pulls successful charges and inserts each as a
donations row with platform='Stripe', entity='AF USA'.

Auth: GCP Secret Manager secret `avanti-crm-stripe` containing JSON
  {"api_key": "sk_live_…"}

API: GET /v1/charges?created[gte]=<unix>&limit=100&starting_after=<id>
Docs: https://stripe.com/docs/api/charges/list

Behaviour:
 - Pulls all charges since the last ingest's max(date), 14-day overlap.
 - Charges where status='succeeded' AND paid=true are inserted as gifts.
 - A US bank transfer (ACH) still clearing is inserted as a PENDING row
   (source 'stripe_api-pending'): visible on the donor's record, but out of giving
   totals and receipts (server._is_pending_gift) until it settles, ~4 business days
   later, when the same DON-STRIPE-{id} row becomes an ordinary gift. One that then
   fails stays as a record, tagged 'Not a donation'; a failure never seen pending is skipped.
 - Stable donation_id: DON-STRIPE-{charge_id}. Re-running upserts.
 - Manual tag preservation across re-pulls (same snapshot trick).
 - Refunds (amount_refunded == amount) → tag_type='Reimbursement'.
 - A refund that FAILS (the bank sends it back, up to 30 days later) → the gift gets the tag
   it had before. Stripe puts amount_refunded back to 0, so the charge itself says so; what
   the tag was comes from the changelog row written when the refund was recorded. A row a
   person tagged Reimbursement has no such row and is left alone.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from datetime import datetime, timezone

import requests

import webdb


STRIPE_API = "https://api.stripe.com/v1"
PENDING_SOURCE = "stripe_api-pending"   # ACH still clearing (server._is_pending_gift)
FAILED_SOURCE = "stripe_api-failed"     # ACH that bounced after it was seen pending
SECRET_NAME = "avanti-crm-stripe"
REFUND_DAYS = 60                        # a refund can fail 30 days on (45 if it waited for funds)
REFUND_LOG = "stripe refund"            # changelog action: the tag before and after a refund, or its failure


def _load_key() -> str:
    """Load Stripe api_key from env or Secret Manager."""
    if os.environ.get("STRIPE_API_KEY"):
        return os.environ["STRIPE_API_KEY"]
    if os.environ.get("STRIPE_JSON"):
        return json.loads(os.environ["STRIPE_JSON"])["api_key"]
    from google.cloud import secretmanager
    client = secretmanager.SecretManagerServiceClient()
    project = os.environ.get("GCP_PROJECT") or _detect_project()
    name = f"projects/{project}/secrets/{SECRET_NAME}/versions/latest"
    payload = client.access_secret_version(request={"name": name}).payload.data.decode()
    return json.loads(payload)["api_key"]


def _detect_project() -> str:
    try:
        r = requests.get(
            "http://metadata.google.internal/computeMetadata/v1/project/project-id",
            headers={"Metadata-Flavor": "Google"}, timeout=2)
        if r.ok:
            return r.text.strip()
    except Exception:
        pass
    import subprocess
    return subprocess.check_output(
        ["gcloud", "config", "get-value", "project"]).decode().strip()


def fetch_charges(since_unix: int | None = None) -> list[dict]:
    """Pull all succeeded charges since `since_unix` (default: 10y back).
    Stripe paginates via `starting_after`; we walk until has_more=false."""
    key = _load_key()
    auth = (key, "")  # Stripe uses Basic auth with key as username
    out: list[dict] = []
    starting_after: str | None = None
    since = since_unix or int(time.time()) - 10 * 365 * 24 * 3600
    while True:
        params = {"limit": 100, "created[gte]": since,
                  "expand[]": ["data.customer", "data.balance_transaction"]}
        if starting_after:
            params["starting_after"] = starting_after
        r = requests.get(f"{STRIPE_API}/charges", auth=auth, params=params,
                         timeout=30)
        if not r.ok:
            raise RuntimeError(f"Stripe API {r.status_code}: {r.text[:300]}")
        data = r.json()
        items = data.get("data", [])
        if not items:
            break
        out.extend(items)
        if not data.get("has_more"):
            break
        starting_after = items[-1]["id"]
    return out


def fetch_refunded_charges(days: int = REFUND_DAYS) -> list[dict]:
    """The charges behind every refund made in the last `days`, whatever became of it. run()
    reads only charges CREATED in the last 14 days, so it would miss a refund of an older gift,
    and one that failed weeks after it was made."""
    auth = (_load_key(), "")
    out: dict[str, dict] = {}
    params = {"limit": 100, "created[gte]": int(time.time()) - days * 86400,
              "expand[]": ["data.charge.customer", "data.charge.balance_transaction"]}
    while True:
        r = requests.get(f"{STRIPE_API}/refunds", auth=auth, params=params, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Stripe refunds {r.status_code}: {r.text[:300]}")
        data = r.json()
        items = data.get("data", [])
        for rf in items:
            if isinstance(rf.get("charge"), dict):
                out[rf["charge"]["id"]] = rf["charge"]
        if not items or not data.get("has_more"):
            return list(out.values())
        params["starting_after"] = items[-1]["id"]


def _last_ingest_ts() -> int | None:
    with webdb._conn() as c:
        row = c.execute(
            "SELECT MAX(date) FROM donations WHERE platform = 'Stripe' "
            "AND source = 'stripe_api'").fetchone()
    if not row or not row[0]:
        return None
    try:
        dt = datetime.fromisoformat(row[0]).replace(tzinfo=timezone.utc)
        # 14-day overlap: an ACH charge settles (or fails) ~4 business days after it is
        # created, so the window must reach back far enough to see its pending row's outcome.
        return int(dt.timestamp()) - 14 * 24 * 3600
    except Exception:
        return None


def _to_row(ch: dict) -> dict | None:
    """Convert one Stripe Charge object to a donations row dict: a settled gift, or a
    bank transfer still clearing / failed (see the module docstring). Else None."""
    method = ((ch.get("payment_method_details") or {}).get("type") or "")
    status = ch.get("status")
    if ch.get("paid") and status == "succeeded":
        source = "stripe_api"
    elif method == "us_bank_account" and status in ("pending", "failed"):
        source = PENDING_SOURCE if status == "pending" else FAILED_SOURCE
    else:
        return None
    cid = ch.get("id") or ""
    if not cid:
        return None
    amt = (ch.get("amount") or 0) / 100.0
    refunded = (ch.get("amount_refunded") or 0) / 100.0
    # Fees + net live on the expanded balance_transaction object. With
    # expand[]=data.balance_transaction the field is a dict, otherwise a
    # bare id string (in which case we leave fees=0).
    fee = 0.0
    net_from_stripe = None
    fee_stripe = 0.0      # Stripe processing fee
    fee_platform = 0.0    # platform/Donorbox application fee (on top of Stripe)
    bt = ch.get("balance_transaction")
    if isinstance(bt, dict):
        fee = (bt.get("fee") or 0) / 100.0
        net_from_stripe = (bt.get("net") or 0) / 100.0
        # Split the total fee into its components (fee_details). Avanti runs
        # Donorbox-over-Stripe, so each charge carries a stripe_fee plus a
        # Donorbox application_fee — surface both so the deduction is legible.
        for fd in bt.get("fee_details") or []:
            amt_fd = (fd.get("amount") or 0) / 100.0
            if fd.get("type") == "application_fee":
                fee_platform += amt_fd
            else:  # stripe_fee, tax, etc. → Stripe side
                fee_stripe += amt_fd
    created = ch.get("created") or 0
    date_iso = datetime.fromtimestamp(created, tz=timezone.utc).date().isoformat() \
        if created else ""
    currency = (ch.get("currency") or "usd").upper()
    bd = ch.get("billing_details") or {}
    email = (bd.get("email") or ch.get("receipt_email") or "").strip()
    name = (bd.get("name") or "").strip()
    # Customer object (if expanded) may have a name too
    cust = ch.get("customer") or {}
    if isinstance(cust, dict):
        name = name or (cust.get("name") or cust.get("description") or "").strip()
        email = email or (cust.get("email") or "").strip()
    # Gifts from the /give page: giving.py puts how often the gift repeats (and the
    # subscription) on the Stripe customer when checkout completes.
    cmeta = (cust.get("metadata") or {}) if isinstance(cust, dict) else {}
    freq = {"once": "one-time", "month": "monthly", "year": "annual"}.get(
        cmeta.get("giving_frequency", ""), "")
    notes = (f"giving page: {freq}" + (f" · {cmeta['subscription']}" if cmeta.get("subscription") else "")
             if freq else "")
    desc = ch.get("description") or ""
    is_refund = refunded >= amt - 0.01 and refunded > 0
    tag_type = "Reimbursement" if is_refund else "Individual"
    donor_label = name or email or "Anonymous (Stripe)"
    return {
        "donation_id": f"DON-STRIPE-{cid}",
        "platform": "Stripe",
        "entity": "AF USA",
        "date": date_iso,
        "year": date_iso[:4],
        "currency": currency,
        "amount": amt,
        "amount_usd": amt if currency == "USD" else 0.0,
        "donor_name": name,
        "donor_email": email,
        "donor_phone": (bd.get("phone") or "").strip(),
        "company": "",
        "bank_ref": desc[:200],
        "payment_method": f"Stripe ({method})" if method else "Stripe",
        "account_name": donor_label,
        "legal_entity": donor_label,
        "tag_type": tag_type,
        "match_amount": 0.0,
        "fees": fee,
        "fee_stripe": fee_stripe,
        "fee_platform": fee_platform,
        "net_amount": (net_from_stripe - refunded
                       if net_from_stripe is not None
                       else max(0.0, amt - fee - refunded)),
        "source_link": f"https://dashboard.stripe.com/payments/{cid}",
        "source_tab": "Stripe API",
        "source_row": 0,
        "source": source,
        "poc": "",
        "notes": notes,
    }


_PRESERVE_FIELDS = (
    "account_id", "contact_id", "donor_name", "account_name", "tag_type",
    "company", "notes", "tag_source", "tag_reason", "tagged_by", "tagged_at",
    # bank_deposit_id is set by link_payouts after upsert — but if a row
    # already had a link from a previous run (especially the subset-sum
    # fallback for manual payouts), don't wipe it on re-pull.
    "bank_deposit_id",
)


def _tag_before_refund(c, did: str) -> str | None:
    """The tag a refund took off this row ("" = it was first seen already refunded), or None
    if a refund is not why it is a Reimbursement: a person tagged it so."""
    row = c.execute("SELECT old, new FROM changelog WHERE table_name = 'donations' AND row_id = ? "
                    "AND action = ? ORDER BY rowid DESC LIMIT 1", (did, REFUND_LOG)).fetchone()
    return row[0] if row and row[1] == "Reimbursement" else None


def _log_refunds(changes: list[dict]) -> None:
    """Write what upsert did to refunded rows: the tag change on the gift (_tag_before_refund
    reads it back), and a failed refund on the donor's account, because the donor has not been
    repaid and someone has to arrange it another way."""
    for ch in changes:
        webdb.log_change("donations", ch["did"], REFUND_LOG, "system",
                         [{"field": "tag_type", "old": ch["old"], "new": ch["new"]}])
        if ch["new"] != "Reimbursement":
            note = (f"Stripe refund of {ch['currency']} {ch['amount']:,.2f} (gift of {ch['date']}) failed: the "
                    f"money is back with us and the donor has NOT been repaid. The gift is tagged {ch['new']} again. "
                    "If it should still go back, arrange it another way.")
            print(f"[stripe] {ch['did']}: {note}", flush=True)
            if ch["account_id"]:
                webdb.log("accounts", ch["account_id"], "refund failed", note, "system")


def upsert(rows: list[dict]) -> dict:
    now = webdb.now_iso()
    refunds: list[dict] = []     # tag changes a refund, or its failure, made: logged at the end
    inserted = 0
    updated = 0
    preserved = 0
    with webdb._conn() as c:
        for r in rows:
            did = r["donation_id"]
            prev_row = c.execute(
                "SELECT account_id, contact_id, donor_name, account_name, "
                "tag_type, company, notes, tag_source, tag_reason, "
                "tagged_by, tagged_at FROM donations WHERE donation_id = ?",
                (did,)).fetchone()
            if not prev_row and r.get("source") == FAILED_SOURCE:
                continue        # failed before we ever saw it: nothing to record
            if prev_row:
                prev = dict(zip(_PRESERVE_FIELDS, prev_row))
                from constants import NOISE_TAG_SET as _NOISE   # the one owner; includes "Not a donation"
                has_manual = (
                    prev.get("account_id")
                    or (prev.get("tag_source") or "").startswith(("manual_",
                                                                  "alias_",
                                                                  "auto_match_",
                                                                  "sheet_backfill",
                                                                  "email_backfill"))
                    or (prev.get("tag_type") or "") in _NOISE)
                refund = r.get("tag_type") == "Reimbursement"   # fully refunded since last seen
                fresh_tag, was = r.get("tag_type") or "", prev.get("tag_type") or ""
                if has_manual:
                    for k in _PRESERVE_FIELDS:
                        if prev.get(k):
                            r[k] = prev[k]
                    preserved += 1
                if refund:
                    # A refund outranks the kept tag: otherwise a gift refunded after it was first
                    # recorded keeps counting as giving (its donor link stays).
                    r["tag_type"] = "Reimbursement"
                elif was == "Reimbursement":
                    before = _tag_before_refund(c, did)
                    if before is not None:      # the refund failed: give the gift its tag back
                        r["tag_type"] = before or fresh_tag
                if r["tag_type"] != was and "Reimbursement" in (r["tag_type"], was):
                    refunds.append({"did": did, "old": was, "new": r["tag_type"], "date": r["date"],
                                    "currency": r["currency"], "amount": r["amount"],
                                    "account_id": r.get("account_id") or ""})
                if r.get("source") == FAILED_SOURCE:
                    # the bank debit bounced: a record of the attempt, never a gift
                    r["tag_type"] = "Not a donation"
                    r["tag_reason"] = "bank transfer failed"
                r["ingested_at"] = now
                cols = [k for k in r.keys() if k != "donation_id"]
                set_clause = ", ".join(f"{k}=?" for k in cols)
                c.execute(
                    f"UPDATE donations SET {set_clause} WHERE donation_id = ?",
                    [r[k] for k in cols] + [did])
                updated += 1
            else:
                r["ingested_at"] = now
                cols = list(r.keys())
                placeholders = ",".join("?" * len(cols))
                c.execute(
                    f"INSERT INTO donations({','.join(cols)}) "
                    f"VALUES({placeholders})",
                    [r[k] for k in cols])
                inserted += 1
                if r.get("tag_type") == "Reimbursement":
                    refunds.append({"did": did, "old": "", "new": "Reimbursement"})
    _log_refunds(refunds)
    return {"inserted": inserted, "updated": updated, "preserved": preserved}


def fetch_payouts(since_unix: int | None = None) -> list[dict]:
    """Pull all paid-out payouts since since_unix."""
    key = _load_key()
    auth = (key, "")
    out: list[dict] = []
    starting_after: str | None = None
    since = since_unix or int(time.time()) - 10 * 365 * 24 * 3600
    while True:
        params = {"limit": 100, "created[gte]": since, "status": "paid"}
        if starting_after:
            params["starting_after"] = starting_after
        r = requests.get(f"{STRIPE_API}/payouts", auth=auth, params=params,
                         timeout=30)
        if not r.ok:
            raise RuntimeError(f"Stripe payouts {r.status_code}: {r.text[:300]}")
        data = r.json()
        items = data.get("data", [])
        if not items:
            break
        out.extend(items)
        if not data.get("has_more"):
            break
        starting_after = items[-1]["id"]
    return out


def fetch_payout_bts(payout_id: str) -> list[dict]:
    """Full balance-transaction ledger for an automatic payout. Each entry has
    type ('charge', 'payout', 'advance', 'advance_funding', 'stripe_fee',
    'payout_failure', …), amount, net, and source. Walking the whole ledger —
    not just charges — lets the linker follow Stripe Capital advance chains
    (instant payouts settle as advance/payout lines pointing at another po_id).
    Stripe rejects this filter for manually-created payouts."""
    key = _load_key()
    auth = (key, "")
    out: list[dict] = []
    starting_after: str | None = None
    while True:
        params = {"limit": 100, "payout": payout_id}
        if starting_after:
            params["starting_after"] = starting_after
        r = requests.get(f"{STRIPE_API}/balance_transactions",
                         auth=auth, params=params, timeout=30)
        if not r.ok:
            raise RuntimeError(f"Stripe bt {r.status_code}: {r.text[:300]}")
        data = r.json()
        items = data.get("data", [])
        if not items:
            break
        out.extend(items)
        if not data.get("has_more"):
            break
        starting_after = items[-1]["id"]
    return out


def _match_payouts_to_deposits(payouts: list[dict], chase: list) -> dict:
    """payout_id -> Chase Bank-Deposit donation_id, by EXACT amount (±$0.01).
    When several deposits share an amount, the nearest arrival date breaks the
    tie. Each deposit is claimed once. Deterministic — no date-window guessing
    for the match itself, date is only a tiebreaker."""
    deposits = []
    for did, cdate, camt in chase:
        try:
            d = datetime.fromisoformat(cdate).date()
        except Exception:
            d = None
        deposits.append({"id": did, "date": d, "amount": float(camt or 0)})
    used: set[str] = set()
    out: dict[str, str] = {}
    for po in payouts:
        amt = (po.get("amount") or 0) / 100.0
        arr = po.get("arrival_date") or po.get("created") or 0
        arr_d = datetime.fromtimestamp(arr, tz=timezone.utc).date()
        cands = [d for d in deposits
                 if abs(d["amount"] - amt) <= 0.01 and d["id"] not in used]
        if not cands:
            continue
        best = min(cands, key=lambda d: abs((d["date"] - arr_d).days)
                   if d["date"] else 10**6)
        out[po["id"]] = best["id"]
        used.add(best["id"])
    return out


_GIFT_BT_TYPES = ("charge", "payment")
AWAITING_DAYS = 7   # a payout this recent with no Chase credit yet is still on its way to the bank


def link_payouts(payouts: list[dict]) -> dict:
    """Ledger-deterministic Stripe→Chase linking. Two passes:

    1. Match every payout (automatic AND manual) to its Chase deposit by exact
       amount.
    2. For each automatic payout, read its full balance-transaction ledger and
       route its charges to the payout that actually delivered their cash:
         - normal charges → this payout's deposit;
         - charges consumed by a Stripe Capital *advance* (an instant/manual
           payout) → the advance-target payout's deposit. The advance shows up
           as payout/advance lines whose source is another po_id; we attribute
           the charges there when their net matches that instant payout's
           amount. This is why a charge can settle in a tiny ($10) automatic
           payout on paper while its cash left earlier via an instant payout.

    bank_deposit_id is overwritten — the Stripe ledger is authoritative, so any
    prior link is corrected on every run (self-healing)."""
    linked_charges = 0
    awaiting = 0
    routed_via_advance = 0
    unresolved: list[dict] = []
    po_by_id = {p["id"]: p for p in payouts}
    with webdb._conn() as c:
        chase = c.execute(
            "SELECT donation_id, date, amount FROM donations "
            "WHERE platform='Chase' AND tag_type='Bank-Deposit' "
            "AND (LOWER(bank_ref) LIKE '%stripe%' "
            "     OR LOWER(account_name) LIKE '%stripe%')"
        ).fetchall()
        po2dep = _match_payouts_to_deposits(payouts, chase)
        for po in payouts:
            if not po.get("automatic"):
                continue  # manual payouts have no fetchable ledger; their
                          # charges are recovered via the advance lines below
            try:
                bts = fetch_payout_bts(po["id"])
            except RuntimeError as e:
                if "automatic transfers" in str(e):
                    continue
                raise
            # "payment" = a US bank-account (ACH) payment, py_…: settled into this payout just
            # like a card charge. Reading only "charge" left every bank-transfer gift to the
            # date guess in reconcile_bank_deposits.
            gifts = [b for b in bts if b.get("type") in _GIFT_BT_TYPES and b.get("source")]
            charges = [b["source"] for b in gifts]
            if not charges:
                continue
            charge_net = sum((b.get("net") or 0) / 100.0 for b in gifts)
            # Instant/Capital advance targets settling in this payout.
            adv_targets = {b.get("source") for b in bts
                           if b.get("type") in ("payout", "advance", "advance_funding")
                           and str(b.get("source", "")).startswith("po_")
                           and b.get("source") != po["id"]}
            dest = po["id"]
            for t in adv_targets:
                tp = po_by_id.get(t)
                if not tp:
                    continue
                t_amt = (tp.get("amount") or 0) / 100.0
                # Charges fed this advance if their net ≈ the instant payout.
                if abs(t_amt - charge_net) <= max(50.0, charge_net * 0.01):
                    if po2dep.get(t):
                        dest = t
                        routed_via_advance += 1
                    break
            dep = po2dep.get(dest)
            if not dep:
                unresolved.append({"payout": po["id"], "dest": dest,
                                   "charges": len(charges)})
                # A payout due in the last week whose Chase credit isn't in yet (still pending at
                # the bank): its gifts are in NO deposit yet. Clear the date guess
                # reconcile_bank_deposits made, or a gift that settled at Stripe rides along with a
                # same-day gift's payout (one donor's $1,530 on another donor's 4 Nov deposit, Nov 2026).
                # Older unmatched payouts are left as they are.
                if time.time() - (po.get("arrival_date") or 0) <= AWAITING_DAYS * 86400:
                    ids = [f"DON-STRIPE-{cid}" for cid in charges]
                    awaiting += c.execute(
                        f"UPDATE donations SET bank_deposit_id = '' WHERE donation_id IN "
                        f"({','.join('?' * len(ids))}) AND IFNULL(bank_deposit_id,'') <> ''",
                        ids).rowcount
                continue
            don_ids = [f"DON-STRIPE-{cid}" for cid in charges]
            ph = ",".join("?" * len(don_ids))
            n = c.execute(
                f"UPDATE donations SET bank_deposit_id = ? "
                f"WHERE donation_id IN ({ph}) "
                f"AND (bank_deposit_id IS NULL OR bank_deposit_id <> ?)",
                [dep] + don_ids + [dep]).rowcount
            linked_charges += n
    return {"linked_charges": linked_charges,
            "awaiting_deposit": awaiting,
            "routed_via_advance": routed_via_advance,
            "payouts_matched": len(po2dep),
            "unresolved": unresolved}


def relink_stripe_payouts() -> dict:
    """Re-assert ledger-accurate Stripe charge→deposit links (link_payouts) after a
    reconcile_bank_deposits pass. reconcile_bank_deposits resets bank_deposit_id on
    every non-Chase row and re-matches Stripe children by inferior date-greedy — so
    any importer that runs it (chase_csv, stripe_fc) must re-run this afterwards or
    Stripe's accurate ledger links are lost. Tolerant: returns an {error} dict (no
    raise) if the Stripe API/key is unavailable (e.g. offline local import)."""
    if os.environ.get("PYTEST_CURRENT_TEST"):
        return {"skipped": "test env"}   # never hit the Stripe API from the suite
    try:
        return link_payouts(fetch_payouts())
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def settle_links() -> dict:
    """The tail every reconcile must end with, in this order:
      1. relink_stripe_payouts — reconcile_bank_deposits wipes every gift's deposit link and
         re-matches Stripe gifts by date; the Stripe ledger puts them back where the cash went.
      2. webdb.auto_fee_adjustments — then book each deposit's fee gap against the RIGHT gifts.
    The six-hourly reconcile ran neither, so every money run left Stripe gifts on date guesses
    and the fee rows detached (Bank Recon's "Doesn't add up" read 11, Nov 2026); the importers
    ran them in the other order, booking fees against the guessed links."""
    out = {"stripe_relink": relink_stripe_payouts()}
    out["fee_adjustments"] = webdb.auto_fee_adjustments()
    return out


def run(full_history: bool = False) -> dict:
    since = None if full_history else _last_ingest_ts()
    charges = fetch_charges(since_unix=since)
    refunds_error = ""
    try:
        seen = {ch["id"] for ch in charges}
        charges += [ch for ch in fetch_refunded_charges() if ch["id"] not in seen]
    except Exception as e:  # noqa: BLE001 — loud, but a refunds hiccup must not stop the gifts
        traceback.print_exc()
        refunds_error = f"{type(e).__name__}: {e}"
    rows = [_to_row(ch) for ch in charges]
    rows = [r for r in rows if r]
    stats = upsert(rows)
    stats["fetched"] = len(charges)
    if refunds_error:
        stats["refunds_error"] = refunds_error
    stats["succeeded"] = sum(r["source"] == "stripe_api" for r in rows)
    stats["pending"] = sum(r["source"] == PENDING_SOURCE for r in rows)
    stats["since"] = since
    # Link to Chase payouts. Always full-history payouts walk (cheap, ~20
    # payouts/year) so older charges get linked if Chase row arrives later.
    try:
        payouts = fetch_payouts()
        stats["payouts"] = link_payouts(payouts)
    except Exception as e:  # noqa: BLE001
        stats["payouts_error"] = f"{type(e).__name__}: {e}"
    stats["contacts_linked"] = webdb.backfill_contact_ids(
        source_like="stripe_api%")      # includes pending bank transfers
    stats["fee_adjustments"] = webdb.auto_fee_adjustments()
    return stats


if __name__ == "__main__":
    import sys
    full = "--full" in sys.argv
    print(f"[stripe] {'full' if full else 'incremental'} pull …")
    res = run(full_history=full)
    print(json.dumps(res, indent=2, default=str))
