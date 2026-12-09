"""One-off: de-duplicate chase_csv bank deposits duplicated across CSV re-imports.

Background: chase_csv_import keys its replace + tag-restore on
`source = 'chase_csv:<filename>'`. Re-uploading an overlapping period under a
DIFFERENT filename (e.g. Chase2194_Activity_20260630.CSV vs chase_activity.csv)
therefore inserts a second, untagged copy of every deposit instead of replacing —
double-counting the bank ledger (~$2.68M as of 2026-07). This script removes the
duplicates, keeping the copy that carries the donor tag.

Resolution rule (per (date, amount) group that spans >1 CSV file):
  - per-file counts must match (each file lists each real deposit once); if they
    disagree the group is flagged for REVIEW and left untouched.
  - keep R = per-file count rows, chosen: TAGGED first, then the chase_activity
    ("Copy A") copy — so no donor attribution is ever dropped, and where both
    copies are tagged to DIFFERENT donors (a conflict) the chase_activity copy
    wins (the human decision made 2026-07).
  - any child donation linked (bank_deposit_id) to a dropped parent is repointed
    to the kept row first, so nothing orphans.

Safety: dry-run by default (prints the plan, writes nothing). --apply backs up the
DB (VACUUM INTO) and writes a JSON of every deleted row + a changelog entry before
deleting, so it is reversible.

Run (on the VM):
  sudo AVANTI_SQLITE_PATH=/data/crm.sqlite /opt/avanti-crm/venv/bin/python dedup_chase_deposits.py
  sudo AVANTI_SQLITE_PATH=/data/crm.sqlite /opt/avanti-crm/venv/bin/python dedup_chase_deposits.py --apply
"""
from __future__ import annotations

import collections
import json
import os
import sys

PRIMARY_HINT = "chase_activity"   # the canonical "Copy A" file


def _file_of(source: str) -> str:
    s = source or ""
    return s.split("chase_csv:", 1)[1] if "chase_csv:" in s else s


def _amt(v) -> float:
    try:
        return round(float(str(v).replace(",", "").replace("$", "").strip() or 0), 2)
    except ValueError:
        return 0.0


def plan_dedup(rows: list[dict]):
    """Pure planner. rows need: donation_id, date, amount, source, account_id.
    Returns (drop, review, group_keep) where drop = rows to delete, review = list of
    (key, rows, why) left untouched, group_keep = {dropped_id: kept_id} for repointing."""
    groups = collections.defaultdict(list)
    for r in rows:
        groups[(str(r["date"])[:10], _amt(r["amount"]))].append(r)
    drop: list[dict] = []
    review: list[tuple] = []
    repoint: dict[str, str] = {}
    violations: list[dict] = []          # dropped tagged rows whose account isn't kept anywhere
    for key, g in groups.items():
        files = {_file_of(r["source"]) for r in g}
        if len(files) < 2:
            continue                                  # not a cross-file duplicate
        byfile = collections.defaultdict(list)
        for r in g:
            byfile[_file_of(r["source"])].append(r)
        counts = {f: len(v) for f, v in byfile.items()}
        if len(set(counts.values())) > 1:
            review.append((key, g, f"per-file count mismatch {counts}"))
            continue
        R = next(iter(counts.values()))
        tagged = [r for r in g if (r.get("account_id") or "")]
        distinct_acct = {r["account_id"] for r in tagged}
        primary = [f for f in files if PRIMARY_HINT in f]
        if len(distinct_acct) > 1:
            if not primary:
                review.append((key, g, "tagged to multiple accounts, no chase_activity copy"))
                continue
            kept = byfile[primary[0]][:R]             # conflict → keep Copy A
        else:
            # tagged first, then the chase_activity copy first
            kept = sorted(g, key=lambda r: ((r.get("account_id") or "") == "",
                                            PRIMARY_HINT not in _file_of(r["source"])))[:R]
        keptset = {id(x) for x in kept}
        kept_accts = {(r.get("account_id") or "") for r in kept}
        keep_id = kept[0]["donation_id"] if kept else None
        for r in g:
            if id(r) not in keptset:
                drop.append(r)
                if keep_id:
                    repoint[r["donation_id"]] = keep_id
                # attribution-loss guard: a tagged row is only safe to drop if its
                # account survives on a kept row (same-account dupe) OR the group was
                # a multi-account conflict resolved to Copy A (decided).
                acct = r.get("account_id") or ""
                if acct and acct not in kept_accts and len(distinct_acct) <= 1:
                    violations.append(r)
    return drop, review, repoint, violations


def run(apply: bool = False):
    import sqlite3
    db = os.environ.get("AVANTI_SQLITE_PATH", "data/local/crm.sqlite")
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT * FROM donations WHERE source LIKE 'chase_csv%'")]
    drop, review, repoint, violations = plan_dedup(rows)
    drop_sum = sum(_amt(r["amount"]) for r in drop)
    tot = sum(_amt(r["amount"]) for r in rows)
    dropped_tagged = [r for r in drop if (r.get("account_id") or "")]
    print(f"chase_csv rows: {len(rows)} (${tot:,.0f})  | to DROP: {len(drop)} (${drop_sum:,.0f})  "
          f"| REVIEW (untouched): {len(review)}")
    print(f"post-dedup chase_csv total would be: ${tot - drop_sum:,.0f}")
    print(f"dropped rows that are tagged: {len(dropped_tagged)} "
          f"(safe = same-account dupe or conflict Copy-B)")
    print(f"ATTRIBUTION-LOSS violations (MUST be 0): {len(violations)}")
    for r in violations:
        print(f"  !! {r['donation_id']} {r['date']} ${_amt(r['amount']):,.0f} acct={r.get('account_id')}")
    for key, g, why in review:
        print(f"  REVIEW {key[0]} ${key[1]:,.0f}: {why}")
    print("--- tagged rows being dropped (verify each account survives on a kept copy) ---")
    for r in sorted(dropped_tagged, key=lambda x: -_amt(x["amount"]))[:40]:
        print(f"  drop {r['date']} ${_amt(r['amount']):>10,.0f}  acct={r.get('account_id') or '(none)':22} "
              f"{_file_of(r['source'])[:18]} -> keep {repoint.get(r['donation_id'],'')[-8:]}")
    if not apply:
        print("\nDRY RUN — nothing changed. Re-run with --apply to execute.")
        return {"drop": len(drop), "review": len(review), "drop_sum": drop_sum,
                "violations": len(violations)}
    if violations:
        print("ABORT: attribution-loss violations present — not applying.")
        return {"error": "violations", "violations": len(violations)}

    import webdb
    # 1) backup the DB (full snapshot = the rollback path). VACUUM INTO refuses to
    # overwrite, so skip if a pristine backup from a prior (rolled-back) run exists.
    bkp = f"{db}.pre-dedup"
    if os.path.exists(bkp):
        print(f"backup already exists (pre-change) → {bkp}")
    else:
        try:
            con.execute(f"VACUUM INTO '{bkp}'")
            print(f"backup → {bkp}")
        except sqlite3.OperationalError as e:
            print(f"WARNING: VACUUM backup failed ({e}); aborting apply.")
            return {"error": "backup failed"}
    # 2) JSON of every row we delete (reversible)
    with open(f"{db}.dedup-deleted.json", "w") as f:
        json.dump(drop, f, default=str, indent=0)
    ids = [r["donation_id"] for r in drop]
    now = webdb.now_iso()
    with sqlite3.connect(db) as w:
        for did in ids:
            # repoint any child linked to this dropped parent onto the kept row
            w.execute("UPDATE donations SET bank_deposit_id=? WHERE bank_deposit_id=?",
                      (repoint.get(did), did))
        for r in drop:
            w.execute("INSERT INTO changelog(ts,table_name,row_id,action,detail,user) "
                      "VALUES(?, 'donations', ?, 'dedup-delete', ?, 'system-dedup')",
                      (now, r["donation_id"],
                       f"removed duplicate (source={r.get('source','')}, amount={r.get('amount')})"))
        w.executemany("DELETE FROM donations WHERE donation_id=?", [(i,) for i in ids])
    print(f"DELETED {len(ids)} duplicate rows. Backup: {db}.pre-dedup ; "
          f"deleted rows: {db}.dedup-deleted.json")
    return {"deleted": len(ids), "review": len(review), "drop_sum": drop_sum}


if __name__ == "__main__":
    run(apply="--apply" in sys.argv)
