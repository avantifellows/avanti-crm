#!/usr/bin/env python3
"""
Durable file-index DB so the heavy lift (Drive downloads + Gemini descriptions
+ modifiedTime lookups) is done ONCE and never repeated.

Two tables in reorg/file-dumps/file_index.sqlite:

  file_cache(file_id PK, description, mtime, updated_at)
      The EXPENSIVE, hard-to-recompute outputs. This is the canonical store
      the pipeline reads from — if present, no Drive/Gemini call is made.

  file_index(file_id PK, name, mime, acc_id, donor, grant, grant_source,
             type, fy, fy_source, description, drive_url, updated_at)
      Full denormalised row per file (donor/grant/FY all resolved against the
      CRM). Cheap to rebuild from manifests + CRM + file_cache. Handy for
      querying/exporting without touching Drive.

Usage:
  ./venv/bin/python reorg/file-dumps/index_db.py build     # (re)build both tables from cache+manifests+CRM
  ./venv/bin/python reorg/file-dumps/index_db.py stats     # row counts / coverage
  ./venv/bin/python reorg/file-dumps/index_db.py export FILE.xlsx   # dump file_index to xlsx (1 sheet/donor)

`build` is idempotent and makes ZERO network calls — it only reads whatever is
already cached. Run it anytime to snapshot current progress; run again after the
description pass finishes to capture the rest.
"""
import os, sys, csv, json, glob, sqlite3, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO); sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(REPO, "reorg"))

import single_donor_dump as G
import all_donors_dump as A          # reuse load_crm / build_grant_index / match_grant

DB_PATH = os.path.join(HERE, "file_index.sqlite")
CACHE_PATH = os.path.join(HERE, "_all_desc_cache.json")
OLD_CACHE = os.path.join(HERE, "_desc_cache.json")

SCHEMA = """
CREATE TABLE IF NOT EXISTS file_cache(
  file_id     TEXT PRIMARY KEY,
  description TEXT,
  mtime       TEXT,
  updated_at  TEXT
);
CREATE TABLE IF NOT EXISTS file_index(
  file_id      TEXT PRIMARY KEY,
  name         TEXT,
  mime         TEXT,
  acc_id       TEXT,
  donor        TEXT,
  grant_id     TEXT,
  grant_source TEXT,
  type         TEXT,
  sub_type     TEXT,
  fy           TEXT,
  fy_source    TEXT,
  description  TEXT,
  drive_url    TEXT,
  orig_path    TEXT,
  updated_at   TEXT
);
CREATE INDEX IF NOT EXISTS ix_fi_acc  ON file_index(acc_id);
CREATE INDEX IF NOT EXISTS ix_fi_grant ON file_index(grant_id);
"""

def _now():
    return datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")

def connect():
    c = sqlite3.connect(DB_PATH)
    c.executescript(SCHEMA)
    # lightweight migrations for pre-existing DBs
    cols = {r[1] for r in c.execute("PRAGMA table_info(file_index)")}
    for col in ("orig_path", "sub_type"):
        if col not in cols:
            c.execute(f"ALTER TABLE file_index ADD COLUMN {col} TEXT")
    c.commit()
    return c

def _load_json_cache():
    cache = {}
    if os.path.exists(CACHE_PATH):
        cache = json.load(open(CACHE_PATH))
    # normalise old flat {fid: "desc"} form
    for fid, v in list(cache.items()):
        if not isinstance(v, dict):
            cache[fid] = {"desc": v, "mtime": None}
    if os.path.exists(OLD_CACHE):
        for fid, desc in json.load(open(OLD_CACHE)).items():
            cache.setdefault(fid, {"desc": desc, "mtime": None})
    return cache

def build():
    accts, by_acct = A.load_crm()
    cache = _load_json_cache()
    con = connect(); cur = con.cursor()

    # 1) file_cache <- json cache (expensive outputs)
    n_cache = 0
    for fid, v in cache.items():
        cur.execute("INSERT INTO file_cache(file_id,description,mtime,updated_at) VALUES(?,?,?,?) "
                    "ON CONFLICT(file_id) DO UPDATE SET description=excluded.description, "
                    "mtime=COALESCE(excluded.mtime,file_cache.mtime), updated_at=excluded.updated_at",
                    (fid, v.get("desc"), v.get("mtime"), _now()))
        n_cache += 1

    # 2) file_index <- manifests + CRM + cache (cheap recompute, no network)
    n_idx = 0
    for path in sorted(glob.glob(os.path.join(REPO, "reorg", "manifests", "ACC-*", "files.csv"))):
        raw_acc = os.path.basename(os.path.dirname(path))
        acc_id = A.ACCOUNT_ALIAS.get(raw_acc, raw_acc)   # consolidate split folders → CRM account
        donor = accts.get(acc_id) or acc_id.replace("ACC-", "")            # CRM account (Donor col)
        raw_donor = accts.get(raw_acc) or raw_acc.replace("ACC-", "")      # original folder (for the path)
        active_by_fy, all_gids = A.build_grant_index(by_acct.get(donor, []))
        for r in csv.DictReader(open(path)):
            fid = r["src_id"]; name = r["name"]; ce = cache.get(fid, {})
            fy = (r.get("year") or "").strip(); fy_src = "manifest" if fy else ""
            if not fy:
                fy = G.fy_from_name(name);  fy_src = "filename" if fy else fy_src
            if not fy and ce.get("mtime"):
                fy = G.fy_from_iso(ce["mtime"]); fy_src = "modified-date" if fy else fy_src
            grant, gsrc = A.match_grant(r.get("grant", ""), fy, active_by_fy, all_gids)
            # pre-reorg physical location: original folder name + manifest relative path
            orig_path = "/" + raw_donor + (r.get("src_path", "") or "")
            sub_type = A.classify_subtype(name, ce.get("desc", ""), r.get("section", "") or "")
            cur.execute(
                "INSERT INTO file_index(file_id,name,mime,acc_id,donor,grant_id,grant_source,type,sub_type,fy,fy_source,description,drive_url,orig_path,updated_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(file_id) DO UPDATE SET "
                "name=excluded.name,mime=excluded.mime,acc_id=excluded.acc_id,donor=excluded.donor,"
                "grant_id=excluded.grant_id,grant_source=excluded.grant_source,type=excluded.type,"
                "sub_type=excluded.sub_type,fy=excluded.fy,fy_source=excluded.fy_source,description=excluded.description,"
                "drive_url=excluded.drive_url,orig_path=excluded.orig_path,updated_at=excluded.updated_at",
                (fid, name, r["mime"], acc_id, donor, grant, gsrc, r.get("section", "") or "",
                 sub_type, fy, fy_src, ce.get("desc", ""), f"https://drive.google.com/file/d/{fid}/view",
                 orig_path, _now()))
            n_idx += 1
    con.commit()
    print(f"file_cache upserted: {n_cache}  |  file_index upserted: {n_idx}  ->  {DB_PATH}")
    con.close()

def stats():
    con = connect()
    fc = con.execute("SELECT COUNT(*), COUNT(description), COUNT(mtime) FROM file_cache").fetchone()
    fi = con.execute("SELECT COUNT(*) FROM file_index").fetchone()[0]
    withdesc = con.execute("SELECT COUNT(*) FROM file_index WHERE description<>'' AND description NOT LIKE '(pending%'").fetchone()[0]
    needs = con.execute("SELECT COUNT(*) FROM file_index WHERE grant_id IN ('?NEEDS-GRANT?','?NO-GRANT-IN-CRM?')").fetchone()[0]
    print(f"file_cache rows={fc[0]}  desc={fc[1]}  mtime={fc[2]}")
    print(f"file_index rows={fi}  with_description={withdesc}  needs_review={needs}")
    con.close()

def export(out):
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    con = connect(); con.row_factory = sqlite3.Row
    COLS = ["File Name", "Link", "Donor", "Orig folder", "Original location", "Grant",
            "Grant source", "Type", "FY", "FY source", "Description"]
    wb = Workbook(); wb.remove(wb.active); used = set()
    donors = [r[0] for r in con.execute("SELECT DISTINCT donor FROM file_index ORDER BY LOWER(donor)")]
    for donor in donors:
        rows = con.execute("SELECT * FROM file_index WHERE donor=? ORDER BY name", (donor,)).fetchall()
        title = A.sanitize_sheet(donor, used)
        ws = wb.create_sheet(title=title); ws.append(COLS)
        for c in ws[1]: c.font = Font(bold=True)
        for i, r in enumerate(rows, start=2):
            ws.append([r["name"], "", r["donor"], r["acc_id"].replace("ACC-", ""),
                       r["orig_path"] if "orig_path" in r.keys() else "", r["grant_id"],
                       r["grant_source"], r["type"], r["fy"], r["fy_source"], r["description"]])
            lc = ws.cell(row=i, column=2); lc.hyperlink = r["drive_url"]; lc.value = "Open in Drive"
            lc.font = Font(color="0563C1", underline="single")
            ws.cell(row=i, column=11).alignment = Alignment(wrap_text=True, vertical="top")
        for col, w in zip("ABCDEFGHIJK", [44, 13, 24, 18, 40, 15, 30, 22, 12, 13, 78]):
            ws.column_dimensions[col].width = w
        ws.freeze_panes = "A2"
    wb.save(out); print(f"exported {len(donors)} donor sheets -> {out}")
    con.close()

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "build"
    if cmd == "build": build()
    elif cmd == "stats": stats()
    elif cmd == "export": export(sys.argv[2])
    else: print(__doc__)
