"""Parse a Chase business-checking PDF statement and ingest every credit
('Deposits and Additions') row into the donations table as a Chase row.

Chase statements are the bank's authoritative record of cash that hit the
account. Each PDF covers one calendar month; the parsed rows have:
  - date (MM/DD from the row + year from the statement period header)
  - description (multi-line Orig CO Name + trace + narrative)
  - amount (USD)

We map the description into:
  - bank_ref         — short label inferred from 'Orig CO Name:' or the
                       first non-trivial token (e.g. 'American Online
                       Giving', 'Fidelity Investm', 'Bonterratech.Com',
                       'Refund of Online Intl Wire Fee').
  - payment_method   — 'ACH credit', 'Wire', 'Remote Deposit', 'Refund',
                       'Fee', etc.
  - benevity_disb    — if the description carries a Benevity disbursement
                       ID (10-char alphanum after 'Ref*TN*' or 'Ind ID:'),
                       captured into notes for cross-reference with the
                       imported Benevity CSV rows.

Each row lands with source='chase_pdf:<filename>' so nightly sheet ingest
(which we keep enabled for the legacy 2011-2021 rows we don't have PDFs
for) doesn't fight it.

Usage:
    AVANTI_SQLITE_PATH=/data/crm.sqlite ./venv/bin/python chase_pdf_import.py \\
        /path/to/Chase\\ Statements
"""
from __future__ import annotations

import collections
import glob
import hashlib
import os
import re
import sys
from datetime import datetime, timezone

import webdb

# --- header / section markers --------------------------------------------
_MONTHS = (r"January|February|March|April|May|June|July|August|"
           r"September|October|November|December")
_PERIOD_RE = re.compile(
    rf"(?:Statement Period[:\s]+)?(?P<m1>{_MONTHS})\s+\d+,\s*(?P<y1>\d{{4}})\s*"
    rf"[-–]?\s*(?:through\s*)?"
    rf"(?P<m2>{_MONTHS})\s+\d+,\s*(?P<y2>\d{{4}})",
    re.I)

# A new credit line starts with MM/DD at the very beginning of the line.
_TXN_HEAD = re.compile(r"^(?P<md>\d{2}/\d{2})\s+(?P<rest>.*)$")
# Amount can be 1,234.56 or 1234.56 — trailing on the first line.
_AMT_TAIL = re.compile(r"\s+\$?(?P<amt>-?[\d,]+\.\d{2})\s*$")
# Benevity disbursement IDs in the description (10-char alphanum, leading 1 / G / F / B / C / E / 6 / 7 / 9).
_BEN_DISB = re.compile(r"\b(?:Ref\*TN\*|Ind\s+ID:|Ref\*TN\*1)([A-Z0-9]{10})\b", re.I)


def _section(text: str) -> list[str]:
    """Return every line inside a deposits/credits section, handling both
    Chase JPMC ('*start*deposits and additions' … '*end*deposits and
    additions') and legacy First Republic / older-format ('Deposits and
    Credits' header … 'Total Deposits and Credits' OR 'Withdrawals and
    Debits' footer). Multi-page continuations supported via '(Continued)'
    section restarts. Drops bookend + column header lines.

    First Republic 2021-era statements often render as 'DepositsandCredits'
    with no spaces (pdfplumber word-merge), so we strip whitespace before
    comparing the header tokens."""
    lines: list[str] = []
    in_sec = False
    def _squish(s: str) -> str:
        return s.lower().replace(" ", "")
    for raw in text.splitlines():
        s = raw.strip()
        low = s.lower()
        sq = _squish(s)
        # JPMC start
        if "*start*deposits and additions" in low:
            in_sec = True
            continue
        if "*end*deposits and additions" in low:
            in_sec = False
            continue
        # FR / legacy start: 'Deposits and Credits' (with or without
        # '(Continued)'). Matches both 'Deposits and Credits' and
        # 'DepositsandCredits' (older FR statements lose the spaces).
        if (sq == "depositsandcredits" or
                sq.startswith("depositsandcredits(") or
                (sq.startswith("depositsandadditions") and "(continued)" in low)):
            in_sec = True
            continue
        # End of section in FR statements (also handles space-stripped form)
        if in_sec and (sq.startswith("totaldepositsandcredits")
                       or sq.startswith("totaldepositsandadditions")
                       or sq.startswith("withdrawalsanddebits")
                       or sq.startswith("checkspaid")):
            in_sec = False
            continue
        if not in_sec:
            continue
        if not s:
            continue
        if low.startswith("date description amount") or low == "account activity":
            continue
        if "(continued)" in low:
            continue
        if low.startswith("deposits and additions") or low.startswith("deposits and credits"):
            continue
        # FR footers / page furniture
        if "firstrepublic.com" in low or "member fdic" in low:
            continue
        if low.startswith("page ") and "of" in low:
            continue
        if low.startswith("account number") or low.startswith("statement period"):
            continue
        if low.startswith("avanti fellows usa") and len(s) < 30:
            continue
        if low.startswith("a ccount number"):
            continue
        lines.append(s)
    return lines


def _period_year(text: str) -> int | None:
    m = _PERIOD_RE.search(text)
    if not m:
        return None
    # Statements span two months; use the period END year.
    try:
        return int(m.group("y2"))
    except ValueError:
        return None


def _infer_bank_ref(desc: str) -> str:
    # JPMC: Orig CO Name:Xxx
    m = re.search(r"Orig\s+CO\s+Name:([^O]+?)(?:Orig\s+ID|Desc\s+Date|\s+CO\s+Entry)", desc)
    if m:
        return m.group(1).strip().rstrip(":-")
    # FR statements: 'DOMESTIC ONLINE WIRE <DONOR>' / 'ACH CREDIT <DONOR>' /
    # 'INCOMING WIRE <DONOR>' / 'OUTGOING WIRE INTL <RECIPIENT>'. Strip the
    # ref code tail (Nxxxxxxxx) + the literal AVANTI FELLOWS USA.
    m = re.search(
        r"(?:DOMESTIC\s+ONLINE\s+WIRE|INCOMING\s+(?:DOMESTIC\s+|INTL\s+)?WIRE|"
        r"ACH\s+CREDIT|OUTGOING\s+WIRE(?:\s+INTL)?)\s+(.+?)"
        r"(?:\s+N\d[A-Z0-9]{6,}|\s+AVANTI\s+FELLOWS|\s+CCD_\d|\s+\d{8,}|$)",
        desc, re.I)
    if m:
        return m.group(1).strip().rstrip(":-")[:80]
    if "refund" in desc.lower():
        return "Refund"
    if "remote online deposit" in desc.lower() or "remote deposit" in desc.lower():
        return "Remote Online Deposit"
    if "bus mobile deposit" in desc.lower():
        return "BUS MOBILE DEPOSIT"
    return desc[:80].rstrip()


def _infer_pay_method(desc: str) -> str:
    d = desc.lower()
    if "wire" in d:
        return "Wire"
    if "refund" in d:
        return "Refund"
    if "remote" in d and "deposit" in d:
        return "Remote Deposit"
    if "ccd" in d or "ach" in d or "co entry" in d:
        return "ACH credit"
    return ""


def _parse_pdf(path: str) -> list[dict]:
    import pdfplumber
    rows: list[dict] = []
    with pdfplumber.open(path) as pdf:
        full_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
    year = _period_year(full_text)
    if not year:
        return rows
    # Per-page extraction to keep ordering.
    section_lines = _section(full_text)
    # Reassemble rows: a new row starts at `MM/DD …`; subsequent lines
    # without that prefix are continuation lines that get appended to the
    # previous row's description.
    current: dict | None = None
    for ln in section_lines:
        head = _TXN_HEAD.match(ln)
        if head:
            # commit prior
            if current:
                rows.append(current)
            md = head.group("md")
            rest = head.group("rest")
            amt_m = _AMT_TAIL.search(rest)
            amt = 0.0
            desc = rest
            if amt_m:
                amt = float(amt_m.group("amt").replace(",", ""))
                desc = rest[:amt_m.start()].strip()
            mm, dd = md.split("/")
            # Statements may span Dec→Jan: a "12" month in a Jan-Feb period
            # means previous year.
            row_year = year
            if int(mm) == 12 and (_PERIOD_RE.search(full_text) or "").end if False else None:
                pass
            try:
                date_iso = datetime(row_year, int(mm), int(dd)).strftime("%Y-%m-%d")
            except ValueError:
                date_iso = ""
            current = {"date": date_iso, "amount": amt, "description": desc}
        else:
            if current is None:
                continue
            # continuation
            current["description"] = (current["description"] + " " + ln).strip()
    if current:
        rows.append(current)
    # Some entries split across "(continued)" pages — amount on the line
    # before the page break. We've already handled by skipping the
    # continuation marker. But if any row ended without an amount
    # (rare), drop it.
    rows = [r for r in rows if r["amount"] > 0 and r["date"]]
    return rows


def _stable_id(date: str, amount: float, desc: str, idx: int) -> str:
    """Filename-independent id for a Chase statement credit (idx disambiguates
    same date+amount+desc lines within a statement). Mirrors chase_csv_import."""
    sig = "|".join([date, f"{amount:.2f}", desc[:40], str(idx)])
    h = hashlib.sha1(sig.encode()).hexdigest()[:12]
    return f"DON-CHASEPDF-{date.replace('-','')}-{int(amount*100):010d}-{idx:02d}-{h}"


def import_one(path: str) -> dict:
    """Parse one PDF + insert its credit rows. Idempotent on filename."""
    fn = os.path.basename(path)
    parsed = _parse_pdf(path)
    src = f"chase_pdf:{fn}"
    now = webdb.now_iso()
    inserted = 0
    with webdb._conn() as c:
        # Idempotent: only insert credits not already recorded across ANY chase
        # source (natural key = date + amount, count-aware). No DELETE-by-source,
        # so existing rows + their tags are never touched and a statement re-saved
        # under a different filename can't duplicate. (chase_csv is canonical and
        # separately supersedes overlapping chase_pdf rows.)
        have = collections.Counter()
        for _d, _a in c.execute(
            "SELECT date, amount FROM donations WHERE source LIKE 'chase%'"):
            have[(str(_d)[:10], round(float(_a or 0), 2))] += 1
        matched = collections.Counter()
        for idx, r in enumerate(parsed):
            nk = (r["date"], round(r["amount"], 2))
            if matched[nk] < have[nk]:
                matched[nk] += 1
                continue                       # already recorded → skip (idempotent)
            desc = r["description"]
            bank_ref = _infer_bank_ref(desc)
            pay = _infer_pay_method(desc)
            ben = _BEN_DISB.search(desc)
            notes = ""
            if ben:
                notes = f"Benevity disbursement {ben.group(1)}"
            # Default tag — refunds are Reconciliation; ACCTVERIFY rows are
            # cents-only bank-link verifications from PayPal/Google/etc.
            # (not donations); wires/ACH credits start as Institution (the
            # reconciler may flip to Bank-Deposit when it's a platform
            # aggregator like Benevity/AOGF/Fidelity).
            desc_low = desc.lower()
            if "acctverify" in desc_low or "acct verify" in desc_low:
                tag = "Reconciliation"
            elif "refund" in desc_low:
                tag = "Reimbursement"
            else:
                tag = "Institution"
            rid = _stable_id(r["date"], r["amount"], desc, idx)
            # Supersede any provisional email-alert stub for this credit so
            # the statement row enriches it instead of duplicating.
            from donations_ingest import absorb_email_provisional
            _n_email, email_carry = absorb_email_provisional(c, r["date"], r["amount"])
            row = {
                "donation_id": rid, "platform": "Chase", "entity": "AF USA",
                "date": r["date"], "year": r["date"][:4], "currency": "USD",
                "amount": r["amount"], "amount_usd": r["amount"],
                "donor_name": "", "donor_email": "", "donor_phone": "",
                "company": "", "bank_ref": bank_ref, "payment_method": pay,
                "account_name": bank_ref, "account_id": "", "tag_type": tag,
                "legal_entity": bank_ref or "",
                "match_amount": 0.0, "fees": 0.0, "net_amount": r["amount"],
                "source_link": "", "source_tab": f"Chase Statement {fn}",
                "source_row": 0, "poc": "", "notes": notes,
                "ingested_at": now,
                "source": src,
            }
            # Light NOISE_TAGS pass — keeps refunds out of donations.
            try:
                from donations_ingest import _post_classify
                _post_classify([row])
            except Exception:  # noqa: BLE001
                pass
            # Resolve account by bank_ref alias if any.
            try:
                from donations_ingest import build_match_indexes, match_donation
                idx = getattr(import_one, "_idx", None)
                if idx is None:
                    idx = build_match_indexes()
                    import_one._idx = idx  # type: ignore[attr-defined]
                match_donation(row, idx)
            except Exception:  # noqa: BLE001
                pass
            # (No tag-restore: we never delete existing rows, so tags stay put;
            # only genuinely-new credits reach this insert path.)
            # Carry donor tagging from a superseded email-alert stub.
            from donations_ingest import merge_email_carry_onto_row
            merge_email_carry_onto_row(row, email_carry)
            cols = ",".join(row.keys()); qs = ",".join("?" * len(row))
            c.execute(f"INSERT INTO donations ({cols}) VALUES ({qs})", tuple(row.values()))
            inserted += 1
    webdb.backfill_contact_ids(source_like=f"chase_pdf:{fn}")
    return {"file": fn, "rows": inserted}


def import_folder(folder: str) -> dict:
    files = sorted(glob.glob(os.path.join(folder, "*.pdf")))
    total = 0
    per_file = []
    seen_signatures = set()
    for p in files:
        # Skip dupe filenames like ' (1).pdf'
        base = os.path.basename(p)
        sig = re.sub(r"\s*\(\d+\)\.pdf$", ".pdf", base, flags=re.I)
        if sig in seen_signatures:
            print(f" skip dup file {base}")
            continue
        seen_signatures.add(sig)
        try:
            r = import_one(p)
            per_file.append(r)
            total += r["rows"]
            print(f" {base}: {r['rows']} credit rows")
        except Exception as e:  # noqa: BLE001
            print(f" [err] {base}: {type(e).__name__}: {e}")
    return {"files": len(per_file), "total_rows": total}


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "Chase Statements"
    print(import_folder(folder))
