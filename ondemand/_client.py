"""Read-only Google Sheets client shared by the on-demand readers.

Auth comes from the same service account the rest of the repo uses
(`GOOGLE_SERVICE_ACCOUNT_JSON` env, else `service_account.json`), but scoped
**read-only** — these tools can never write a cell. Lifted out of the pipeline
modules (notify/webdata/link_profiles/research_accounts) when Google Sheets was
removed from the nightly job.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
SA_PATH = "service_account.json"
DUMPS = Path(__file__).resolve().parent / "dumps"


def _credentials():
    from google.oauth2 import service_account
    info = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if info:
        return service_account.Credentials.from_service_account_info(json.loads(info), scopes=[SCOPE])
    if Path(SA_PATH).exists():
        return service_account.Credentials.from_service_account_file(SA_PATH, scopes=[SCOPE])
    import google.auth
    creds, _ = google.auth.default(scopes=[SCOPE])
    return creds


def spreadsheets():
    """Return a googleapiclient `spreadsheets()` resource (read-only scope)."""
    from googleapiclient.discovery import build
    return build("sheets", "v4", credentials=_credentials(), cache_discovery=False).spreadsheets()


def list_tabs(ss, sheet_id: str) -> list[str]:
    meta = ss.get(spreadsheetId=sheet_id, fields="sheets.properties.title").execute()
    return [s["properties"]["title"] for s in meta.get("sheets", [])]


def read_tab(ss, sheet_id: str, tab: str, a1: str = "A1:ZZ20000") -> list[dict]:
    """Read a tab as a list of {header: value} dicts (first row = header)."""
    grid = ss.values().get(spreadsheetId=sheet_id, range=f"'{tab}'!{a1}").execute().get("values", [])
    if not grid:
        return []
    hdr = grid[0]
    return [{hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr))} for r in grid[1:]]


def dump(name: str, rows: list[dict]) -> Path:
    """Write rows to ondemand/dumps/<name>.json for inspection. Returns the path."""
    DUMPS.mkdir(exist_ok=True)
    out = DUMPS / f"{name}.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    print(f"  → {out}  ({len(rows)} rows)")
    return out
