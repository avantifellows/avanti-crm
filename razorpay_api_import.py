"""Razorpay API importer — pulls successful captured payments and inserts
each as a donations row with platform='Razorpay', entity='AF India'.

Auth: GCP Secret Manager secret `avanti-crm-razorpay` containing JSON
  {"key_id": "rzp_live_…", "key_secret": "…"}

API: GET /v1/payments?from=<unix>&to=<unix>&count=100&skip=N
Docs: https://razorpay.com/docs/api/payments/fetch-all/

Behaviour:
 - Pulls all payments since the last ingest's max(date), with a 7-day overlap
   for safety. First run pulls full history (~5 years cap per API).
 - Only paid payments are recorded: status 'captured', or 'refunded' (Razorpay's
   docs list it but do not say when a payment gets it). Auth-only and failed are skipped.
 - Stable donation_id: DON-RAZORPAY-{payment_id}.
 - Re-running upserts: existing row updated with latest payment metadata,
   manual tag fields preserved (same snapshot trick as chase_pdf_import).
 - Refunds tracked: a payment whose amount_refunded == amount gets tag_type
   'Reimbursement' so it nets out of donation totals. amount_refunded is recounted from
   the payment's own refunds, leaving out failed ones (with_refunds), because the docs do
   not say whether Razorpay takes a failed refund back off the payment.
 - A refund that FAILS gives the gift the tag it had before (refunds.py).
 - Every pull also re-reads the payments behind the last refunds.DAYS days of refunds: a
   refund can come long after its payment has left the 7-day window.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from datetime import datetime, timezone
from typing import Callable

import requests

import refunds
import webdb


RAZORPAY_API = "https://api.razorpay.com/v1"
SECRET_NAME = "avanti-crm-razorpay"
PAID = ("captured", "refunded")     # payment statuses that are, or were, a gift


def _load_keys() -> tuple[str, str]:
    """Load (key_id, key_secret) from env or Secret Manager."""
    if os.environ.get("RAZORPAY_KEY_ID") and os.environ.get("RAZORPAY_KEY_SECRET"):
        return os.environ["RAZORPAY_KEY_ID"], os.environ["RAZORPAY_KEY_SECRET"]
    if os.environ.get("RAZORPAY_JSON"):
        data = json.loads(os.environ["RAZORPAY_JSON"])
        return data["key_id"], data["key_secret"]
    # Pull from Secret Manager (VM SA must have secretAccessor on the secret).
    from google.cloud import secretmanager
    client = secretmanager.SecretManagerServiceClient()
    project = os.environ.get("GCP_PROJECT") or _detect_project()
    name = f"projects/{project}/secrets/{SECRET_NAME}/versions/latest"
    payload = client.access_secret_version(request={"name": name}).payload.data.decode()
    data = json.loads(payload)
    return data["key_id"], data["key_secret"]


def _detect_project() -> str:
    """Resolve project ID from metadata server on GCE, fall back to gcloud."""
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


def fetch_payments(since_unix: int | None = None,
                   until_unix: int | None = None) -> list[dict]:
    """Fetch all captured payments in [since_unix, until_unix]. Razorpay
    paginates; we walk skip until empty."""
    key_id, key_secret = _load_keys()
    auth = (key_id, key_secret)
    out: list[dict] = []
    skip = 0
    page_size = 100
    until = until_unix or int(time.time())
    since = since_unix or (until - 5 * 365 * 24 * 3600)  # 5y history cap
    while True:
        params = {"from": since, "to": until, "count": page_size, "skip": skip}
        r = requests.get(f"{RAZORPAY_API}/payments", auth=auth, params=params,
                         timeout=30)
        if not r.ok:
            raise RuntimeError(f"Razorpay API {r.status_code}: {r.text[:300]}")
        items = r.json().get("items", [])
        if not items:
            break
        out.extend(items)
        if len(items) < page_size:
            break
        skip += page_size
        # Razorpay free-tier rate-limit 30 req/s — we're well under.
    return out


def _get(path: str, **params) -> dict:
    r = requests.get(f"{RAZORPAY_API}{path}", auth=_load_keys(), params=params, timeout=30)
    if not r.ok:
        raise RuntimeError(f"Razorpay {path} {r.status_code}: {r.text[:300]}")
    return r.json()


def with_refunds(p: dict, get: Callable[[str], dict]) -> dict:
    """`p` with amount_refunded recounted from its refunds, leaving out failed ones. One call,
    and only for a payment that says it was refunded."""
    if not p.get("amount_refunded") and p.get("status") != "refunded":
        return p
    items = get(f"/payments/{p['id']}/refunds").get("items")
    if not items:          # it says refunded but lists none: take the payment at its word
        return p
    return {**p, "amount_refunded": sum(rf.get("amount") or 0 for rf in items if rf.get("status") != "failed")}


def refunded_payment_ids(days: int = refunds.DAYS) -> list[str]:
    """The payments behind every refund made in the last `days`, whatever became of it."""
    until, out, skip = int(time.time()), {}, 0
    while True:
        items = _get("/refunds", **{"from": until - days * 86400, "to": until, "count": 100,
                                    "skip": skip}).get("items") or []
        out.update((rf["payment_id"], 1) for rf in items if rf.get("payment_id"))
        if len(items) < 100:
            return list(out)
        skip += 100


def _last_ingest_ts() -> int | None:
    """Latest captured_at across already-ingested Razorpay rows, minus 7d
    overlap. Returns None if no prior ingest → triggers full history pull."""
    with webdb._conn() as c:
        row = c.execute(
            "SELECT MAX(date) FROM donations WHERE platform = 'Razorpay'"
        ).fetchone()
    if not row or not row[0]:
        return None
    try:
        dt = datetime.fromisoformat(row[0]).replace(tzinfo=timezone.utc)
        return int(dt.timestamp()) - 7 * 24 * 3600
    except Exception:
        return None


def _to_row(p: dict) -> dict | None:
    """Convert one Razorpay payment object to a donations row dict."""
    if p.get("status") not in PAID:
        return None
    pid = p.get("id") or ""
    if not pid:
        return None
    amt = (p.get("amount") or 0) / 100.0  # paise → INR
    fee = (p.get("fee") or 0) / 100.0
    tax = (p.get("tax") or 0) / 100.0
    refunded = (p.get("amount_refunded") or 0) / 100.0
    captured_at = p.get("created_at") or 0
    date_iso = datetime.fromtimestamp(captured_at, tz=timezone.utc).date().isoformat() \
        if captured_at else ""
    year = date_iso[:4] if date_iso else ""
    notes = p.get("notes") or {}
    name_from_notes = ""
    if isinstance(notes, dict):
        name_from_notes = (notes.get("name") or notes.get("donor_name")
                           or notes.get("display_name") or "")
    contact_name = (p.get("contact_name") or name_from_notes or "").strip()
    email = (p.get("email") or "").strip()
    phone = (p.get("contact") or "").strip()
    method = p.get("method") or ""
    currency = p.get("currency") or "INR"
    is_refund = refunded >= amt - 0.01 and refunded > 0
    tag_type = "Reimbursement" if is_refund else "Individual"
    donor_label = contact_name or email or "Anonymous (Razorpay)"
    return {
        "donation_id": f"DON-RAZORPAY-{pid}",
        "platform": "Razorpay",
        "entity": "AF India",
        "date": date_iso,
        "year": year,
        "currency": currency,
        "amount": amt,
        "amount_usd": 0.0,
        "donor_name": contact_name,
        "donor_email": email,
        "donor_phone": phone,
        "company": "",
        "bank_ref": p.get("description") or "",
        "payment_method": f"Razorpay ({method})" if method else "Razorpay",
        "account_name": donor_label,
        "legal_entity": donor_label,
        "tag_type": tag_type,
        "match_amount": 0.0,
        "fees": fee + tax,
        "net_amount": max(0.0, amt - fee - tax - refunded),
        "source_link": f"https://dashboard.razorpay.com/app/payments/{pid}",
        "source_tab": "Razorpay API",
        "source_row": 0,
        "source": "razorpay_api",
        "poc": "",
        "notes": _notes_text(notes),
    }


def _notes_text(notes) -> str:
    """donations.notes for a payment. Gifts from the /give/india page (giving_india.py)
    read like the Stripe page's ("giving page: monthly · sub_…"). The donor's PAN and address
    go to the admin-only donation_pan table instead (donation_pan.py), never into notes."""
    if not notes:
        return ""
    if isinstance(notes, dict) and notes.get("source") == "crm-give":
        freq = {"once": "one-time", "month": "monthly", "year": "annual"}.get(
            notes.get("giving_frequency", ""), "")
        sub = notes.get("subscription") or ""
        who = " ".join(str(notes.get("gift_for") or "").split())
        return (f"giving page: {freq}" + (f" · {sub}" if sub else "")
                + (f" · given for {who}" if who else ""))
    return json.dumps(notes)


_PRESERVE_FIELDS = (
    "account_id", "contact_id", "donor_name", "account_name", "tag_type",
    "company", "notes", "tag_source", "tag_reason", "tagged_by", "tagged_at",
    "bank_deposit_id",
)


def upsert(rows: list[dict]) -> dict:
    """Insert new Razorpay rows / update existing ones. Manual tagging
    (account_id, tag_source=manual_ui, etc.) preserved across re-pulls."""
    now = webdb.now_iso()
    refund_changes: list = []     # tag changes a refund, or its failure, made: logged at the end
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
            if prev_row:
                prev = dict(zip(_PRESERVE_FIELDS, prev_row))
                # Preserve manual tagging
                from constants import NOISE_TAG_SET as _NOISE   # the one owner; includes "Not a donation"
                has_manual = (
                    prev.get("account_id")
                    or (prev.get("tag_source") or "").startswith(("manual_",
                                                                  "alias_",
                                                                  "auto_match_",
                                                                  "sheet_backfill",
                                                                  "email_backfill"))
                    or (prev.get("tag_type") or "") in _NOISE)
                fresh, was = r.get("tag_type") or "", prev.get("tag_type") or ""
                if has_manual:
                    for k in _PRESERVE_FIELDS:
                        if prev.get(k):
                            r[k] = prev[k]
                    preserved += 1
                refund_changes.append(refunds.settle(c, r, fresh, was))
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
                refund_changes.append(refunds.settle(c, r, r["tag_type"], ""))
    refunds.log(refund_changes)
    return {"inserted": inserted, "updated": updated, "preserved": preserved}


def run(full_history: bool = False) -> dict:
    since = None if full_history else _last_ingest_ts()
    payments = fetch_payments(since_unix=since)
    refund_errors: list[str] = []      # loud, but a refunds hiccup must not stop the gifts

    def attempt(fn, fallback):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 — printed here, returned in refunds_error
            traceback.print_exc()
            refund_errors.append(f"{type(e).__name__}: {e}")
            return fallback
    seen = {p.get("id") for p in payments}
    for pid in attempt(refunded_payment_ids, []):
        if pid not in seen:
            payments += attempt(lambda: [_get(f"/payments/{pid}")], [])
    payments = [attempt(lambda: with_refunds(p, _get), p) for p in payments]
    rows = [_to_row(p) for p in payments]
    rows = [r for r in rows if r]
    stats = upsert(rows)
    # /give/india gifts carry the donor's PAN + address in their notes (admin-only table)
    import donation_pan
    stats["pans"] = sum(donation_pan.record(f"DON-RAZORPAY-{p.get('id')}", p.get("notes"))
                        for p in payments if p.get("status") in PAID)
    # gifts from a fundraiser page carry `fundraiser` in the same notes (fundraisers.py)
    import fundraisers
    stats["fundraiser_gifts"] = sum(
        fundraisers.link_from_notes(f"DON-RAZORPAY-{p.get('id')}", p.get("id"), p.get("notes"))
        for p in payments if p.get("status") in PAID)
    stats["fetched"] = len(payments)
    if refund_errors:
        stats["refunds_error"] = "; ".join(refund_errors)
    stats["captured"] = len(rows)
    stats["since"] = since
    stats["contacts_linked"] = webdb.backfill_contact_ids(
        source_like="razorpay_api")
    stats["fee_adjustments"] = webdb.auto_fee_adjustments()
    return stats


if __name__ == "__main__":
    import sys
    full = "--full" in sys.argv
    print(f"[razorpay] {'full' if full else 'incremental'} pull …")
    res = run(full_history=full)
    print(json.dumps(res, indent=2, default=str))
