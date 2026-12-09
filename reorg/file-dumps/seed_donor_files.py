#!/usr/bin/env python3
"""
Build the donor_files seed for the CRM from the durable file index.

Reads reorg/file-dumps/file_index.sqlite:file_index and writes a `donor_files.parquet`
snapshot into the app's datastore (data/tables/). On prod that parquet is pushed to
GCS and restored by webdb._seed_donor_files() when the table is empty (first deploy /
cold start). Locally, `--load` also inserts straight into the app DB so you can eyeball
the view without a full seed cycle.

  ./venv/bin/python reorg/file-dumps/seed_donor_files.py            # write parquet only
  ./venv/bin/python reorg/file-dumps/seed_donor_files.py --load     # + load into local crm.sqlite
  ./venv/bin/python reorg/file-dumps/seed_donor_files.py --push     # + push parquet to GCS
"""
import os, sys, sqlite3
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, REPO)
import datastore, webdb  # noqa: E402

SRC = os.path.join(HERE, "file_index.sqlite")

# mime → friendly file_type bucket (matches the donor_file_type managed list spirit;
# these are the FORMAT; the classification "Type" (Report/Proposal/…) is type_section).
def file_type_of(mime: str) -> str:
    m = (mime or "").lower()
    if "pdf" in m: return "PDF"
    if "wordprocessing" in m or m.endswith("document"): return "Doc"
    if "spreadsheet" in m or "sheet" in m: return "Sheet"
    if "presentation" in m: return "Slides"
    if m.startswith("image/"): return "Image"
    if "shortcut" in m: return "Shortcut"
    return "Other"

# Reorg section string -> clean donor_file_type value (the "Type" dropdown vocab).
# The reorg identified the document class (80G receipt, proposal, UC, …); surface it
# as the classification, not the mime format.
SECTION_MAP = {
    "1 · Proposal & Budget": "Proposal & Budget",
    "2 · Agreement & Grant Letters": "Agreement / Grant Letter",
    "3 · Reporting": "Report / Update",
    "4 · Receipts & 80G-10BE": "Receipt / 80G / 10BE",
    "Due Diligence": "Due Diligence",
    "Research": "Research",
    "Meetings": "Meeting Notes",
    "Events & Visits": "Meeting Notes",
    "Photos": "Photos",
    "Financials": "Financials",
    "MoUs & Grant letters": "Agreement / Grant Letter",
}

def classify_type(section: str) -> str:
    s = (section or "").strip()
    return SECTION_MAP.get(s, s or "Other")

COLS = ["file_id", "donor", "acc_id", "name", "mime", "file_type", "grant_id",
        "grant_source", "type_section", "sub_type", "fy", "fy_source", "description", "drive_url",
        "orig_path", "review_status", "tag", "notes", "updated_by", "updated_at"]

def build_df() -> pd.DataFrame:
    con = sqlite3.connect(SRC); con.row_factory = sqlite3.Row
    rows = []
    for r in con.execute("SELECT * FROM file_index"):
        rows.append({
            "file_id": r["file_id"], "donor": r["donor"], "acc_id": r["acc_id"],
            "name": r["name"], "mime": r["mime"], "file_type": file_type_of(r["mime"]),
            "grant_id": r["grant_id"], "grant_source": r["grant_source"],
            "type_section": classify_type(r["type"]),
            "sub_type": (r["sub_type"] if "sub_type" in r.keys() else "") or "",
            "fy": r["fy"], "fy_source": r["fy_source"],
            "description": r["description"], "drive_url": r["drive_url"],
            # PRE-reorg physical location — built in index_db (original folder name +
            # manifest relative path). Pass through.
            "orig_path": (r["orig_path"] if "orig_path" in r.keys() else "") or "",
            "review_status": "", "tag": "", "notes": "",
            "updated_by": "seed", "updated_at": webdb.now_iso(),
        })
    con.close()
    return pd.DataFrame(rows, columns=COLS).fillna("").astype(str)

def main():
    df = build_df()
    datastore.write(df, "donor_files")
    print(f"wrote {len(df)} rows -> {datastore.path('donor_files')}")
    if "--push" in sys.argv:
        import gcs_sync
        gcs_sync.push_file(datastore.path("donor_files"))
        print("pushed to GCS")
    if "--load" in sys.argv:
        # LOCAL dev convenience only (prod uses webdb._seed_donor_files, empty-only).
        # Idempotent: drop any pre-existing table so the PK-bearing DDL is recreated,
        # then insert exactly once. Never run --load against prod (it wipes edits).
        with webdb._conn() as c:
            c.execute("DROP TABLE IF EXISTS donor_files")
        webdb.ensure_schema()
        with webdb._conn() as c:
            df.to_sql("donor_files", c, if_exists="append", index=False)
            n1 = c.execute("SELECT COUNT(*) FROM donor_files").fetchone()[0]
        print(f"loaded {n1} rows into the local DB")

if __name__ == "__main__":
    main()
