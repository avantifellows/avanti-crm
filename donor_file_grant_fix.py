#!/usr/bin/env python3
"""Assign a grant to donor files that have none, where the FY leaves only one candidate.

Generalises what worked for one donor: 104 of its 123 ungranted files were resolvable without
opening anything, because only one of its grants was funded in FY 2021-22. The reason they were
unmatched in the first place is that `reorg.route_grant` looks for a year in the FILENAME and
falls back to the Drive upload date — it never reads the folder's year — so a file called
"896.pdf" inside "Yr 2 (2021-22)/" never routed even though its period was obvious.

The rule here is deliberately narrow: assign only when exactly ONE of the donor's grants is
funded in that file's period. Two candidates means the folder or the content has to decide, and
that is a judgement this script does not make.

Period matching follows the books: AF India grants carry fyNN_amount for FY 20(NN-1)-NN, and AF
USA grants book on the CALENDAR year, where fyNN_amount is CY 20NN.

Never touches a row whose grant a human set (the shared per-field guard), and skips anything
under review. Logs `grant-fix`.

  ./venv/bin/python donor_file_grant_fix.py                 # dry run
  ./venv/bin/python donor_file_grant_fix.py --apply
"""
from __future__ import annotations

import argparse
import collections
import re
import sys

import webdb
import donor_file_classify as DFC

ACTION = "grant-fix"
_NO_GRANT = ("", "?NEEDS-GRANT?", "?NO-GRANT-IN-CRM?")


def _funded_years(g: dict) -> set[int]:
    """The two-digit years a grant actually carries money for."""
    out = set()
    for k, v in g.items():
        m = re.fullmatch(r"fy(\d\d)_amount", k or "")
        if not m:
            continue
        try:
            if float(re.sub(r"[^\d.\-]", "", str(v or "0")) or 0) > 0:
                out.add(int(m.group(1)))
        except ValueError:
            pass
    return out


def _period_year(fy: str) -> int | None:
    """"FY 2025-26" -> 26 (AF India labels an FY by its END year); "CY 2024" -> 24."""
    m = re.match(r"FY 20(\d\d)-(\d\d)$", (fy or "").strip())
    if m:
        return int(m.group(2))
    m = re.match(r"CY 20(\d\d)$", (fy or "").strip())
    return int(m.group(1)) if m else None


def plan(donor: str | None = None) -> tuple[list[dict], dict]:
    protected = DFC._decided_ids("grant_id")
    accounts = {a["account_id"]: (a.get("account_name") or "").strip()
                for a in webdb.rows("accounts")}
    by_account: dict = {}
    for g in webdb.rows("grants"):
        if str(g.get("archived") or "").strip():
            continue
        by_account.setdefault((g.get("account") or "").strip(), []).append(g)

    changes, why = [], collections.Counter()
    for r in webdb.rows("donor_files"):
        if donor and (r.get("donor") or "") != donor:
            continue
        if (r.get("grant_id") or "").strip() not in _NO_GRANT:
            why["already tied to a grant"] += 1
            continue
        fid = r["file_id"]
        if fid in protected or (r.get("review_status") or "").strip() not in ("", "Unreviewed"):
            why["a human set this file's grant"] += 1
            continue
        acct = accounts.get((r.get("acc_id") or "").strip(), "")
        grants = by_account.get(acct, [])
        if not grants:
            why["the donor has no grant in the CRM"] += 1
            continue
        yr = _period_year(r.get("fy") or "")
        if yr is None:
            why["no usable period on the file"] += 1
            continue
        hits = [g for g in grants if yr in _funded_years(g)]
        if len(hits) != 1:
            why["%d grants funded that period" % len(hits)] += 1
            continue
        changes.append({"file_id": fid, "name": r.get("name") or "", "donor": r.get("donor") or "",
                        "fy": r.get("fy") or "", "grant": hits[0].get("grant_id") or "",
                        "grant_name": hits[0].get("grant_name") or ""})
    return changes, dict(why)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--donor")
    ap.add_argument("--apply", action="store_true")
    import org_config   # acting user for the changelog: org config `cli_user`
    ap.add_argument("--user", default=org_config.get("cli_user", "cli") or "cli")
    a = ap.parse_args()

    webdb.ensure_schema()
    changes, why = plan(a.donor)
    print(f"assignable: {len(changes)}")
    print("skipped:")
    for k, v in sorted(why.items(), key=lambda kv: -kv[1]):
        print(f"   {v:>6}  {k}")
    print("\nby grant:")
    for (g, n), c in collections.Counter((x["grant"], x["grant_name"]) for x in changes).most_common(15):
        print(f"   {c:>5}  {g}  {n[:44]}")
    print("\nsample:")
    for x in changes[:12]:
        print(f"   {x['donor'][:22]:<24} {x['name'][:40]:<42} {x['fy']:<12} -> {x['grant']}")

    if not a.apply:
        print("\nDRY RUN — nothing written. Re-run with --apply.")
        return 0

    for x in changes:
        webdb.update_fields("donor_files", "file_id", x["file_id"],
                            {"grant_id": x["grant"], "grant_source": "FY→sole funded grant"})
        webdb.log("donor_files", x["file_id"], ACTION,
                  f"grant_id: (none) -> {x['grant']} (only grant funded in {x['fy']})", a.user)
    print(f"\nassigned {len(changes)} files")
    print(f"parquet snapshot refreshed ({webdb.export_donor_files_to_parquet(push=True)} rows)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
