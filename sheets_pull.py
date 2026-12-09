"""Live pull of the FY26-27 cashflow + grant master from Google Sheets (the WIP tab),
so the finance build reads the team's live sheet instead of a hand-exported CSV.

Auth: the avanti service-account key from Secret Manager (GOOGLE_SERVICE_ACCOUNT_JSON,
set in the VM/pipeline env) or a local service_account.json — the sheet is shared with
that SA. The VM's *metadata* SA can't be used (its token lacks the Sheets scope).
Returns None when no key creds are present (local/offline) so callers fall back to the
checked-in CSV.
"""
from __future__ import annotations
import drive_config

import json
import os

import pandas as pd

SCOPE = "https://www.googleapis.com/auth/spreadsheets.readonly"
# "FY 26 & FY27 - India & US donor/proposal/budget info and Cashflow", WIP tab.
SHEET_ID = os.environ.get("AVANTI_CASHFLOW_SHEET_ID", drive_config.SHEETS["cashflow"])
WIP_TAB = os.environ.get("AVANTI_CASHFLOW_TAB", "FY 26-27 India WIP")
MAX_ROWS = 2000
MAX_COLS = "BV"  # 74 columns — the full WIP width


def _credentials():
    """A Sheets-scoped service-account credential, or None when no key is configured.
    Prefers GOOGLE_SERVICE_ACCOUNT_JSON (a JSON string secret), then service_account.json."""
    from google.oauth2 import service_account
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON")
    if raw:
        return service_account.Credentials.from_service_account_info(json.loads(raw), scopes=[SCOPE])
    if os.path.exists("service_account.json"):
        return service_account.Credentials.from_service_account_file("service_account.json", scopes=[SCOPE])
    return None


def _cell_value(cell: dict) -> str:
    """A cell's value: the file smart-chip URL(s) if it holds link chips (the team
    attaches proposal/budget/MoU docs as chips, whose URL `values.get` would drop),
    else the displayed text. Multiple chips are newline-joined; person/other chips
    (no richLinkProperties) fall through to the text."""
    uris = [cr.get("chip", {}).get("richLinkProperties", {}).get("uri")
            for cr in cell.get("chipRuns", [])]
    uris = [u for u in uris if u]
    return "\n".join(uris) if uris else str(cell.get("formattedValue", "") or "")


def fetch_tab(sheet_id: str, tab: str, max_cols: str = MAX_COLS,
              max_rows: int = MAX_ROWS) -> list[dict] | None:
    """Any tab of any spreadsheet as a list of {header: value} dicts, or None when no
    service-account creds are configured. Same grid read as fetch_grants_df (so smart
    chips resolve to Drive URLs); headers keep their raw text — a sheet header can be
    multi-line, and callers match on a prefix rather than guessing the line breaks."""
    creds = _credentials()
    if creds is None:
        return None
    from googleapiclient.discovery import build
    svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    res = svc.spreadsheets().get(
        spreadsheetId=sheet_id, ranges=[f"'{tab}'!A1:{max_cols}{max_rows}"], includeGridData=True,
        fields="sheets.data.rowData.values(formattedValue,chipRuns(chip(richLinkProperties/uri)))").execute()
    rowdata = res.get("sheets", [{}])[0].get("data", [{}])[0].get("rowData", [])
    grid = [[_cell_value(c) for c in (r.get("values") or [])] for r in rowdata]
    if not grid:
        return None
    hdr = [str(h) for h in grid[0]]
    return [{hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr))} for r in grid[1:]]


def fetch_grants_df(tab: str = WIP_TAB) -> pd.DataFrame | None:
    """The WIP grant/cashflow tab as a DataFrame (stripped headers, string cells), or
    None when no service-account creds are configured (offline) so callers fall back to
    the CSV. Reads grid data so file smart-chips resolve to their Drive URLs (plain
    `values.get` returns only the chip's display text). Entirely-blank rows are dropped."""
    creds = _credentials()
    if creds is None:
        return None
    from googleapiclient.discovery import build
    svc = build("sheets", "v4", credentials=creds, cache_discovery=False)
    rng = f"'{tab}'!A1:{MAX_COLS}{MAX_ROWS}"
    res = svc.spreadsheets().get(
        spreadsheetId=SHEET_ID, ranges=[rng], includeGridData=True,
        fields="sheets.data.rowData.values(formattedValue,chipRuns(chip(richLinkProperties/uri)))").execute()
    rowdata = res.get("sheets", [{}])[0].get("data", [{}])[0].get("rowData", [])
    grid = [[_cell_value(c) for c in (r.get("values") or [])] for r in rowdata]
    if not grid:
        return None
    hdr = [str(h).strip() for h in grid[0]]
    width = len(hdr)
    rows = [(r + [""] * width)[:width] for r in grid[1:]]
    rows = [r for r in rows if any(str(c).strip() for c in r)]
    df = pd.DataFrame(rows, columns=hdr)
    # Drop summary/spacer rows (the "Total" line, blank separators) — any row with no
    # grant identity at all. Real grants always carry a code/donor/name.
    idcols = [c for c in ("Grant Code", "Donor Code", "Grant Name") if c in df.columns]
    if idcols:
        keep = df[idcols].apply(lambda r: any(str(v).strip() for v in r), axis=1)
        df = df[keep].reset_index(drop=True)
    return df


if __name__ == "__main__":
    df = fetch_grants_df()
    if df is None:
        print("no service-account creds — cannot pull (set GOOGLE_SERVICE_ACCOUNT_JSON)")
    else:
        print(f"pulled {len(df)} rows x {len(df.columns)} cols from {WIP_TAB!r}")
        print("columns:", list(df.columns))
