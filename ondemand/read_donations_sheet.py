"""On-demand reader for the legacy donations Google Sheet.

Read-only. This sheet's nightly ingest is fully retired — `donations_ingest.TABS`
is empty; CSV / API importers are the canonical sources now:

  Chase           → chase_csv_import.py / chase_pdf_import.py
  Benevity USA+IN → benevity_csv_import.py
  Fidelity        → fidelity_csv_import.py
  Razorpay        → razorpay_api_import.py
  Bonterra        → bonterra_csv_import.py / Give Freely / Crowdrise importers

The old tab names (one per platform) were: Chase, Benevity USA, Benevity India,
Razorpay, Fidelity. `chase_clue.py` still mines this sheet by hand; this reader
is the structured read-only pull.

  python -m ondemand.read_donations_sheet            # every tab → ondemand/dumps/
  python -m ondemand.read_donations_sheet --tab Chase
"""
from __future__ import annotations

import argparse
import os
import re
import sys

from ondemand import _client

# Same legacy donations spreadsheet donations_ingest.py / chase_clue.py point at.
SHEET_ID = os.environ.get("AVANTI_DONATIONS_SHEET_ID", "1yj-e1Pl1mvM5vhRNXfIgAuoSve5d9IrSI55ehWHzovU")


def main() -> int:
    ap = argparse.ArgumentParser(description="Read the legacy donations sheet (read-only).")
    ap.add_argument("--sheet", default=SHEET_ID)
    ap.add_argument("--tab", help="read only this tab (default: every tab)")
    args = ap.parse_args()

    ss = _client.spreadsheets()
    tabs = [args.tab] if args.tab else _client.list_tabs(ss, args.sheet)
    print(f"donations sheet {args.sheet}: {len(tabs)} tab(s)")
    for tab in tabs:
        rows = _client.read_tab(ss, args.sheet, tab, a1="A1:AC")
        slug = "donations_" + re.sub(r"[^A-Za-z0-9]+", "_", tab).strip("_").lower()
        _client.dump(slug, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
