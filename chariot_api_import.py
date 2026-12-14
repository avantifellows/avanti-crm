"""Chariot → AF USA gifts, and the link from each gift to the Chase credit that paid it.

Chariot (givechariot.com) collects gifts that DAF sponsors (Daffy, Fidelity, Schwab, …) and
workplace-giving platforms send to AF USA. The money does not come to Chase directly: it lands
in a Chariot Deposit Account (held at Column N.A.), and reaches Chase only when someone
transfers it out. Chariot's own help pages say an outbound transfer is not tied to particular
deposits, and one transfer may carry several. So the Chase line ("CHARIOT …") names no donor,
and the donors are known only to Chariot. This module asks Chariot for them.

API (docs.givechariot.com, version v2026-04-01):
  GET https://api.givechariot.com/v1/donations   Authorization: Bearer <API key>
  query limit (≤100), page_token; response {"results": [...], "next_page_token": "..."}.
  Amounts are integer cents (amount_gross, amount_net, amount_fee).
The key is the org's production key, issued by Chariot support on request, kept in
GCP Secret Manager as `avanti-crm-chariot` = {"api_key": "..."}, or env CHARIOT_API_KEY.
Without a key the pull reports "not configured" and does nothing else.

What becomes a gift: a donation whose payment_status is RECEIVED_IN_CHARIOT, i.e. the money is
in the Chariot account. INCOMING_* (promised, not paid yet) waits for a later run. *_OUTSIDE_*
(paid some other way, e.g. a cheque straight to Chase) is never imported: the CRM already has
that money from the bank, and a second row would count it twice. CANCELED is skipped, and a
gift already held that Chariot later cancels is reported (canceled_after_import), not deleted.

Each gift: donation_id DON-CHARIOT-<Chariot donation id>, platform "Chariot", insert-only (a
gift already held is never rewritten, so the team's tagging and receipts stay). bank_ref is the
Chariot deposit id; period_end is the day the money reached Chariot. receipt_method names the
DAF sponsor ("Daffy grant"), which is what receipts.py reads to send the DAF acknowledgement,
not a tax receipt (the donor deducted the gift when they funded the DAF).

Linking (link_to_chase, called by donations_ingest.reconcile_bank_deposits): Chariot credits on
Chase are matched oldest first. Each takes the oldest unlinked Chariot deposits, whole, whose
net total equals the credit to the cent, received on or before the credit's date. A credit
that no run of deposits adds up to is left alone, and so are its gifts: Bank Recon then shows
the credit as missing gifts rather than a wrong link.

Run:  python chariot_api_import.py [--reconcile]
"""
from __future__ import annotations

import json
import os
import sys
from datetime import date

import requests

import webdb

API = "https://api.givechariot.com/v1"
SECRET_NAME = "avanti-crm-chariot"
PLATFORM = "Chariot"
SOURCE = "chariot_api"
ANON_LABEL = "Anonymous (AF USA)"
RECEIVED = "RECEIVED_IN_CHARIOT"
# The Chase credit of a transfer out of Chariot is recognised by the words in
# donations_ingest.PLATFORM_BANK_KEYWORDS["Chariot"] and constants.BANK_DEPOSIT_KEYWORDS.


# ------------------------------------------------------------------ API
def _load_key() -> str:
    """The API key, from env or Secret Manager. '' when there is none (not configured)."""
    if os.environ.get("CHARIOT_API_KEY"):
        return os.environ["CHARIOT_API_KEY"]
    from google.api_core.exceptions import NotFound, PermissionDenied
    from google.cloud import secretmanager
    from razorpay_api_import import _detect_project
    project = os.environ.get("GCP_PROJECT") or _detect_project()
    name = f"projects/{project}/secrets/{SECRET_NAME}/versions/latest"
    try:
        payload = secretmanager.SecretManagerServiceClient().access_secret_version(
            request={"name": name}).payload.data.decode()
    except (NotFound, PermissionDenied):
        # Secret Manager answers 403, not 404, for a secret the VM may not read, and it can't
        # tell the two apart: until the secret exists (and the VM's service account can read it)
        # the pull is "not configured", which ⟳ Pull latest shows as "Chariot not set up".
        return ""
    return json.loads(payload)["api_key"]


def fetch_donations(key: str) -> list[dict]:
    """Every donation Chariot holds for the org, all pages."""
    out, token = [], None
    while True:
        params = {"limit": 100}
        if token:
            params["page_token"] = token
        r = requests.get(f"{API}/donations", params=params, timeout=30,
                         headers={"Authorization": f"Bearer {key}"})
        if not r.ok:
            raise RuntimeError(f"Chariot API {r.status_code} (request "
                               f"{r.headers.get('X-Request-Id', '?')}): {r.text[:300]}")
        body = r.json()
        out.extend(body.get("results") or [])
        token = body.get("next_page_token")
        if not token:
            return out


# ------------------------------------------------------------------ rows
def _usd(cents) -> float:
    return round((cents or 0) / 100.0, 2)


def _day(ts) -> str:
    return (ts or "")[:10]


def to_row(d: dict, now: str) -> dict | None:
    """One Chariot donation → a donations row, or None if the money isn't in Chariot yet."""
    if d.get("payment_status") != RECEIVED or not d.get("id"):
        return None
    att = d.get("attribution") or {}
    donor = att.get("primary_donor") or {}
    joint = (att.get("joint_donor") or {}).get("full_name") or ""
    name = (donor.get("full_name")
            or " ".join(x for x in (donor.get("first_name"), donor.get("last_name")) if x) or "").strip()
    daf = d.get("donor_advised_fund_grant") or {}
    match = d.get("corporate_match") or {}
    via = (d.get("platform") or {}).get("name") or ""
    settle = d.get("settlement") or {}
    gross = _usd(d.get("amount_gross"))
    net = _usd(d.get("amount_net")) if d.get("amount_net") is not None else gross
    fees = _usd(d.get("amount_fee")) if d.get("amount_fee") is not None else round(gross - net, 2)
    day = _day(d.get("effective_date") or d.get("created_at"))
    sponsor = daf.get("organization_name") or ""
    if sponsor:
        method, receipt_method = "DAF via Chariot", f"{sponsor} grant"
    else:
        who = match.get("company_name") or via or "Workplace giving"
        method, receipt_method = "Workplace giving via Chariot", f"{who} via Chariot"
    notes = [f"chariot={d['id']}", f"deposit={settle.get('deposit_id') or ''}"]
    if daf.get("donor_fund_name"): notes.append(f"fund={daf['donor_fund_name']}")
    if daf.get("program_name") and daf.get("program_name") != sponsor:
        notes.append(f"program={daf['program_name']}")
    if joint:                      notes.append(f"joint={joint}")
    if d.get("purpose"):           notes.append(d["purpose"])
    if d.get("note"):              notes.append(f"note: {d['note']}")
    if d.get("external_id"):       notes.append(f"ref={d['external_id']}")
    currency = d.get("currency") or "USD"
    return {
        "donation_id": f"DON-{PLATFORM.upper()}-{d['id']}", "platform": PLATFORM, "entity": "AF USA",
        "date": day, "year": day[:4], "currency": currency,
        "amount": gross, "amount_usd": gross if currency == "USD" else 0.0,
        "donor_name": name, "donor_email": (donor.get("email") or "").strip(),
        "donor_phone": (donor.get("phone") or "").strip(),
        "company": match.get("company_name") or "",
        "bank_ref": settle.get("deposit_id") or "",
        "payment_method": method, "receipt_method": receipt_method,
        "account_name": name or ANON_LABEL,
        "legal_entity": daf.get("donor_fund_name") or name or ANON_LABEL,
        "tag_type": "Individual",
        "match_amount": _usd(match.get("match_amount")), "fees": fees, "net_amount": net,
        "source_link": "", "source_tab": PLATFORM, "source_row": 0, "poc": "",
        "notes": " · ".join(notes), "ingested_at": now, "source": SOURCE,
        "period_end": _day(settle.get("received_at")) or day,
    }


def import_donations(donations: list[dict]) -> dict:
    """Insert each received donation not already held. Returns what happened, per status."""
    from donations_ingest import build_match_indexes, match_donation
    now = webdb.now_iso()
    idx = build_match_indexes()
    inserted, waiting, outside, canceled_after = [], [], [], []
    with webdb._conn() as c:
        # held gift → its tag (a canceled gift the team already tagged Reimbursement is settled)
        have = dict(c.execute("SELECT donation_id, IFNULL(tag_type,'') FROM donations "
                              "WHERE donation_id LIKE 'DON-CHARIOT-%'").fetchall())
        for d in donations:
            did = f"DON-{PLATFORM.upper()}-{d.get('id')}"
            status = d.get("payment_status") or ""
            if status == "CANCELED":
                if did in have and have[did] != "Reimbursement":
                    canceled_after.append(did)
                continue
            if status.endswith("_OUTSIDE_CHARIOT"):
                outside.append(d.get("id"))
                continue
            row = to_row(d, now)
            if row is None:
                waiting.append(d.get("id"))
                continue
            if did in have:
                continue
            match_donation(row, idx)
            cols = ",".join(row.keys())
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({','.join('?' * len(row))})",
                      tuple(row.values()))
            inserted.append(did)
    if inserted:
        webdb.backfill_contact_ids(source_like=SOURCE)
    return {"donations": len(donations), "inserted": inserted, "waiting": len(waiting),
            "paid_outside_chariot": len(outside), "canceled_after_import": canceled_after}


def run(reconcile: bool = False) -> dict:
    """Pull every Chariot donation and add the received ones as gifts. With reconcile=True and
    something new, finishes with reconcile_only.run (which calls link_to_chase)."""
    key = _load_key()
    if not key:
        return {"skipped": f"not configured: no Chariot API key readable (secret {SECRET_NAME} "
                           "missing or not readable by this machine, and no CHARIOT_API_KEY)"}
    out = import_donations(fetch_donations(key))
    if out["canceled_after_import"]:
        # Loud until someone looks: the gift still counts here. Tag it Reimbursement once the
        # money has gone back (or Chariot's cancel was a mistake: then nothing to do but ask).
        out["error"] = (f"{len(out['canceled_after_import'])} Chariot gift(s) canceled after "
                        "import, still counted here (tag Reimbursement if the money went back): "
                        + ", ".join(out["canceled_after_import"]))
    if reconcile and out["inserted"]:
        import reconcile_only
        out["reconcile"] = reconcile_only.run()
    return out


# ------------------------------------------------------------------ link to Chase
def _d(s: str) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def _net(r: dict) -> float:
    n = float(r.get("net_amount") or 0)
    return n if n > 0 else float(r.get("amount") or 0)


def link_to_chase(rows: list[dict], chase_by_platform: dict, used: set) -> int:
    """Set bank_deposit_id on Chariot gifts: each Chariot credit on Chase, oldest first, takes
    the oldest unlinked Chariot deposits (whole) received on or before it whose net total
    equals it to the cent. Claims each credit at most once (`used`, shared with the passes that
    follow). Returns the number of gifts linked."""
    deposits: dict[str, list[dict]] = {}
    for r in rows:
        if (r.get("platform") == PLATFORM and (r.get("amount") or 0) > 0
                and not r.get("bank_deposit_id")):
            deposits.setdefault(r.get("bank_ref") or r["donation_id"], []).append(r)
    queue = sorted(deposits.values(),
                   key=lambda g: min((g_r.get("period_end") or g_r.get("date") or "") for g_r in g))
    linked = 0
    for credit in sorted(chase_by_platform.get(PLATFORM, []), key=lambda c: c.get("date") or ""):
        if credit.get("donation_id") in used or not queue:
            continue
        cday, target = _d(credit.get("date")), round(float(credit.get("amount") or 0), 2)
        total, take = 0.0, 0
        for grp in queue:
            if not cday or (_d(grp[0].get("period_end") or grp[0].get("date")) or cday) > cday:
                break
            total = round(total + sum(_net(r) for r in grp), 2)
            take += 1
            if abs(total - target) <= 0.01 or total > target + 0.01:
                break
        if not take or abs(total - target) > 0.01:
            continue
        for grp in queue[:take]:
            for r in grp:
                r["bank_deposit_id"] = credit["donation_id"]
                linked += 1
        credit["tag_type"] = "Bank-Deposit"
        credit["account_id"] = ""          # a credit with children carries no donor of its own
        used.add(credit["donation_id"])
        queue = queue[take:]
    return linked


if __name__ == "__main__":
    res = run(reconcile="--reconcile" in sys.argv)
    print("chariot_api_import:", json.dumps({k: v for k, v in res.items() if k != "reconcile"},
                                            default=str))
    sys.exit(1 if res.get("error") else 0)
