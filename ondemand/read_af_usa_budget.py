"""On-demand reader for the 'CY 2026 AF USA' donor/budget tab.

Read-only. Preserves the structure the former `import_af_usa.py` loader knew
(that write-loader was removed 2026-07):
the tab's header is the first row containing "Name of the Donor", and the
columns it consumed were —

  Name of the Donor, Grant, Name of the Program supported for FY26-27,
  FR POC, AS/VG/Both, Committed/Uncommitted, CY 2025, CY 2026,
  If uncommitted the likelihood of commitment/confirmation (High/Medium/Low)

Summary/footer rows (Total, Grand Total, Subtotal, Sum) are not donors. The old
loader minted USA-<slug> accounts/grants from these; this reader only *pulls*
them — what to do with the data is built on demand.

  python -m ondemand.read_af_usa_budget
  python -m ondemand.read_af_usa_budget --sheet <id> --tab "CY 2026 AF USA"
"""
from __future__ import annotations

import argparse
import os
import sys

from ondemand import _client

SHEET_ID = os.environ.get("AVANTI_BUDGET_SHEET_ID", "1W85KK9PS2uWpzHnGEoJEy7B9nAQlJeBXxelu5N_hyqA")
TAB = "CY 2026 AF USA"
SKIP = {"total", "grand total", "subtotal", "sum", ""}


def read_rows(ss, sheet_id: str, tab: str) -> list[dict]:
    """Header detected at the first row containing 'Name of the Donor'."""
    grid = ss.values().get(spreadsheetId=sheet_id, range=f"'{tab}'").execute().get("values", [])
    if not grid:
        return []
    hi = next((i for i, r in enumerate(grid) if "Name of the Donor" in r), 0)
    hdr = grid[hi]
    rows = [{hdr[i]: (r[i] if i < len(r) else "") for i in range(len(hdr))} for r in grid[hi + 1:]]
    return [r for r in rows if str(r.get("Name of the Donor", "")).strip().lower() not in SKIP]


def main() -> int:
    ap = argparse.ArgumentParser(description="Read the AF USA budget tab (read-only).")
    ap.add_argument("--sheet", default=SHEET_ID)
    ap.add_argument("--tab", default=TAB)
    args = ap.parse_args()
    ss = _client.spreadsheets()
    rows = read_rows(ss, args.sheet, args.tab)
    print(f"AF USA budget '{args.tab}': {len(rows)} donor row(s)")
    _client.dump("af_usa_budget", rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
