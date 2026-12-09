#!/usr/bin/env python3
"""
All-donor file dump, aligned with the CRM. One xlsx workbook, ONE SHEET PER
CRM DONOR (account), plus an INDEX sheet.

Per file (row):
  File Name | Link | Donor | Orig folder | Grant | Grant source | Type | FY | FY source | Description

Reuses the single-donor pipeline (single_donor_dump.py) for FY inference, content
extraction and Gemini descriptions. Adds CRM-aligned grant matching:

Grant resolution (first hit wins):
  1. manifest grant, if already set        -> "manifest"
  2. exactly one CRM grant active in the file's FY for that donor -> "FY->sole active grant"
  3. >1 grant active in that FY             -> left ?NEEDS-GRANT?, note lists candidates
  4. donor has exactly one CRM grant total  -> that grant ("sole grant (donor has 1)")
  5. donor has no CRM grant                 -> "?NO-GRANT-IN-CRM?"
  6. otherwise                              -> left ?NEEDS-GRANT? with a note

Descriptions + Drive modifiedTime are cached in _all_desc_cache.json, so
re-runs cost nothing and the job is fully resumable. The workbook is saved
after every donor, so partial output is always readable.

Run from repo root:  ./venv/bin/python reorg/file-dumps/all_donors_dump.py
Flags: --no-desc  (skip Gemini descriptions; structure/FY/grant only, fast)
"""
import csv, os, re, sys, json, glob, sqlite3
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "reorg"))

import single_donor_dump as G          # svc, extract_text, describe, fy_from_name, fy_from_iso, R, L

NO_DESC = "--no-desc" in sys.argv
CACHE_PATH = os.path.join(HERE, "_all_desc_cache.json")
OLD_CACHE = os.path.join(HERE, "_desc_cache.json")
DB = os.path.join(REPO, "data", "local", "crm.sqlite")
COLS = ["File Name", "Link", "Donor", "Orig folder", "Grant", "Grant source",
        "Type", "FY", "FY source", "Description"]

# ---------------- CRM ----------------
def load_crm():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    accts = {r["account_id"]: r["account_name"] for r in c.execute("select account_id,account_name from accounts")}
    grants = [dict(r) for r in c.execute("select * from grants")]
    c.close()
    by_acct = defaultdict(list)          # account_name -> [grant dict]
    for g in grants:
        by_acct[g["account"]].append(g)
    return accts, by_acct

def grant_active_fys(g):
    """FYs the grant has a positive amount in (best available signal)."""
    out = []
    for k, v in g.items():
        m = re.match(r"fy(\d\d)_amount$", k)
        if m and v not in (None, "", 0, "0"):
            try:
                if float(str(v).replace(",", "")) > 0:
                    yy = int(m.group(1)); out.append(f"FY 20{yy:02d}-{(yy + 1) % 100:02d}")
            except ValueError:
                pass
    return out

def build_grant_index(grant_list):
    """-> (active_by_fy: {fy:[gid]}, all_gids:[gid])"""
    active = defaultdict(list); all_gids = []
    for g in grant_list:
        gid = g["grant_id"]; all_gids.append(gid)
        for fy in grant_active_fys(g):
            active[fy].append(gid)
    return active, all_gids

# Manifest folder id -> canonical CRM account id. The reorg walk sometimes split
# ONE CRM donor across multiple Drive folders (a stray second folder that is really the
# same account). Consolidate to the CRM account so Donor + Grant follow the CRM, not the
# folder layout. Names real donors, so it is org config: drive_dump_account_alias.
def _account_alias() -> dict:
    import org_config
    return dict(org_config.get("drive_dump_account_alias", {}))


ACCOUNT_ALIAS = _account_alias()
DONOR_LEVEL = "(donor-level)"

# Sub-type: the finer document class within a Type — the bracketed items in the
# DONOR-FOLDER-STANDARD (Financials → 80G/10BE/UC/FRL; Due Diligence → NDA/PAN/…).
# First matching rule wins; blank when nothing matches (human picks). Matched over
# the filename + Gemini description (already computed), so it's a cheap local pass.
_SUBTYPE_RULES = [
    ("80G",                     r"\b80\s*-?\s*g\b"),
    ("10BE",                    r"\b10\s*-?\s*be\b|form\s*10be"),
    ("Utilization Certificate", r"utili[sz]ation\s+cert|\bu\.?\s?c\.?\b|\buc\b(?!\w)"),
    ("FCRA / FRL",              r"\bfcra\b|\bfrl\b|foreign\s+contribution"),
    ("12A / 80G registration",  r"\b12\s*-?\s*a\b|registration\s+cert|certificate\s+of\s+registration"),
    ("Audited financials",      r"audit|balance\s+sheet|financial\s+statement|annual\s+account|income\s+&?\s*expend"),
    ("PAN",                     r"\bpan\b(?!\w)|permanent\s+account"),
    ("Bank details",            r"\bbank\b|rtgs|neft|cancell?ed\s+che(que|ck)|account\s+details"),
    ("NDA",                     r"\bnda\b|non[-\s]?disclosure|confidential(ity)?\s+agreement"),
    ("MoU",                     r"\bmou\b|memorandum\s+of\s+understanding"),
    ("Grant / sanction letter", r"sanction\s+letter|grant\s+letter|award\s+letter|donation\s+sanction"),
    ("Budget",                  r"\bbudget\b"),
    ("Proposal",                r"proposal|concept\s+note|\bloi\b|letter\s+of\s+intent"),
    ("Progress / impact report",r"progress\s+report|impact\s+report|program\s+update|quarterly|half[-\s]?yearly|annual\s+report"),
    ("Photos",                  r"\.jpe?g$|\.png$|photo|image"),
    ("Deck / presentation",     r"\.pptx?$|deck|presentation|slides"),
]

def classify_subtype(name, description, type_section):
    import re as _re
    hay = ((name or "") + " " + (description or "")).lower()
    for label, pat in _SUBTYPE_RULES:
        if _re.search(pat, hay):
            return label
    return ""

def match_grant(manifest_grant, fy, active_by_fy, all_gids):
    mg = (manifest_grant or "").strip()
    # A donor-root file: attach to the grant when it's unambiguous (sole grant, or a
    # single grant active that FY); otherwise keep it donor-level. Don't force a guess
    # on a multi-grant donor.
    if mg == DONOR_LEVEL:
        if len(all_gids) == 1:
            return all_gids[0], "sole grant (donor has 1)"
        cands = active_by_fy.get(fy, [])
        if len(cands) == 1:
            return cands[0], "FY->sole active grant"
        return DONOR_LEVEL, "manifest"
    if mg and mg != "?NEEDS-GRANT?":
        return mg, "manifest"
    cands = active_by_fy.get(fy, [])
    if len(cands) == 1:
        return cands[0], "FY->sole active grant"
    if len(cands) > 1:
        return "?NEEDS-GRANT?", "ambiguous: " + ", ".join(sorted(set(cands)))
    if len(all_gids) == 1:
        return all_gids[0], "sole grant (donor has 1)"
    if len(all_gids) == 0:
        return "?NO-GRANT-IN-CRM?", "donor has no CRM grant"
    return "?NEEDS-GRANT?", f"no grant active in {fy or '(no FY)'}"

# ---------------- cache ----------------
DB_PATH = os.path.join(HERE, "file_index.sqlite")

def load_cache():
    """Seed the in-memory cache so the heavy lift (Drive+Gemini) never repeats.
    Priority: durable sqlite file_cache -> JSON cache -> single-donor JSON. The DB is
    authoritative, so even if the JSON files are deleted, re-runs stay free."""
    cache = {}
    if os.path.exists(DB_PATH):                     # durable store wins
        import sqlite3
        con = sqlite3.connect(DB_PATH)
        try:
            for fid, desc, mtime in con.execute("SELECT file_id,description,mtime FROM file_cache"):
                cache[fid] = {"desc": desc, "mtime": mtime}
        except sqlite3.OperationalError:
            pass
        con.close()
    if os.path.exists(CACHE_PATH):
        for fid, v in json.load(open(CACHE_PATH)).items():
            if not isinstance(v, dict):
                v = {"desc": v, "mtime": None}
            cache.setdefault(fid, {}).update({k: val for k, val in v.items() if val is not None})
            cache[fid] = {"desc": v.get("desc", cache.get(fid, {}).get("desc")),
                          "mtime": v.get("mtime") or cache.get(fid, {}).get("mtime")}
    if not cache and os.path.exists(OLD_CACHE):      # first-ever run: seed from the single-donor cache
        for fid, desc in json.load(open(OLD_CACHE)).items():
            cache[fid] = {"desc": desc, "mtime": None}
    return cache

# ---------------- xlsx ----------------
def sanitize_sheet(name, used):
    s = re.sub(r'[\[\]:*?/\\]', '-', name).strip() or "sheet"
    s = s[:31]
    base = s; i = 2
    while s.lower() in used:
        suf = f"~{i}"; s = base[:31 - len(suf)] + suf; i += 1
    used.add(s.lower()); return s

def write_sheet(wb, sheet_name, rows):
    from openpyxl.styles import Font, Alignment
    ws = wb.create_sheet(title=sheet_name)
    ws.append(COLS)
    for c in ws[1]:
        c.font = Font(bold=True)
    for i, row in enumerate(rows, start=2):
        ws.append([row.get(c, "") if c != "Link" else "" for c in COLS])
        lc = ws.cell(row=i, column=COLS.index("Link") + 1)
        lc.hyperlink = row["Link"]; lc.value = "Open in Drive"
        lc.font = Font(color="0563C1", underline="single")
        ws.cell(row=i, column=COLS.index("Description") + 1).alignment = Alignment(wrap_text=True, vertical="top")
    widths = {"File Name": 44, "Link": 13, "Donor": 24, "Orig folder": 18, "Grant": 15,
              "Grant source": 30, "Type": 22, "FY": 12, "FY source": 13, "Description": 78}
    for col, w in widths.items():
        ws.column_dimensions[chr(65 + COLS.index(col))].width = w
    ws.freeze_panes = "A2"
    return ws

# ---------------- main ----------------
def main():
    accts, by_acct = load_crm()
    cache = load_cache()
    mdirs = sorted(os.path.basename(d) for d in glob.glob(os.path.join(REPO, "reorg", "manifests", "ACC-*")))

    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook(); wb.remove(wb.active)
    idx = wb.create_sheet("INDEX")
    idx.append(["Donor (CRM)", "Account ID", "Files", "CRM grants", "Needs review", "In CRM?"])
    for c in idx[1]:
        c.font = Font(bold=True)

    used_sheets = set(); processed = 0; total_files = 0
    xlsx_path = os.path.join(HERE, "AllDonors_files_dump.xlsx")
    cache_dirty = 0

    for acc_id in mdirs:
        donor = accts.get(acc_id) or acc_id.replace("ACC-", "")
        in_crm = acc_id in accts
        grant_list = by_acct.get(donor, [])
        active_by_fy, all_gids = build_grant_index(grant_list)
        rows = []
        with open(os.path.join(REPO, "reorg", "manifests", acc_id, "files.csv")) as f:
            for r in csv.DictReader(f):
                fid = r["src_id"]; name = r["name"]; mime = r["mime"]
                total_files += 1
                ce = cache.get(fid, {})
                # ---- FY ----
                fy = (r.get("year") or "").strip(); fy_src = "manifest" if fy else ""
                if not fy:
                    fy = G.fy_from_name(name)
                    if fy: fy_src = "filename"
                if not fy:
                    mtime = ce.get("mtime")
                    if mtime is None:
                        try:
                            mtime = G.svc().files().get(fileId=fid, fields="modifiedTime",
                                                        **G.R._W).execute(num_retries=3).get("modifiedTime", "")
                        except Exception:
                            mtime = ""
                        ce["mtime"] = mtime; cache[fid] = ce; cache_dirty += 1
                    fy = G.fy_from_iso(mtime)
                    if fy: fy_src = "modified-date"
                # ---- Description ----
                if NO_DESC:
                    desc = ce.get("desc", "(pending)")
                elif "desc" in ce:
                    desc = ce["desc"]
                else:
                    payload, kind = G.extract_text(fid, mime, name)
                    desc = G.describe(payload, kind, name)
                    ce["desc"] = desc; cache[fid] = ce; cache_dirty += 1
                if cache_dirty >= 20:
                    json.dump(cache, open(CACHE_PATH, "w"), ensure_ascii=False, indent=0); cache_dirty = 0
                # ---- Grant (CRM-aligned) ----
                grant, gsrc = match_grant(r.get("grant", ""), fy, active_by_fy, all_gids)
                rows.append({
                    "File Name": name, "Link": f"https://drive.google.com/file/d/{fid}/view",
                    "Donor": donor, "Orig folder": acc_id.replace("ACC-", ""),
                    "Grant": grant, "Grant source": gsrc, "Type": r.get("section", "") or "",
                    "FY": fy, "FY source": fy_src, "Description": desc,
                })
        write_sheet(wb, sanitize_sheet(donor, used_sheets), rows)
        needs = sum(1 for x in rows if x["Grant"] in ("?NEEDS-GRANT?", "?NO-GRANT-IN-CRM?"))
        idx.append([donor, acc_id, len(rows), ",".join(g["grant_id"] for g in grant_list) or "—",
                    needs, "yes" if in_crm else "NO"])
        wb.save(xlsx_path)                       # partial output after every donor
        json.dump(cache, open(CACHE_PATH, "w"), ensure_ascii=False, indent=0); cache_dirty = 0
        processed += 1
        print(f"[{processed}/{len(mdirs)}] {donor[:38]:38} files={len(rows):4} needs_review={needs:3} "
              f"grants={len(grant_list)}", flush=True)

    # order: INDEX first (already), donors alphabetical by title
    wb._sheets.sort(key=lambda s: (s.title != "INDEX", s.title.lower()))
    wb.save(xlsx_path)
    # persist the expensive outputs to the durable DB so re-runs are free
    try:
        import index_db
        index_db.build()
    except Exception as e:
        print(f"(warn) DB sync skipped: {type(e).__name__}: {e}")
    print(f"\nDONE {processed} donors, {total_files} files -> {xlsx_path}")

if __name__ == "__main__":
    main()
