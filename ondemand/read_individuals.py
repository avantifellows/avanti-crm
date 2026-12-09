"""On-demand reader for the individual-donor master list (master_contact_list).

Read-only. Preserves the structure the former `import_individuals.py` loader
knew (that write-loader was removed 2026-07). Columns it consumed —

  Full_Name, Primary_Email, Other_Emails, Job_Title, Organisation, LinkedIn,
  Partner Name, City / Region, State, Country, Legal_Entity (AF USA / AF India),
  Primary_Avanti_Contact, Priority (H/M/L), Total Donations Till Date,
  Notes, Next Steps, Asks, Action status, Events_Invited, Events_Attended

The old loader turned these into contacts/accounts/events; this reader only
*pulls* the rows — what to do with them is built on demand. Accepts a CSV too.

  python -m ondemand.read_individuals --sheet <id> [--tab master_contact_list]
  python -m ondemand.read_individuals --csv <path>
"""
from __future__ import annotations

import argparse
import csv
import sys

from ondemand import _client


def read_csv(path: str) -> list[dict]:
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def main() -> int:
    ap = argparse.ArgumentParser(description="Read the individuals master list (read-only).")
    ap.add_argument("--sheet", help="spreadsheet id")
    ap.add_argument("--tab", default="master_contact_list")
    ap.add_argument("--csv", help="read a CSV export instead of the live sheet")
    args = ap.parse_args()

    if args.csv:
        rows = read_csv(args.csv)
        print(f"individuals CSV {args.csv}: {len(rows)} row(s)")
    elif args.sheet:
        ss = _client.spreadsheets()
        rows = _client.read_tab(ss, args.sheet, args.tab)
        print(f"individuals '{args.tab}': {len(rows)} row(s)")
    else:
        sys.exit("usage: read_individuals.py --sheet <id> [--tab T] | --csv <path>")
    _client.dump("individuals", rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
