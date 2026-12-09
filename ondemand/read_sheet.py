"""Generic on-demand reader: pull a whole spreadsheet (or one tab) and dump it.

Covers the two sheets the old pipeline used to write:

  CRM master      AVANTI_CRM_SHEET_ID        tabs: Accounts, Contacts, Grants,
                  (default 1Kd5stK…8cDA)      Activity, Research, Todos,
                                              TodoActions, Instructions,
                                              Donor_Profile, Contact_Profile
  Dashboard       AVANTI_DASHBOARD_SHEET_ID  tabs: Account Brief, Accounts,
                                              Contacts, Grants, Matched Emails,
                                              Reminders, Open Questions

Read-only. Run by hand:

  python -m ondemand.read_sheet                       # CRM sheet, every tab
  python -m ondemand.read_sheet --dashboard           # dashboard sheet, every tab
  python -m ondemand.read_sheet --sheet <id>          # any sheet, every tab
  python -m ondemand.read_sheet --sheet <id> --tab Accounts
"""
from __future__ import annotations

import argparse
import os
import re
import sys

from ondemand import _client

CRM_SHEET_ID = os.environ.get("AVANTI_CRM_SHEET_ID", "1Kd5stKSvvSjQzjG9wZ1udc7ytUE2GnWpH-c5Zku8cDA")


def main() -> int:
    ap = argparse.ArgumentParser(description="Read a Google Sheet and dump its tabs (read-only).")
    ap.add_argument("--sheet", help="spreadsheet id (default: the CRM master sheet)")
    ap.add_argument("--dashboard", action="store_true",
                    help="use AVANTI_DASHBOARD_SHEET_ID instead of the CRM sheet")
    ap.add_argument("--tab", help="read only this tab (default: every tab)")
    args = ap.parse_args()

    sheet_id = args.sheet or (os.environ.get("AVANTI_DASHBOARD_SHEET_ID") if args.dashboard else CRM_SHEET_ID)
    if not sheet_id:
        sys.exit("no sheet id (set --sheet, or AVANTI_DASHBOARD_SHEET_ID for --dashboard)")

    ss = _client.spreadsheets()
    tabs = [args.tab] if args.tab else _client.list_tabs(ss, sheet_id)
    print(f"sheet {sheet_id}: {len(tabs)} tab(s)")
    for tab in tabs:
        rows = _client.read_tab(ss, sheet_id, tab)
        slug = re.sub(r"[^A-Za-z0-9]+", "_", tab).strip("_").lower()
        _client.dump(slug, rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
