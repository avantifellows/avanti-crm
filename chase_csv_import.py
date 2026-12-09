"""Import a Chase activity CSV export → donations table.

Chase Online → 'Download account activity' produces a CSV with columns:
  Details, Posting Date, Description, Amount, Type, Balance, Check or Slip #

This importer covers the same content as chase_pdf_import.py but pulled
from the CSV download path (faster + no pdfplumber dependency, and
includes intra-month dates the periodic statement PDFs don't always
mirror). Credits only — debits are ignored.

Reuses the description-parsing helpers from chase_pdf_import so donor /
bank_ref extraction stays consistent across the two paths.

Each row lands as a Chase platform donation with
source='chase_csv:<filename>' so it survives nightly re-ingest. When a
CSV row would duplicate an existing chase_pdf row (same date + amount
+ description fingerprint), the PDF row is deleted in favor of the CSV
(the CSV's Type column is more reliable for classification).

Run:
  python chase_csv_import.py <chase_activity.csv>
"""
from __future__ import annotations

import collections
import csv
import hashlib
import io
import os
import re
import sys
from datetime import datetime

import webdb
from chase_pdf_import import _BEN_DISB


# CSV-side description cleaner. Chase activity CSV descriptions are
# all-caps with extra whitespace; the PDF helpers expect mixed case
# specific to the statement layout. This handles both.
_CO_NAME_RE = re.compile(
    r"ORIG\s+CO\s+NAME:\s*(.+?)(?:\s{2,}|\s+ORIG\s+ID|\s+CO\s+ENTRY\s+DESCR|\s+DESC\s+DATE)",
    re.I)
_CHIPS_HSBC_RE = re.compile(
    r"CHIPS\s+CREDIT\s+VIA:\s*HSBC[^/]+/\d+\s+B/O:\s*([A-Z][A-Z .,'-]+?)\s+(?:NEW\s+YORK|NY)",
    re.I)
_CHIPS_BO_RE = re.compile(
    r"(?:CHIPS|FEDWIRE)\s+CREDIT\s+VIA:.*?B/O:\s*(?:1/)?([^/]+?)(?:\s+3/|\s+REF:|\s+OGB|\s+ORG=)",
    re.I)
_BOOK_BO_RE = re.compile(
    r"BOOK\s+TRANSFER\s+CREDIT\s+B/O:\s*([^/]+?)(?:\s+REF:|\s+ORG=|\s+CH\s+|\s+NY|\s+US)",
    re.I)
_ZELLE_RE = re.compile(r"Zelle\s+payment\s+from\s+([A-Z][A-Z .'-]+?)\s+\w+\s*$",
                       re.I)
_RTP_RE = re.compile(r"FROM:\s*(?:BNF-)?([A-Z][A-Z .'-]+?)\s+(?:REF:|INFO:|IID:)",
                     re.I)


def _infer_bank_ref(desc: str) -> str:
    if not desc:
        return ""
    if m := _CO_NAME_RE.search(desc):
        return re.sub(r"\s+", " ", m.group(1)).strip(": -").title()
    if m := _CHIPS_HSBC_RE.search(desc):
        return re.sub(r"\s+", " ", m.group(1)).strip(": -").title()
    if m := _CHIPS_BO_RE.search(desc):
        return re.sub(r"\s+", " ", m.group(1)).strip(": -").title()
    if m := _BOOK_BO_RE.search(desc):
        return re.sub(r"\s+", " ", m.group(1)).strip(": -").title()
    if m := _ZELLE_RE.search(desc):
        return m.group(1).strip().title()
    if m := _RTP_RE.search(desc):
        return m.group(1).strip().title()
    low = desc.lower()
    if "refund" in low or "fee reversal" in low:
        return "Refund"
    if "remote online deposit" in low or "remote deposit" in low:
        return "Remote Online Deposit"
    if "telephone transfer" in low:
        return "Telephone Transfer (CD → checking)"
    if "credit return" in low:
        return "ACH Return"
    return desc[:80].rstrip()


def _infer_pay_method(desc: str) -> str:
    d = (desc or "").lower()
    if "fedwire" in d or "chips credit" in d or "book transfer" in d:
        return "Wire"
    if "refund" in d or "fee reversal" in d:
        return "Refund"
    if "remote" in d and "deposit" in d:
        return "Remote Deposit"
    if "zelle" in d:
        return "Zelle"
    if "real time payment" in d:
        return "Real-Time Payment"
    if "ccd" in d or "ach" in d or "co entry" in d:
        return "ACH credit"
    return ""


# Every credit row from Chase becomes a donation row so the DB mirrors
# the statement. Internal transfers (ACCT_XFER) and refunds get classified
# as noise tags so they don't count toward donor totals.
_KEEP_TYPES = {
    "ACH_CREDIT", "WIRE_INCOMING", "CHECK_DEPOSIT",
    "MISC_CREDIT", "QUICKPAY_CREDIT", "PARTNERFI_TO_CHASE",
    "DEPOSIT", "REFUND_TRANSACTION", "ACCT_XFER",
}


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
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%Y-%m-%d"):
        try:
            d = datetime.strptime(s, fmt)
            return d.strftime("%Y-%m-%d"), str(d.year)
        except ValueError:
            continue
    return "", ""


def parse_csv(text: str) -> list[dict]:
    reader = csv.DictReader(io.StringIO(text))
    out: list[dict] = []
    for r in reader:
        details = _s(r.get("Details")).upper()
        if details not in ("CREDIT", "DSLIP"):
            continue
        amt = _num(r.get("Amount"))
        if amt <= 0:
            continue
        ttype = _s(r.get("Type")).upper()
        if ttype not in _KEEP_TYPES:
            continue
        date_iso, year = _parse_date(r.get("Posting Date"))
        if not date_iso:
            continue
        desc = _s(r.get("Description"))
        out.append({
            "date": date_iso, "year": year,
            "amount": amt,
            "description": desc,
            "type": ttype,
            "check_no": _s(r.get("Check or Slip #")),
            "balance": _s(r.get("Balance")),
        })
    return out


def _stable_id(date: str, amount: float, balance: str, check_no: str, desc: str, idx: int) -> str:
    """Filename-independent id for a Chase transaction. The running Balance is
    unique per transaction on the account and identical across re-downloads, so
    including it makes the id stable regardless of which CSV file it came from
    (idx is only a fallback when Balance is blank). This is what stops a re-upload
    under a new filename from creating a duplicate."""
    bal = re.sub(r"[^\d.\-]", "", balance or "")
    sig = "|".join([date, f"{amount:.2f}", bal, (check_no or "").strip(),
                    desc[:40], "" if bal else str(idx)])
    h = hashlib.sha1(sig.encode()).hexdigest()[:12]
    return f"DON-CHASE-{date.replace('-','')}-{int(amount*100):010d}-{h}"


def _default_tag(desc: str, ttype: str) -> str:
    low = (desc or "").lower()
    if ttype == "ACCT_XFER" or "telephone transfer" in low:
        # Internal CD → checking movement of Avanti's own money. Preserved
        # in DB to mirror the statement but tagged as Reconciliation so it
        # never counts toward donor totals.
        return "Reconciliation"
    if ttype == "REFUND_TRANSACTION" or "refund" in low or "fee reversal" in low:
        return "Reimbursement"
    # PayPal account-verification deposits are cents-only test transactions
    # PayPal sends when you link a bank account — not donations.
    if "acctverify" in low or "acct verify" in low:
        return "Reconciliation"
    if ttype == "MISC_CREDIT" and ("credit return" in low or "real time payment" in low):
        # Returns of failed outgoing ACH payments aren't donations.
        if "credit return" in low:
            return "Reconciliation"
        # Real-time payments (Zelle/RTP from a named sender) are donations.
        return "Institution"
    if ttype in ("QUICKPAY_CREDIT", "PARTNERFI_TO_CHASE"):
        return "Institution"
    return "Institution"


def import_csv(text: str, filename: str = "") -> dict:
    rows = parse_csv(text)
    src = f"chase_csv:{filename}" if filename else "chase_csv"
    now = webdb.now_iso()
    inserted = 0
    deduped_pdf = 0
    with webdb._conn() as c:
        # Idempotent import: only insert transactions NOT already present. Build a
        # consumable multiset of the chase deposits already recorded (natural key =
        # date + amount) and skip any incoming row that matches one. NO DELETE-by-
        # source — existing rows and their donor tags are never touched, and a
        # re-upload under a different filename can't duplicate (the bug that double-
        # counted the ledger ~$2.75M in 2026-07; see dedup_chase_deposits.py).
        have = collections.Counter()
        for _d, _a in c.execute(
            "SELECT date, amount FROM donations WHERE source LIKE 'chase_csv%'"):
            have[(str(_d)[:10], round(float(_a or 0), 2))] += 1
        matched = collections.Counter()
        for idx, r in enumerate(rows):
            nk = (r["date"], round(r["amount"], 2))
            if matched[nk] < have[nk]:
                matched[nk] += 1
                continue                       # already recorded → skip (idempotent)
            desc = r["description"]
            bank_ref = _infer_bank_ref(desc)
            pay = _infer_pay_method(desc)
            ben_m = _BEN_DISB.search(desc) if _BEN_DISB else None
            notes_parts = []
            if ben_m:
                notes_parts.append(f"Benevity disbursement {ben_m.group(1)}")
            if r["type"]:
                notes_parts.append(f"type={r['type']}")
            if r["check_no"]:
                notes_parts.append(f"check={r['check_no']}")
            if r.get("balance"):
                notes_parts.append(f"bal={r['balance']}")
            tag = _default_tag(desc, r["type"])
            rid = _stable_id(r["date"], r["amount"], r.get("balance", ""),
                             r["check_no"], desc, idx)
            # Dedup vs existing chase_pdf rows for the same date + amount
            # + similar description (first 30 chars). The CSV is canonical
            # going forward; drop the PDF dup.
            desc_prefix = desc[:30]
            pdf_dups = c.execute(
                "SELECT donation_id FROM donations "
                "WHERE source LIKE 'chase_pdf:%' AND date = ? "
                "AND ABS(amount - ?) < 0.005 "
                "AND substr(COALESCE(notes,''),1,30) LIKE ? "
                "LIMIT 5",
                (r["date"], r["amount"], desc_prefix[:30] + "%")
            ).fetchall()
            # Notes field on chase_pdf rows is bespoke; match on a broader
            # signature: bank_ref overlaps. Fall back to plain date+amount.
            for (pdf_id,) in pdf_dups:
                c.execute("DELETE FROM donations WHERE donation_id=?", (pdf_id,))
                deduped_pdf += 1
            # Looser dedup: same date+amount, any chase_pdf row (since the
            # CSV is now canonical for this period).
            extra_dups = c.execute(
                "SELECT donation_id FROM donations "
                "WHERE source LIKE 'chase_pdf:%' AND date = ? "
                "AND ABS(amount - ?) < 0.005",
                (r["date"], r["amount"])
            ).fetchall()
            for (pdf_id,) in extra_dups:
                c.execute("DELETE FROM donations WHERE donation_id=?", (pdf_id,))
                deduped_pdf += 1
            # Supersede any provisional email-alert stub for this credit.
            from donations_ingest import absorb_email_provisional
            n_email, email_carry = absorb_email_provisional(c, r["date"], r["amount"])
            deduped_pdf += n_email
            row = {
                "donation_id": rid, "platform": "Chase", "entity": "AF USA",
                "date": r["date"], "year": r["year"], "currency": "USD",
                "amount": r["amount"], "amount_usd": r["amount"],
                "donor_name": "", "donor_email": "", "donor_phone": "",
                "company": "",
                "bank_ref": bank_ref,
                "payment_method": pay or r["type"],
                "account_name": bank_ref or "Chase Credit",
                "tag_type": tag,
                "legal_entity": "",
                "match_amount": 0.0, "fees": 0.0, "net_amount": r["amount"],
                "source_link": "",
                "source_tab": "Chase Activity CSV",
                "source_row": idx + 2, "poc": "",
                "notes": " · ".join(notes_parts),
                "ingested_at": now,
                "source": src,
            }
            # (No tag-restore needed: we never delete existing rows, so tags set
            # via the Tag UI / batch scripts stay on the rows that already carry
            # them — only genuinely-new transactions reach this insert path.)
            # Carry any donor tagging from a superseded email-alert stub onto
            # this richer canonical row (only fills fields it left blank).
            from donations_ingest import merge_email_carry_onto_row
            merge_email_carry_onto_row(row, email_carry)
            cols = ",".join(row.keys()); qs = ",".join("?" * len(row))
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(row.values()))
            inserted += 1
    # Re-classify noise donors via the shared post_classify pass so
    # YouTube/Stripe/Udhyam etc. land in Revenue/Pass-Through correctly.
    from donations_ingest import (_post_classify, build_match_indexes,
                                  match_donation, reconcile_bank_deposits)
    all_rows = webdb.rows("donations")
    n_noise = _post_classify(all_rows)
    idx_match = build_match_indexes()
    from constants import NOISE_TAG_SET as _NOISE   # the one owner; includes "Not a donation"
    for r in all_rows:
        if r.get("source") == src:
            match_donation(r, idx_match)
            # Noise rows (Reimbursement, Reconciliation, …) aren't donations
            # from anyone — drop any alias-derived account so they don't
            # inflate a donor's totals.
            if r.get("tag_type") in _NOISE:
                r["account_id"] = ""
    rec_stats = reconcile_bank_deposits(all_rows)
    with webdb._conn() as c:
        for r in all_rows:
            c.execute("UPDATE donations SET bank_deposit_id=?, tag_type=?, "
                      "account_id=? WHERE donation_id=?",
                      (r.get("bank_deposit_id"), r.get("tag_type"),
                       r.get("account_id"), r["donation_id"]))
    contacts_linked = webdb.backfill_contact_ids(source_like=src)
    # reconcile_bank_deposits re-matched Stripe children by date-greedy: restore the ledger
    # links (no-op offline), then book fees against them (stripe_api_import.settle_links).
    import stripe_api_import
    settled = stripe_api_import.settle_links()
    fee_adj, stripe_relink = settled["fee_adjustments"], settled["stripe_relink"]
    return {"rows_in_csv": len(rows), "rows_inserted": inserted,
            "pdf_rows_deduped": deduped_pdf,
            "source_tag": src, "reconciliation": rec_stats,
            "reclassified_noise": n_noise,
            "contacts_linked": contacts_linked,
            "fee_adjustments": fee_adj,
            "stripe_relink": stripe_relink,
            "watermark": webdb.import_watermark("chase_%")}


if __name__ == "__main__":
    paths = [a for a in sys.argv[1:] if not a.startswith("--")]
    for p in paths:
        with open(p) as f:
            print(p, "→", import_csv(f.read(), os.path.basename(p)))
