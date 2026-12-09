"""Import a Bonterra (CyberGrants) payment_detail CSV.

The team downloads matching-gift payment reports from Bonterra (formerly
CyberGrants). Each row = one payment leg — typically:
  - the employee donation (Payment Funding Source = 'employee') and
  - the company match  (Payment Funding Source = 'company')
which are issued under separate Payment Numbers but reference the same
donor. Funds flow to the charity via a pass-through agent — for Avanti
that's 'Charities Aid Foundation America', so the Chase deposit ref will
look like 'CHARITIES AID FNDTN AMER' / 'CAF AMERICA'.

Each row lands as a donation row tagged source='csv:bonterra:<filename>'.
Anonymous donors → the Anonymous (AF USA) account. Period_end is the Payment Date so the
reconciler picks up the next Chase deposit after the payment.
"""
from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime

import webdb


def _s(v): return "" if v is None else str(v).strip()


def _num(v):
    s = re.sub(r"[^\d.\-]", "", _s(v))
    try:
        return float(s) if s else 0.0
    except ValueError:
        return 0.0


def _parse_date(s):
    s = _s(s)
    if not s:
        return "", ""
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%m/%d/%y", "%d-%b-%Y"):
        try:
            d = datetime.strptime(s.split(" ")[0], fmt)
            return d.strftime("%Y-%m-%d"), str(d.year)
        except ValueError:
            continue
    m = re.search(r"(20\d{2})", s)
    return ("", m.group(1)) if m else ("", "")


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    out = []
    for r in reader:
        amt = _num(r.get("Payment Gross Amount") or r.get("Donation Amount"))
        if amt <= 0:
            continue
        first = _s(r.get("Donor First Name"))
        last = _s(r.get("Donor Last Name"))
        donor_name = (first + " " + last).strip()
        anon = donor_name.lower() == "anonymous" or not donor_name
        date_iso, year = _parse_date(r.get("Payment Date"))
        funding = _s(r.get("Payment Funding Source")).lower()  # employee / company
        out.append({
            "cg_id": _s(r.get("CyberGrants Donation ID")),
            "payment_number": _s(r.get("Payment Number")),
            "company": _s(r.get("Company Name")),
            "agent": _s(r.get("Pass-through Agent")),
            "program": _s(r.get("Program Name")),
            "donor_name": donor_name,
            "anonymous": anon,
            "email": _s(r.get("Donor Email Address")),
            "phone": _s(r.get("Donor Telephone")),
            "address": _s(r.get("Donor Address")),
            "city": _s(r.get("Donor City")),
            "state": _s(r.get("Donor State")) or _s(r.get("Donor Province")),
            "zip": _s(r.get("Donor ZIP/Postal Code")),
            "country": _s(r.get("Donor Country")),
            "amount": amt,
            "match": _num(r.get("Match Amount")),
            "fees": _num(r.get("Merchant Fee")) + _num(r.get("Processing Fee")),
            "net": _num(r.get("Payment Net Amount")) or max(0.0, amt - _num(r.get("Merchant Fee")) - _num(r.get("Processing Fee"))),
            "currency": _s(r.get("Payment Gross Amount (Currency Code)")) or "USD",
            "date": date_iso, "year": year,
            "funding": funding,
            "method": _s(r.get("Payment Method")),
            "designation": _s(r.get("Donation Designation")),
            "frequency": _s(r.get("Donation Frequency")),
        })
    return out


def import_csv(text: str, filename: str = "", skip_reconcile: bool = False) -> dict:
    parsed = parse_csv(text)
    src = f"csv:bonterra:{filename}" if filename else "csv:bonterra"
    src_tab = f"Bonterra {filename}"
    now = webdb.now_iso()
    from donations_ingest import persist_import
    anon_label = "Anonymous (AF USA)"
    # Latest payment_date in the file drives the period_end for reconciliation.
    period_end = max((r["date"] for r in parsed if r["date"]), default="")
    rows = []
    for i, r in enumerate(parsed, start=2):
        donor_name = r["donor_name"]
        is_anon = r["anonymous"]
        # Match leg vs employee leg — Bonterra emits one row per leg. Tag by funding
        # source so reports surface workplace-match totals separately from individual
        # donations.
        if r["funding"] == "company":
            tag = "Workplace-Match"
            # Match leg credits the employee (they triggered it); the company is
            # preserved in `company` so reports can break out matches by employer.
            acct_name = anon_label if is_anon else (donor_name or r["company"] or anon_label)
        else:
            tag = "Individual"
            acct_name = anon_label if is_anon else donor_name
        pay = r["payment_number"] or f"{i:05d}"
        cg  = r["cg_id"] or f"{i:05d}"
        rid = f"DON-BONTERRA-{cg}-{pay}"
        rows.append({
            "donation_id": rid, "platform": "Bonterra", "entity": "AF USA",
            "date": r["date"], "year": r["year"],
            "currency": r["currency"],
            "amount": r["amount"], "amount_usd": r["amount"] if r["currency"] == "USD" else 0.0,
            "donor_name": "" if is_anon else donor_name,
            "donor_email": r["email"], "donor_phone": r["phone"],
            "company": r["company"],
            "bank_ref": r["agent"] or "Bonterra",
            "payment_method": r["method"] or "Bonterra",
            "account_name": acct_name, "legal_entity": acct_name,
            "tag_type": tag,
            "match_amount": r["match"], "fees": r["fees"], "net_amount": r["net"],
            "source_link": "",
            "source_tab": src_tab, "source_row": i, "poc": "",
            "notes": " · ".join(x for x in (
                "cg=" + r["cg_id"] if r["cg_id"] else "",
                "pay=" + r["payment_number"] if r["payment_number"] else "",
                "program=" + r["program"] if r["program"] else "",
                "designation=" + r["designation"] if r["designation"] else "",
                "funding=" + r["funding"] if r["funding"] else "",
            ) if x),
            "ingested_at": now,
            "period_end": period_end, "source": src,
        })
    return persist_import(src, rows, skip_reconcile=skip_reconcile, rows_in_csv=len(parsed))


if __name__ == "__main__":
    import sys
    skip_recon = "--skip-reconcile" in sys.argv
    paths = [a for a in sys.argv[1:] if not a.startswith("--")]
    for p in paths:
        with open(p) as f:
            print(p, "→", import_csv(f.read(), os.path.basename(p), skip_reconcile=skip_recon))
