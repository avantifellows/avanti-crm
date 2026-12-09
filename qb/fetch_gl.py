#!/usr/bin/env python3
"""Download the authoritative full-year GL xlsx files from Google Drive.

Uses service_account.json (same SA as the rest of the pipeline).
Downloads to qb/gl/ — gitignored, reproducible on any machine.

Usage:
    python3 qb/fetch_gl.py
"""
import os, io
from pathlib import Path
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

SA_FILE  = "service_account.json"
OUT_DIR  = Path("qb/gl")
OUT_DIR.mkdir(parents=True, exist_ok=True)

# GL file IDs from Drive — use the latest/most-complete file per year.
# 2023 has no Q4 GL; use Q1+Q2+Q3 (gl_to_je dedupes overlapping legs).
# 2024 has two full-year files; use the later one (2025-01-02 final).
GL_FILES = [
    ("2021_gl.xlsx",    "1nqz4lXSE_TKC4Yw134AVcdVAtsEhgjo0"),  # 2021 full-year
    ("2022_gl.xlsx",    "1tm5DchI1DDErhxPOkDrCGsQcCLhE7fXp"),  # 2022 Q4 final (2022-12-31)
    ("2023_q1_gl.xlsx", "1flVca2b5SiV3IITduQVJjq7le9LZdbny"),  # 2023 Q1 (Jan-Mar)
    ("2023_q2_gl.xlsx", "1vSyGktzLlTT-t7r2fJucsgIvTZdRqWN6"),  # 2023 Q2 (Jan-Jun)
    ("2023_q3_gl.xlsx", "12A_yP_SLdTaVZIZfkhU8h6L6LNIEhfDN"),  # 2023 Q3 (Jan-Sep)
    ("2023_q4_gl.xlsx", "1RpGTqLF5Jihn3ATAVvt7KMpsoYdAy42s"),  # 2023 Q4 final (2023-12-31)
    ("2024_gl.xlsx",    "1dZa_eeiv7WmdhFCF59gJahjveelLm9dV"),  # 2024 full-year final (2025-01-02)
    ("2025_gl.xlsx",    "1RhrfFBhEhga2g9i7aoBhlFh5AXgcFee5"),  # 2025 Q4 final (2025-12-31)
    ("2026Q1_gl.xlsx",  "1ZJHVf0QgeaWCO4M0jQNSrSOtx5XSrGLm"), # 2026 Q1 (Jan-Mar)
]

creds = service_account.Credentials.from_service_account_file(
    SA_FILE,
    scopes=["https://www.googleapis.com/auth/drive.readonly"]
)
svc = build("drive", "v3", credentials=creds)

for fname, file_id in GL_FILES:
    dest = OUT_DIR / fname
    if dest.exists():
        print(f"  skip  {fname} (already exists)")
        continue
    print(f"  fetch {fname} ...", end=" ", flush=True)
    req = svc.files().get_media(fileId=file_id, supportsAllDrives=True)
    buf = io.BytesIO()
    dl  = MediaIoBaseDownload(buf, req)
    done = False
    while not done:
        _, done = dl.next_chunk()
    dest.write_bytes(buf.getvalue())
    print(f"{dest.stat().st_size:,} bytes")

print(f"\nAll GL files in {OUT_DIR}/")
print("Run qbo_je.py with --gl for each year to post expense JEs.")
