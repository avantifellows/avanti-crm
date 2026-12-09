"""Import a Crowdrise donation report CSV. Crowdrise was the team's
peer-fundraiser platform around 2011-2013; the payment processor was
Network For Good. Each row = one individual donation through a project
page.

Columns we care about: Transaction Date, Transaction Reference ID,
Donation Amount, Total Fees, Net Donation, Donor First/Last/Email,
Project Name, Project Owner Name, Comment, Anonymous.

Each row lands as a Chase-platform Bank-Deposit-eligible donation
tagged source='csv:crowdrise:<filename>'. Donor name comes from First +
Last; anonymous (col Anonymous = 'Y' or Display Name = 'Anonymous')
routes to the Anonymous (AF USA) account.
"""
from __future__ import annotations

import csv
import io
import os
import re
from datetime import datetime, timezone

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
    for fmt in ("%m/%d/%y", "%m/%d/%Y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt)
            return d.strftime("%Y-%m-%d"), str(d.year)
        except ValueError:
            continue
    return "", ""


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    out = []
    for r in reader:
        amt = _num(r.get("Donation Amount"))
        if amt <= 0:
            continue
        date_iso, year = _parse_date(r.get("Transaction Date"))
        first = _s(r.get("Donor First Name"))
        last = _s(r.get("Donor Last Name"))
        donor_name = (first + " " + last).strip()
        display = _s(r.get("Display Name"))
        anon = _s(r.get("Anonymous")).upper() in ("Y", "YES", "TRUE", "1") \
               or display.lower() == "anonymous"
        out.append({
            "txn_id": _s(r.get("Transaction Reference ID")),
            "donor_name": donor_name,
            "display": display,
            "anonymous": anon,
            "email": _s(r.get("Donor Email")),
            "amount": amt,
            "fees": _num(r.get("Total Fees")),
            "net": _num(r.get("Net Donation")) or max(0.0, amt - _num(r.get("Total Fees"))),
            "date": date_iso, "year": year,
            "project": _s(r.get("Project Name")),
            "owner": _s(r.get("Project Owner Name")),
            "processor": _s(r.get("Payment Processor")) or "Network For Good",
            "comment": _s(r.get("Comment")),
            "event": _s(r.get("Event")),
        })
    return out


def import_csv(text: str, filename: str = "", skip_reconcile: bool = False) -> dict:
    parsed = parse_csv(text)
    src = f"csv:crowdrise:{filename}" if filename else "csv:crowdrise"
    src_tab = f"Crowdrise {filename}"
    now = webdb.now_iso()
    from donations_ingest import persist_import
    anon_label = "Anonymous (AF USA)"
    rows = []
    for i, r in enumerate(parsed, start=2):
        donor_name = r["donor_name"]
        is_anon = r["anonymous"] or not donor_name
        acct_name = anon_label if is_anon else donor_name
        rid = f"DON-CROWDRISE-{r['txn_id'] or f'{i:05d}'}"
        rows.append({
            "donation_id": rid, "platform": "Crowdrise", "entity": "AF USA",
            "date": r["date"], "year": r["year"],
            "currency": "USD", "amount": r["amount"], "amount_usd": r["amount"],
            "donor_name": "" if is_anon else donor_name,
            "donor_email": r["email"], "donor_phone": "",
            "company": "", "bank_ref": "Crowdrise",
            "payment_method": r["processor"],
            "account_name": acct_name, "legal_entity": acct_name,
            "tag_type": "Individual",
            "match_amount": 0.0, "fees": r["fees"], "net_amount": r["net"],
            "source_link": "",
            "source_tab": src_tab, "source_row": i, "poc": "",
            "notes": " · ".join(x for x in (r["comment"], "txn=" + r["txn_id"],
                                             ("event=" + r["event"]) if r["event"] else "",
                                             ("project=" + r["project"]) if r["project"] else "") if x),
            "ingested_at": now,
            "source": src,
        })
    return persist_import(src, rows, skip_reconcile=skip_reconcile, rows_in_csv=len(parsed))


if __name__ == "__main__":
    import sys
    with open(sys.argv[1]) as f:
        print(import_csv(f.read(), os.path.basename(sys.argv[1])))
