#!/usr/bin/env python3
"""
Single-donor file dump — one row per Drive file, with best-effort FY + a
content-derived Description so the FR POC can (re)classify.

For every file in reorg/manifests/<account_id>*/files.csv (the DUMP_DONORS accounts) we emit:
  File Name | Link | Donor | Grant | Type | FY | FY source | Description

FY resolution (in order, first hit wins):
  1. manifest `year`               -> source "manifest"
  2. year pattern in the filename  -> source "filename"   (e.g. "...-2023-24 55.pdf")
  3. Drive modifiedTime (last edit)-> source "modified-date"  (Indian FY, Apr-Mar)

Description: text is extracted per mime type (pdftotext / python-docx / pptx
XML / openpyxl / Drive export) and summarised by Gemini (Vertex) into one line.
Scanned PDFs and the lone image are read by Gemini directly (OCR/vision).

Descriptions are cached in _desc_cache.json so re-runs are cheap and resumable.

Run from repo root:  ./venv/bin/python reorg/file-dumps/single_donor_dump.py
"""
import csv, os, re, sys, json, subprocess, tempfile, zipfile, io, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "reorg"))

import importlib.util
_spec = importlib.util.spec_from_file_location("reorg", os.path.join(REPO, "reorg", "reorg.py"))
R = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(R)
import llm_utils as L

# The one donor this single-donor dump was written for: {account_id: CRM account name},
# passed in as JSON so the script names no donor. e.g.
#   DUMP_DONORS='{"ACC-EXAMPLE": "Example Trust"}' DUMP_SOLE_GRANT=EXF-ORG python single_donor_dump.py
DONORS = json.loads(os.environ.get("DUMP_DONORS", "{}"))
CACHE_PATH = os.path.join(HERE, "_desc_cache.json")

_svc = None
def svc():
    global _svc
    if _svc is None:
        _svc = R.drive()
    return _svc

# ---------------- FY inference ----------------
_FY_PATTERNS = [
    # 2023-2024
    (re.compile(r'(20\d{2})\s*[-/–]\s*20(\d{2})'), lambda m: f"FY {m.group(1)}-{m.group(2)}"),
    # 2023-24
    (re.compile(r'(20\d{2})\s*[-/–]\s*(\d{2})(?!\d)'), lambda m: f"FY {m.group(1)}-{m.group(2)}"),
    # 23-24  (not preceded/followed by another digit)
    (re.compile(r'(?<!\d)(\d{2})\s*[-/–]\s*(\d{2})(?!\d)'), lambda m: f"FY 20{m.group(1)}-{m.group(2)}"),
    # FY24 / FY2024 -> that fiscal year START is prev cal year
    (re.compile(r'FY\s*20(\d{2})(?!\d)', re.I), lambda m: f"FY 20{int(m.group(1))-1:02d}-{m.group(1)}"),
    (re.compile(r'FY\s*(\d{2})(?!\d)', re.I), lambda m: f"FY 20{int(m.group(1))-1:02d}-{m.group(1)}"),
]

def fy_from_name(name):
    for pat, fmt in _FY_PATTERNS:
        m = pat.search(name)
        if m:
            fy = fmt(m)
            # sanity: end must be start+1
            mm = re.match(r'FY (20\d{2})-(\d{2})', fy)
            if mm and (int(mm.group(1)) % 100 + 1) % 100 == int(mm.group(2)):
                return fy
    return ""

def fy_from_iso(iso):
    """Indian fiscal year (Apr 1 - Mar 31) from an ISO timestamp."""
    if not iso:
        return ""
    d = datetime.datetime.fromisoformat(iso.replace("Z", "+00:00"))
    y = d.year
    start = y if d.month >= 4 else y - 1
    return f"FY {start}-{(start + 1) % 100:02d}"

# ---------------- text extraction ----------------
GOOGLE = "application/vnd.google-apps."

def _download(fid):
    return svc().files().get_media(fileId=fid, **R._W).execute(num_retries=4)

def _export(fid, mime):
    # NB: files().export() does NOT accept supportsAllDrives (unlike get/get_media)
    return svc().files().export(fileId=fid, mimeType=mime).execute(num_retries=4)

def extract_text(fid, mime, name):
    """Return (text, needs_gemini_binary). text may be ''. """
    try:
        if mime == "application/pdf":
            data = _download(fid)
            with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as t:
                t.write(data); path = t.name
            try:
                try:
                    out = subprocess.run(["pdftotext", "-l", "3", "-q", path, "-"],
                                         capture_output=True, timeout=60).stdout.decode("utf-8", "ignore")
                except FileNotFoundError:
                    # pdftotext is a SYSTEM binary and it is not installed on the prod VM, so every
                    # PDF failed there with "FileNotFoundError: No such file or directory" — 115 of
                    # the 119 unreadable files. The error names the missing binary, not the missing
                    # PDF, which is why it read like a Drive problem for months. pdfminer is already
                    # in the venv, needs no apt package, and keeps this working anywhere.
                    from pdfminer.high_level import extract_text as _pdfminer
                    out = _pdfminer(path, maxpages=3) or ""
            finally:
                os.unlink(path)
            if len(out.strip()) < 40:
                return data, "pdf"     # scanned -> let Gemini OCR the bytes
            return out, None
        if mime.endswith("wordprocessingml.document"):
            import docx
            data = _download(fid)
            doc = docx.Document(io.BytesIO(data))
            parts = [p.text for p in doc.paragraphs if p.text.strip()]
            # TABLES TOO. Reading only paragraphs returned an EMPTY string for every
            # table-based document — and a Utilization Certificate IS a table, so 19 UCs
            # (one donor's whole set among them) stored "(no extractable text)" and were being
            # typed from their filename alone. An empty extract is not an error, so nothing
            # complained; the file simply had no description.
            for t in doc.tables:
                for row in t.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        parts.append(" | ".join(dict.fromkeys(cells)))   # dedupe merged cells
            return "\n".join(parts), None
        if mime.endswith("presentationml.presentation"):
            data = _download(fid)
            txt = []
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in sorted(x for x in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", x)):
                    xml = z.read(n).decode("utf-8", "ignore")
                    txt += re.findall(r"<a:t>([^<]*)</a:t>", xml)
            return " ".join(txt), None
        if mime.endswith("spreadsheetml.sheet"):
            import openpyxl
            data = _download(fid)
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            ws = wb.active
            rows = []
            for i, row in enumerate(ws.iter_rows(values_only=True)):
                if i >= 15: break
                rows.append(" | ".join("" if c is None else str(c) for c in row))
            return "\n".join(rows), None
        if mime == GOOGLE + "document":
            return _export(fid, "text/plain").decode("utf-8", "ignore"), None
        if mime == GOOGLE + "presentation":
            return _export(fid, "text/plain").decode("utf-8", "ignore"), None
        if mime == GOOGLE + "spreadsheet":
            return _export(fid, "text/csv").decode("utf-8", "ignore"), None
        if mime == GOOGLE + "shortcut":
            meta = svc().files().get(fileId=fid, fields="shortcutDetails", **R._W).execute(num_retries=3)
            tgt = (meta.get("shortcutDetails") or {}).get("targetId")
            tname = ""
            if tgt:
                try:
                    tname = svc().files().get(fileId=tgt, fields="name", **R._W).execute(num_retries=3)["name"]
                except Exception:
                    pass
            return f"__SHORTCUT__{tname}", None
        if mime.startswith("image/"):
            return _download(fid), "image"
    except Exception as e:
        return f"__ERR__{type(e).__name__}: {str(e)[:120]}", None
    return "", None

# ---------------- Gemini describe ----------------
SYS = ("You are cataloguing donor/grant files for Avanti Fellows (an Indian education "
       "nonprofit). In ONE sentence (<=200 chars), plainly say what this document IS and, "
       "if evident, which grant/period/purpose it concerns. No preamble, no markdown.")

def describe(text_or_bytes, kind, name):
    try:
        if kind == "pdf":       # scanned pdf bytes
            return L.gemini_read_pdf(text_or_bytes, SYS + f"\n\nFilename: {name}", max_tokens=120).strip()
        if kind == "image":
            from google.genai import types
            client = L._genai_client()
            r = client.models.generate_content(
                model=L.GEMINI_MODEL,
                contents=[types.Part.from_bytes(data=text_or_bytes, mime_type="image/jpeg"),
                          SYS + f"\n\nFilename: {name}"])
            return (r.text or "").strip()
        t = (text_or_bytes or "").strip()
        if t.startswith("__SHORTCUT__"):
            tgt = t[len("__SHORTCUT__"):].strip()
            return f"Shortcut/pointer to another Drive file{(' — ' + tgt) if tgt else ''}."
        if t.startswith("__ERR__"):
            return "(could not read file: " + t[len("__ERR__"):] + ")"
        if len(t) < 15:
            return "(no extractable text)"
        return L.gemini_complete(SYS, f"Filename: {name}\n\nContent:\n{t[:6000]}", max_tokens=120).strip()
    except Exception as e:
        return f"(describe failed: {type(e).__name__})"

# ---------------- main ----------------
def main():
    cache = {}
    if os.path.exists(CACHE_PATH):
        cache = json.load(open(CACHE_PATH))

    rows = []
    total = 0
    for acc, dname in DONORS.items():
        with open(os.path.join(REPO, "reorg", "manifests", acc, "files.csv")) as f:
            for r in csv.DictReader(f):
                total += 1
    done = 0
    for acc, dname in DONORS.items():
        with open(os.path.join(REPO, "reorg", "manifests", acc, "files.csv")) as f:
            for r in csv.DictReader(f):
                done += 1
                fid = r["src_id"]; name = r["name"]; mime = r["mime"]
                # ----- FY -----
                fy = (r.get("year") or "").strip()
                fy_src = "manifest" if fy else ""
                iso = ""
                if not fy:
                    fy = fy_from_name(name)
                    if fy: fy_src = "filename"
                if not fy:
                    try:
                        iso = svc().files().get(fileId=fid, fields="modifiedTime",
                                                **R._W).execute(num_retries=3).get("modifiedTime", "")
                    except Exception:
                        iso = ""
                    fy = fy_from_iso(iso)
                    if fy: fy_src = "modified-date"
                # ----- Description (cached) -----
                if fid in cache:
                    desc = cache[fid]
                else:
                    payload, kind = extract_text(fid, mime, name)
                    desc = describe(payload, kind, name)
                    cache[fid] = desc
                    json.dump(cache, open(CACHE_PATH, "w"), ensure_ascii=False, indent=0)
                    print(f"[{done}/{total}] {name[:50]:50}  {fy or '-':13} :: {desc[:70]}", flush=True)
                url = f"https://drive.google.com/file/d/{fid}/view"
                rows.append({
                    "File Name": name, "Link": url, "Donor": dname,
                    "Grant": r.get("grant", "") or "", "Type": r.get("section", "") or "",
                    "FY": fy, "FY source": fy_src, "Description": desc,
                })
    # ----- reclassify NEEDS-GRANT rows to the donor's sole active grant -----
    # When the CRM holds exactly ONE active grant for this donor, files the manifest could
    # not bucket (a stray second folder) belong to it — every FY resolves to that grant,
    # pre-grant years included, as agreed with the donor's FR owner for the first run.
    SOLE_GRANT = os.environ.get("DUMP_SOLE_GRANT", "")
    SOLE_DONOR = next(iter(DONORS.values()), "")
    reclassified = 0
    for r in rows:
        r["Orig folder"] = r["Donor"]
        r["Grant source"] = "manifest" if r["Grant"] not in ("?NEEDS-GRANT?", "") else ""
        if r["Grant"] in ("?NEEDS-GRANT?", ""):
            r["Grant"] = SOLE_GRANT
            r["Donor"] = SOLE_DONOR
            r["Grant source"] = f"FY->sole active grant ({SOLE_GRANT})"
            reclassified += 1
    print(f"reclassified {reclassified} NEEDS-GRANT rows -> {SOLE_GRANT}")

    # ----- CSV -----
    cols = ["File Name", "Link", "Donor", "Orig folder", "Grant", "Grant source",
            "Type", "FY", "FY source", "Description"]
    csv_path = os.path.join(HERE, "donor_files_dump.csv")
    with open(csv_path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(rows)
    # ----- XLSX -----
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    wb = Workbook(); ws = wb.active; ws.title = "Donor files"
    ws.append(cols)
    for c in ws[1]: c.font = Font(bold=True)
    for i, row in enumerate(rows, start=2):
        ws.append([row[c] if c != "Link" else "" for c in cols])
        link_cell = ws.cell(row=i, column=cols.index("Link") + 1)
        link_cell.hyperlink = row["Link"]; link_cell.value = "Open in Drive"
        link_cell.font = Font(color="0563C1", underline="single")
    widths = {"File Name": 46, "Link": 14, "Donor": 22, "Orig folder": 18,
              "Grant": 13, "Grant source": 34, "Type": 24, "FY": 12,
              "FY source": 13, "Description": 80}
    for col, w in widths.items():
        ws.column_dimensions[chr(65 + cols.index(col))].width = w
    ws.freeze_panes = "A2"
    for r_ in ws.iter_rows(min_row=2):
        r_[cols.index("Description")].alignment = Alignment(wrap_text=True, vertical="top")
    xlsx_path = os.path.join(HERE, "donor_files_dump.xlsx")
    wb.save(xlsx_path)
    print(f"\nwrote {len(rows)} rows -> {csv_path}\n              -> {xlsx_path}")

if __name__ == "__main__":
    main()
