"""Import a Fidelity Charitable grant CSV → donations table.

Fidelity Charitable emails grant statements as CSV (one or many grants
per file). The team currently maintains the equivalent data in the
'Fidelity Reports (already in statement credit)' sheet tab; this
importer is the off-sheet path so we can drop the sheet entirely once
the team stops updating it.

CSV header (standard Fidelity export):
  Recommended By, Grant Id, ACH Group Id, Effective Date, Grant Amount,
  Special Purpose, Giving Account Name, Addressee Name,
  Acknowledgement Address Line 1/2/3, Acknowledgement City/State/ZipCode/Country,
  Payable To, Primary Name, Secondary Name, Full Address

Mapping:
  donation_id   = "DON-FID-" + Grant Id
  platform/ent  = Fidelity / AF USA
  amount        = Grant Amount   (USD)
  date          = Effective Date
  donor_name    = Addressee Name (the DAF recommender — the actual human)
  legal_entity  = Giving Account Name (the DAF fund itself)
  bank_ref      = ACH Group Id   (groups grants that land in one Chase deposit)
  account_name  = donor_name
  source        = "csv:fidelity:<filename>"  → survives nightly re-ingest
  period_end    = Effective Date (drives Chase recon — first Fidelity
                  Investm deposit on/after this date)
  notes         = grant_id, ACH group, Special Purpose, Recommended By

Run:
  python fidelity_csv_import.py <csv> [<csv> ...]
"""
from __future__ import annotations

import csv
import io
import os
import re
import sys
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


def _fmt_location(city, state, zipc, country):
    parts = []
    city, state, zipc, country = _s(city), _s(state), _s(zipc), _s(country)
    if city: parts.append(city)
    tail = " ".join(p for p in (state, zipc) if p).strip()
    if tail:
        parts.append(tail) if not parts else parts.append(tail)
    out = ", ".join(parts) if len(parts) == 2 else " ".join(parts)
    if country and country.upper() not in ("US", "USA", "UNITED STATES"):
        out = (out + ", " + country) if out else country
    return out


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    out = []
    for r in reader:
        amt = _num(r.get("Grant Amount"))
        if amt <= 0:
            continue
        grant_id = _s(r.get("Grant Id"))
        if not grant_id:
            continue
        date_iso, year = _parse_date(r.get("Effective Date"))
        donor = _s(r.get("Addressee Name"))
        giving = _s(r.get("Giving Account Name"))
        ach = _s(r.get("ACH Group Id"))
        purpose = _s(r.get("Special Purpose"))
        recby = _s(r.get("Recommended By"))
        loc = _fmt_location(r.get("Acknowledgement City"),
                            r.get("Acknowledgement State"),
                            r.get("Acknowledgement ZipCode"),
                            r.get("Acknowledgement Country"))
        addr_lines = " ".join(_s(r.get(f"Acknowledgement Address Line {n}"))
                              for n in (1, 2, 3)).strip()
        out.append({
            "grant_id": grant_id,
            "ach_group_id": ach,
            "date": date_iso, "year": year,
            "amount": amt,
            "donor_name": donor, "giving_account": giving,
            "purpose": purpose, "recommended_by": recby,
            "address": addr_lines, "location": loc,
        })
    return out


ANON_LABEL = "Anonymous (AF USA)"


def build_row(r: dict, i: int, src: str, src_tab: str, now: str) -> dict:
    """One parsed grant (parse_csv) → a donations row. Shared by the upload path here and the
    mailbox path (fidelity_email_import), so a grant reads the same whichever way it arrived."""
    donor = r["donor_name"]
    is_anon = (not donor) or donor.lower() == "anonymous"
    acct = ANON_LABEL if is_anon else donor
    notes_parts = []
    if r["grant_id"]:       notes_parts.append("grant=" + r["grant_id"])
    if r["ach_group_id"]:   notes_parts.append("ach=" + r["ach_group_id"])
    if r["purpose"]:        notes_parts.append(r["purpose"])
    if r["recommended_by"]: notes_parts.append("via=" + r["recommended_by"])
    # The donor can withhold their name and still share the fund's. Say so on the gift: it sits
    # under the Anonymous account until someone who knows the fund tags it. Fund names repeat
    # between families, so it is never matched to a donor by itself.
    if is_anon and r["giving_account"] and r["giving_account"].lower() != "anonymous":
        notes_parts.append(f"Donor name withheld; fund: {r['giving_account']}")
    return {
        "donation_id": f"DON-FID-{r['grant_id']}", "platform": "Fidelity", "entity": "AF USA",
        "date": r["date"], "year": r["year"],
        "currency": "USD",
        "amount": r["amount"], "amount_usd": r["amount"],
        "donor_name": "" if is_anon else donor,
        "donor_email": "", "donor_phone": "",
        "company": "",
        # ACH Group Id lands in bank_ref so the reconciler can match
        # the Fidelity-aggregated Chase deposit via the same id.
        "bank_ref": r["ach_group_id"] or "Fidelity",
        "payment_method": "Fidelity DAF",
        "account_name": acct,
        "legal_entity": r["giving_account"] or acct,
        "tag_type": "Individual",
        "match_amount": 0.0, "fees": 0.0, "net_amount": r["amount"],
        "source_link": "",
        "source_tab": src_tab, "source_row": i, "poc": "",
        "notes": " · ".join(notes_parts),
        "ingested_at": now,
        "source": src,
        "period_end": r["date"],  # per-row so each grant matches
                                  # the next Fidelity Investm Chase
                                  # deposit on/after its grant date.
    }


def import_csv(text: str, filename: str = "", skip_reconcile: bool = False) -> dict:
    rows = parse_csv(text)
    src = f"csv:fidelity:{filename}" if filename else "csv:fidelity"
    src_tab = f"Fidelity {filename}" if filename else "Fidelity CSV"
    now = webdb.now_iso()
    from donations_ingest import (build_match_indexes, match_donation,
                                  reconcile_bank_deposits,
                                  dedup_sheet_row, merge_carry_onto_row,
                                  snapshot_manual_tags, restore_manual_tags)
    idx = build_match_indexes()
    inserted = 0
    deduped = 0
    period_end = max((r["date"] for r in rows if r["date"]), default="")
    with webdb._conn() as c:
        snap = snapshot_manual_tags(c, src)
        c.execute("DELETE FROM donations WHERE source = ?", (src,))
        for i, r in enumerate(rows, start=2):
            row = build_row(r, i, src, src_tab, now)
            rid, donor = row["donation_id"], r["donor_name"]
            # Drop any pre-existing sheet row for the same donation. Carry
            # over manual account_id / tag_type / notes onto the CSV row
            # so the team's hand-tagging survives.
            n_del, carry = dedup_sheet_row(c, "Fidelity",
                                           r["date"], r["amount"], donor)
            deduped += n_del
            merge_carry_onto_row(row, carry)
            match_donation(row, idx)
            restore_manual_tags(row, snap)
            # Cross-source dedup: if any row already exists with the same
            # donation_id (e.g. migrated legacy sheet row, or a different
            # csv:fidelity filename re-uploaded), drop it so the new CSV
            # row wins.
            c.execute("DELETE FROM donations WHERE donation_id=?", (rid,))
            cols = ",".join(row.keys()); qs = ",".join("?" * len(row))
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(row.values()))
            inserted += 1
    rec_stats = None
    if not skip_reconcile:
        all_rows = webdb.rows("donations")
        rec_stats = reconcile_bank_deposits(all_rows)
        with webdb._conn() as c:
            for r in all_rows:
                c.execute("UPDATE donations SET bank_deposit_id=?, tag_type=? "
                          "WHERE donation_id=?",
                          (r.get("bank_deposit_id"), r.get("tag_type"),
                           r["donation_id"]))
    contacts_linked = webdb.backfill_contact_ids(source_like=src)
    fee_adj = webdb.auto_fee_adjustments()
    return {"rows_in_csv": len(rows), "rows_inserted": inserted,
            "sheet_rows_deduped": deduped,
            "source_tag": src, "period_end": period_end,
            "reconciliation": rec_stats,
            "contacts_linked": contacts_linked,
            "fee_adjustments": fee_adj}


if __name__ == "__main__":
    skip = "--skip-reconcile" in sys.argv
    paths = [a for a in sys.argv[1:] if not a.startswith("--")]
    for p in paths:
        with open(p) as f:
            print(p, "→", import_csv(f.read(), os.path.basename(p),
                                      skip_reconcile=skip))
