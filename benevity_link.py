"""Benevity gifts → the Chase credit that actually paid them, by Benevity's own Bank Reference ID.

Benevity's Disbursement Report puts a `Bank Reference ID` on every gift, stored as
`<reference>-<YYYY.MM.DD bank date>` in donations.bank_ref. One statement can be paid in several
bank payments: statement 1VZEU0Q6H2 (period ending 10 Aug 2026) settled on 14 Aug, 25 Aug and
5 Sep. The date-greedy pass in donations_ingest.reconcile_bank_deposits hangs a whole statement on
the first Benevity credit after its period end, so it put $560 of gifts on the $39.49 credit of
14 Aug and left Bank Recon reading "Doesn't add up".

This pass groups gifts by that payment reference, sums them on net (gross less Benevity's fee —
the same basis the bank sees) and links the group to the one Benevity credit of that amount
landing on or just after the bank date. A group that finds no such credit is left for the
date-greedy pass, unchanged — so a legacy report without the column behaves exactly as before.
"""
from __future__ import annotations

import re
from datetime import date

from constants import PENDING_SOURCES

BENEVITY_PLATFORMS = ("Benevity-USA", "Benevity-India")
_REF = re.compile(r"^\s*(\S+?)-(\d{4})\.(\d{2})\.(\d{2})\s*$")


def bank_key(bank_ref: str) -> tuple[str, date] | None:
    """`09961341800000266-2026.08.14` → ("09961341800000266", date(2026, 8, 14)); else None."""
    m = _REF.match(bank_ref or "")
    if not m:
        return None
    try:
        return m.group(1), date(int(m.group(2)), int(m.group(3)), int(m.group(4)))
    except ValueError:
        return None


def _net(r: dict) -> float:
    n = float(r.get("net_amount") or 0)
    return n if n > 0 else float(r.get("amount") or 0)


def _d(s: str) -> date | None:
    try:
        return date.fromisoformat((s or "")[:10])
    except ValueError:
        return None


def link_by_bank_ref(rows: list[dict], chase_by_platform: dict, used: set) -> int:
    """Set bank_deposit_id on Benevity gifts whose payment can be named exactly. Claims each Chase
    credit at most once (`used`, shared with the passes that follow). Returns rows linked."""
    groups: dict[tuple[str, str, date], list[dict]] = {}
    for r in rows:
        p = r.get("platform")
        if (p not in BENEVITY_PLATFORMS or not (r.get("amount") or 0) > 0
                or (r.get("source") or "").startswith(PENDING_SOURCES)):
            continue
        k = bank_key(r.get("bank_ref") or "")
        if k:
            groups.setdefault((p, k[0], k[1]), []).append(r)
    linked = 0
    for (p, _ref, bank_day), grp in sorted(groups.items(), key=lambda kv: kv[0][2]):
        total = round(sum(_net(r) for r in grp), 2)
        # The credit lands on the bank date or a few business days after; amount to the cent.
        cands = [c for c in chase_by_platform.get(p, [])
                 if c.get("donation_id") not in used
                 and abs(float(c.get("amount") or 0) - total) <= 0.01
                 and (cd := _d(c.get("date"))) and -1 <= (cd - bank_day).days <= 7]
        if not cands:
            continue
        best = min(cands, key=lambda c: abs((_d(c["date"]) - bank_day).days))
        for r in grp:
            r["bank_deposit_id"] = best["donation_id"]
        best["tag_type"] = "Bank-Deposit"
        best["account_id"] = ""          # a credit with children carries no donor of its own
        used.add(best["donation_id"])
        linked += len(grp)
    return linked


def remove_duplicate_gifts(user: str = "system") -> dict:
    """Drop gift rows imported twice: the same Benevity transaction (and leg — gift or employer
    match) held under two statements. Statement 1VZEU0Q6H2 also listed five gifts paid in the next
    two statements, so $520 was counted twice (Nov 2026); the importer now refuses such rows.

    Keeps the copy whose statement is paid in ONE bank payment (its gifts share one Bank Reference
    ID) — the statement that really reported it — and removes the other. Never removes a copy that
    carries a receipt, or whose amount differs: those are reported, not touched. Backs the database
    up before the first removal and logs every removed row in full. Idempotent."""
    import json
    import os
    import sqlite3

    import webdb
    with webdb._conn() as c:
        rows = [dict(r) for r in c.execute(
            "SELECT * FROM donations WHERE platform LIKE 'Benevity%' AND source LIKE 'csv:%' "
            "AND IFNULL(notes,'') LIKE '%txn=%'")]
    refs_by_stmt: dict[str, set] = {}
    by_txn: dict[tuple[str, bool], list[dict]] = {}
    for r in rows:
        m = re.search(r"txn=(\S+)", r.get("notes") or "")
        if not m:
            continue
        refs_by_stmt.setdefault(r["source"], set()).add((bank_key(r.get("bank_ref") or "") or ("",))[0])
        by_txn.setdefault((m.group(1), r["donation_id"].endswith("-M")), []).append(r)
    drop, held_back = [], []
    for (txn, _leg), copies in by_txn.items():
        if len(copies) < 2:
            continue
        copies.sort(key=lambda r: (len(refs_by_stmt[r["source"]]), r.get("ingested_at") or "", r["donation_id"]))
        keep, rest = copies[0], copies[1:]
        for r in rest:
            receipted = any(str(r.get(f) or "").startswith("http") for f in ("receipt_link", "ack_receipt_link")) \
                or r.get("receipt_sent_at") or r.get("ack_receipt_sent_at")
            if receipted or abs(float(r.get("amount") or 0) - float(keep.get("amount") or 0)) > 0.005:
                held_back.append({"donation_id": r["donation_id"], "twin": keep["donation_id"], "txn": txn,
                                  "why": "has a receipt" if receipted else "amount differs"})
            else:
                drop.append((r, keep["donation_id"], txn))
    if drop:
        bak = webdb.DB_PATH + ".pre-benevity-dedupe"
        if not os.path.exists(bak):
            b = sqlite3.connect(webdb.DB_PATH)
            b.execute(f"VACUUM INTO '{bak}'")
            b.close()
        with webdb._conn() as c:
            for r, keep_id, _txn in drop:
                c.execute("DELETE FROM donations WHERE donation_id=?", (r["donation_id"],))
        for r, keep_id, txn in drop:
            webdb.log("donations", r["donation_id"], "duplicate-removed",
                      f"same Benevity transaction {txn} as {keep_id}; row was "
                      + json.dumps({k: v for k, v in r.items() if v not in (None, "")}, default=str), user)
    return {"removed": [r["donation_id"] for r, _k, _t in drop],
            "amount": round(sum(float(r.get("amount") or 0) for r, _k, _t in drop), 2),
            "held_back": held_back}
