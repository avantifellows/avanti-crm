#!/usr/bin/env python3
"""Read each AF USA donor-receipt file in Drive, pull (date, donor, amount), and
propose a standardized filename `YYYY-MM-DD_<donor-slug>_<amount>.<ext>`.

Why: receipt filenames today are inconsistent (name variants, no amount, revisions),
so matching a bank donation to its receipt by filename alone is unreliable. Reading
the amount + donor out of the document body lets us match on donor+amount+year, and
renaming to a fixed standard makes every future match trivial.

Phase 1 (this script): DRY RUN — extract + propose, write qb/receipt_rename_plan.csv.
No Drive writes. Inspect the plan before any rename.

Usage:
  python3 qb/receipt_extract.py            # all files
  python3 qb/receipt_extract.py --limit 8  # quick test on first N
"""
import csv, io, re, sys
from pathlib import Path
from google.oauth2 import service_account
from googleapiclient.discovery import build

REPO = Path(__file__).resolve().parent.parent
SA = REPO / "service_account.json"
INV = REPO / "qb/receipts_inventory.csv"
OUT = REPO / "qb/receipt_rename_plan.csv"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
_S = dict(supportsAllDrives=True, includeItemsFromAllDrives=True)
YEAR_BUCKETS = {"2021", "2022", "2023", "2024", "2025", "2026"}

DATE_PATS = [
    re.compile(r"(\d{4})-(\d{2})-(\d{2})"),
    re.compile(r"(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})", re.I),
    re.compile(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2}),?\s+(\d{4})", re.I),
    re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})"),   # MM/DD/YYYY (receipt letter date)
]
MONTHS = {m: i for i, m in enumerate(
    ["january","february","march","april","may","june","july","august",
     "september","october","november","december"], 1)}
AMT = re.compile(r"\$\s*([\d,]+(?:\.\d{2})?)")


def drive():
    creds = service_account.Credentials.from_service_account_file(str(SA), scopes=SCOPES)
    return build("drive", "v3", credentials=creds)


def get_text(d, fid, mime):
    try:
        if "google-apps.document" in mime:
            data = d.files().export(fileId=fid, mimeType="text/plain").execute()
            return data.decode("utf-8", "ignore") if isinstance(data, bytes) else data
        data = d.files().get_media(fileId=fid, **{"supportsAllDrives": True}).execute()
        if "wordprocessingml" in mime or str(mime).endswith("docx"):
            # uploaded .docx — python-docx joins runs within a paragraph, so a
            # "$50,000" split across runs reassembles (raw xml would give "$ 5 0 ,0 0 0")
            import docx
            doc = docx.Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs]
            for t in doc.tables:
                for row in t.rows:
                    parts.extend(c.text for c in row.cells)
            return "\n".join(parts)
        # pdf (or anything else readable as pdf)
        import pdfplumber
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join(p.extract_text() or "" for p in pdf.pages)
    except Exception as e:
        return f"__ERR__ {e}"
    return ""


def parse_date(text, fallback_name):
    # body holds the full receipt date; the filename prefix is often year-only
    for src in (text, fallback_name):
        for p in DATE_PATS:
            m = p.search(src)
            if not m:
                continue
            g = m.groups()
            if p is DATE_PATS[0]:
                return f"{g[0]}-{g[1]}-{g[2]}"
            if p is DATE_PATS[1]:
                return f"{g[2]}-{MONTHS[g[1].lower()]:02d}-{int(g[0]):02d}"
            if p is DATE_PATS[2]:
                return f"{g[2]}-{MONTHS[g[0].lower()]:02d}-{int(g[1]):02d}"
            return f"{g[2]}-{int(g[0]):02d}-{int(g[1]):02d}"   # MM/DD/YYYY
    return ""


def parse_amount(text):
    vals = []
    for m in AMT.finditer(text):
        try:
            vals.append(float(m.group(1).replace(",", "")))
        except ValueError:
            pass
    return max(vals) if vals else 0.0   # receipt's headline gift = the largest $ figure


def main():
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])
    d = drive()
    rows = []
    with open(INV, newline="") as f:
        for r in csv.DictReader(f):
            if (r["year"] or "").strip() in YEAR_BUCKETS:
                rows.append(r)
    if limit:
        rows = rows[:limit]

    d2 = drive()
    out = []
    for r in rows:
        fid, name = r["file_id"], r["name"]
        meta = d2.files().get(fileId=fid, fields="mimeType", **{"supportsAllDrives": True}).execute()
        mime = meta["mimeType"]
        text = get_text(d2, fid, mime)
        err = text.startswith("__ERR__") if text else False
        date = parse_date("" if err else text, name)
        amt = 0.0 if err else parse_amount(text)
        ext = ".pdf" if mime == "application/pdf" else (".docx" if "document" in mime or name.endswith(".docx") else "")
        out.append({
            "old_name": name, "file_id": fid, "year": r["year"],
            "date": date, "amount": int(amt), "ext": ext,
            "note": text[:60].replace("\n", " ") if err else "",
        })
        print(f"{name[:50]:50s}  date={date or '?':10s}  amt=${int(amt):>9,}")

    with open(OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    print(f"\n{len(out)} rows -> {OUT}")


if __name__ == "__main__":
    main()
