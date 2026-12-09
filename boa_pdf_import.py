"""Bank of America PDF statement parser + importer.

Avanti Fellows USA used BoA from ~2010 through Feb 2017 before moving to
Chase. The team archived monthly eStmt PDFs in Dropbox; this module mines
the 'Deposits and other credits' section and inserts each credit as a
donations row with platform='BoA'.

Format (all 2013-2017 eStmt PDFs share this layout):

  Deposits and other credits
  Date Description Amount
  MM/DD/YY Description text first line                              123.45
   continuation line (no date) more description
  MM/DD/YY Next transaction ...                                   1,000.00
  Total deposits and other credits $X,XXX.XX

The 2012 Consolidated PDF uses a different older layout — treated as a
no-op for now (only ATM/cash deposits anyway, no external donors).
The 2017 Consolidated PDF is a CamScanner image scan with no extractable
text — skipped.

Manual tags are preserved across re-ingest using the same snapshot trick
as chase_pdf_import.
"""
from __future__ import annotations

import collections
import hashlib
import os
import re
from datetime import datetime
from typing import Iterable

import pdfplumber

import webdb


_DATE_RE = re.compile(r"^(\d{2}/\d{2}/\d{2})\s+(.+?)\s+([\d,]+\.\d{2})$")
_DEPOSIT_HDR = "Deposits and other credits"
_TOTAL_HDR = "Total deposits and other credits"
_PERIOD_RE = re.compile(
    r"for\s+([A-Z][a-z]+\s+\d{1,2},\s*\d{4})\s+to\s+([A-Z][a-z]+\s+\d{1,2},\s*\d{4})")

# Older 2013-03 to 2013-06 statements use a different layout:
#   "Deposits and Credits"
#   "Date Bank"
#   "Posted Amount ($) Description Reference"
#   "MM/DD AMOUNT DESCRIPTION REFERENCE_NUMBER"
#   continuation lines (no date+amount prefix)
#   "Withdrawals and Debits"  (ends section)
_OLD_DEPOSIT_HDR = "Deposits and Credits"
_OLD_END_MARKERS = ("Withdrawals and Debits", "Total Deposits and Credits")
# Date(MM/DD) at line start, amount with optional commas, then desc, then
# trailing reference number (digits, sometimes prefixed). We don't require
# the trailing ref because some lines wrap before it.
_OLD_DATE_RE = re.compile(
    r"^(\d{2}/\d{2})\s+([\d,]+\.\d{2})\s+(.+?)$")
_OLD_PERIOD_RE = re.compile(
    r"Statement\s+Period\s+(\d{2}/\d{2}/\d{2})\s+through\s+(\d{2}/\d{2}/\d{2})", re.I)


def _iso(date_mmddyy: str, period_end_year: int) -> str:
    """Convert MM/DD/YY → YYYY-MM-DD using the statement period's year.
    Edge case: a January statement may show 12/31/PY for trailing entries."""
    mm, dd, yy = date_mmddyy.split("/")
    y = 2000 + int(yy)
    # If statement ends in January but date is December → previous year
    return f"{y:04d}-{int(mm):02d}-{int(dd):02d}"


def _period_year(text: str) -> int | None:
    m = _PERIOD_RE.search(text)
    if not m:
        return None
    try:
        return datetime.strptime(m.group(2), "%B %d, %Y").year
    except Exception:
        return None


def _parse_deposit_section(text: str, year: int) -> list[dict]:
    """Extract (date_iso, description, amount) from a single page's
    'Deposits and other credits' block."""
    out: list[dict] = []
    start = text.find(_DEPOSIT_HDR)
    if start < 0:
        return out
    end = text.find(_TOTAL_HDR, start)
    if end < 0:
        end = len(text)
    block = text[start:end]
    lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
    # Skip header line 'Date Description Amount'
    cur: dict | None = None
    for ln in lines[1:]:  # skip 'Deposits and other credits' header
        if ln.startswith("Date ") or ln.startswith(_DEPOSIT_HDR):
            continue
        m = _DATE_RE.match(ln)
        if m:
            if cur:
                out.append(cur)
            date_str, desc, amt_str = m.groups()
            cur = {
                "date": _iso(date_str, year),
                "description": desc.strip(),
                "amount": float(amt_str.replace(",", "")),
            }
        elif cur:
            # continuation line — append to description
            cur["description"] = (cur["description"] + " " + ln.strip()).strip()
    if cur:
        out.append(cur)
    return out


def _parse_old_deposit_section(text: str, year: int) -> list[dict]:
    """Older (2013-03 to 2013-06) BoA layout: Date(MM/DD), Amount, Desc.
    Section starts at 'Deposits and Credits' and ends at 'Withdrawals and
    Debits' or 'Total Deposits and Credits'. Multi-line description handled
    via lines lacking the date+amount prefix being appended."""
    out: list[dict] = []
    start = text.find(_OLD_DEPOSIT_HDR)
    if start < 0:
        return out
    # Section end
    end = len(text)
    for marker in _OLD_END_MARKERS:
        i = text.find(marker, start + len(_OLD_DEPOSIT_HDR))
        if 0 < i < end:
            end = i
    block = text[start:end]
    lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
    cur: dict | None = None
    SKIP_PREFIXES = (
        "Deposits and Credits", "Date ", "Posted ", "Bank ", "Reference",
        "Amount", "Description")
    for ln in lines[1:]:  # skip header
        # Skip the multi-line column headers
        if any(ln.startswith(p) for p in SKIP_PREFIXES):
            continue
        m = _OLD_DATE_RE.match(ln)
        if m:
            if cur:
                out.append(cur)
            date_str, amt_str, rest = m.groups()
            mm, dd = date_str.split("/")
            # Strip trailing reference number from description (long digit run)
            desc = re.sub(r"\s+\d{12,}\s*$", "", rest).strip()
            cur = {
                "date": f"{year:04d}-{int(mm):02d}-{int(dd):02d}",
                "description": desc,
                "amount": float(amt_str.replace(",", "")),
            }
        elif cur:
            # Continuation line — strip trailing reference and append
            cont = re.sub(r"\s+\d{12,}\s*$", "", ln).strip()
            cur["description"] = (cur["description"] + " " + cont).strip()
    if cur:
        out.append(cur)
    return out


def _old_period_year(text: str) -> int | None:
    """Extract end-period year from old 'Statement Period MM/DD/YY through
    MM/DD/YY' format used in 2013-era statements."""
    m = _OLD_PERIOD_RE.search(text)
    if not m:
        return None
    try:
        _, _, yy = m.group(2).split("/")
        return 2000 + int(yy)
    except Exception:
        return None


def parse_pdf(path: str) -> list[dict]:
    """Return list of deposit dicts for one BoA monthly statement PDF.
    Handles both the standard 2013-07-onward layout ('Deposits and other
    credits') and the older 2013-03 to 2013-06 layout ('Deposits and
    Credits' with date/amount columns reversed)."""
    out: list[dict] = []
    with pdfplumber.open(path) as pdf:
        text_all = "\n".join((p.extract_text() or "") for p in pdf.pages)
        year = (_period_year(text_all) or _old_period_year(text_all) or
                int(re.search(r"(\d{4})", os.path.basename(path)).group(1)))
        is_old_fmt = (_DEPOSIT_HDR not in text_all
                      and _OLD_DEPOSIT_HDR in text_all)
        for page in pdf.pages:
            t = page.extract_text() or ""
            if is_old_fmt and _OLD_DEPOSIT_HDR in t:
                out.extend(_parse_old_deposit_section(t, year))
            elif _DEPOSIT_HDR in t:
                out.extend(_parse_deposit_section(t, year))
    return out


def _donation_id(date_iso: str, amount: float, idx: int) -> str:
    """Filename-independent id (idx disambiguates same date+amount lines within a
    statement) so a statement re-saved under a new name can't duplicate."""
    h = hashlib.sha1(f"{date_iso}:{amount}:{idx}".encode()).hexdigest()[:12]
    cents = int(round(amount * 100))
    return f"DON-BOAPDF-{date_iso.replace('-','')}-{cents:010d}-{idx:02d}-{h}"


# Service fees & internal transfers that aren't real donations.
_INTERNAL = (
    "REVERSAL",
    "TRANSFER AVANTI",
    "AVANTI FELLOWS USA:",
)


def _is_internal(desc: str) -> bool:
    d = desc.upper()
    return any(k in d for k in _INTERNAL)


def ingest_one(path: str) -> dict:
    """Parse one PDF, write rows to donations table preserving any manual
    tags from a previous ingest of the same source."""
    fname = os.path.basename(path)
    src = f"boa_pdf:{fname}"
    rows = parse_pdf(path)
    if not rows:
        return {"file": fname, "credits": 0, "inserted": 0, "preserved": 0}

    # Idempotent: only insert credits not already recorded for BoA (natural key =
    # date + amount, count-aware). No DELETE-by-source, so existing rows + their
    # tags are never touched and a statement re-saved under a different filename
    # can't duplicate.
    with webdb._conn() as c:
        have = collections.Counter()
        for _d, _a in c.execute(
                "SELECT date, amount FROM donations WHERE source LIKE 'boa%'"):
            have[(str(_d)[:10], round(float(_a or 0), 2))] += 1
        matched = collections.Counter()

        inserted = 0
        preserved = 0
        now = webdb.now_iso()
        for idx, r in enumerate(rows, 1):
            nk = (r["date"], round(r["amount"], 2))
            if matched[nk] < have[nk]:
                matched[nk] += 1
                continue                       # already recorded → skip (idempotent)
            did = _donation_id(r["date"], r["amount"], idx)
            tag_type = "Reconciliation" if _is_internal(r["description"]) else ""
            row_in = {
                "donation_id": did,
                "platform": "BoA",
                "date": r["date"],
                "year": r["date"][:4],
                "currency": "USD",
                "amount": r["amount"],
                "amount_usd": r["amount"],
                "bank_ref": r["description"][:200],
                "account_name": r["description"][:80],
                "donor_name": "",
                "account_id": "",
                "contact_id": "",
                "tag_type": tag_type,
                "source": src,
                "ingested_at": now,
            }
            # (No tag-restore: we never delete existing rows, so tags stay put;
            # only genuinely-new credits reach this insert path.)
            cols = list(row_in.keys())
            placeholders = ",".join("?" * len(cols))
            c.execute(
                f"INSERT INTO donations({','.join(cols)}) VALUES({placeholders})",
                [row_in[k] for k in cols])
            inserted += 1

    return {"file": fname, "credits": len(rows),
            "inserted": inserted, "preserved": preserved}


def ingest_dir(root: str) -> list[dict]:
    """Walk root for eStmt_*.pdf files, ingest each. Skips Consolidated PDFs
    (different format / scanned)."""
    out: list[dict] = []
    for dirpath, _, files in os.walk(root):
        for f in sorted(files):
            if not f.lower().endswith(".pdf"):
                continue
            if "consolidated" in f.lower():
                continue
            path = os.path.join(dirpath, f)
            try:
                res = ingest_one(path)
                out.append(res)
            except Exception as e:
                out.append({"file": f, "error": str(e)})
    return out


if __name__ == "__main__":
    import sys
    if len(sys.argv) < 2:
        print("usage: boa_pdf_import.py <pdf-or-dir>")
        sys.exit(1)
    target = sys.argv[1]
    if os.path.isdir(target):
        results = ingest_dir(target)
        total_credits = sum(r.get("credits", 0) for r in results)
        total_inserted = sum(r.get("inserted", 0) for r in results)
        total_preserved = sum(r.get("preserved", 0) for r in results)
        print(f"\n{len(results)} files processed")
        print(f"  total credits: {total_credits}")
        print(f"  inserted: {total_inserted}")
        print(f"  preserved manual tags: {total_preserved}")
        for r in results:
            if r.get("error"):
                print(f"  ERR {r['file']}: {r['error']}")
            elif r.get("credits"):
                print(f"  {r['file']}: {r['credits']} credits "
                      f"({r.get('preserved',0)} preserved)")
    else:
        print(ingest_one(target))
