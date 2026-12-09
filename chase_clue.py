"""Mine the legacy 'Chase Bank Credits' sheet for tagging clues to
backfill account_id / donor info on Chase rows that the PDF importer
left untagged.

The team historically maintained Chase Bank Credits in Google Sheets,
with manual cols Q (Individual Donor / Contact) and R (Institutional
Donor Name / Donation Type) carrying their attribution decisions. When
the Chase PDF importer overwrites those rows from raw PDFs, those manual
clues are lost — but the sheet still has them.

This script:
  1. Pulls 'Chase Bank Credits' from the master Sheet (or reads a JSON
     dump if --clues=<path> is given — used on the VM where the SA
     can't reach Sheets).
  2. Builds (date, amount, bank_ref_norm) → {donor, account, tag, poc, notes}.
  3. For each Chase DB row with no account_id, looks up the same key.
  4. On match, surfaces the clue: donor + account hint. The account name
     hint is then resolved against `accounts` (exact name → existing
     account_id) and `donation_aliases`.
  5. With --apply, sets account_id + tag_type + donor_name on the DB row
     and inserts a donation_aliases entry so future imports stay linked.

Run: `python chase_clue.py [--apply] [--clues=clues.json] [--dump=clues.json]`
"""
from __future__ import annotations

import json
import re
import sys

import webdb
from donations_ingest import _svc, _fetch, parse_chase, _s


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _key(date: str, amount: float) -> tuple[str, str]:
    """Loose lookup key — (iso_date, amount_cents_str). Bank refs differ
    between PDF importer (clean) and sheet (hand-entered noise), so we
    rely on date+amount and disambiguate by counting collisions."""
    return (date or "",
            f"{int(round(float(amount or 0) * 100))}")


def _clue_index(rows: list[dict]) -> dict:
    """(date, amount) → list of clues (multiple rows can share the same
    date+amount; we resolve uniqueness at lookup time)."""
    out: dict = {}
    for r in rows:
        if not (r.get("date") and r.get("amount")):
            continue
        k = _key(r["date"], r["amount"])
        out.setdefault(k, []).append({
            "donor_name": r.get("donor_name") or "",
            "account_name": r.get("account_name") or "",
            "tag_type": r.get("tag_type") or "",
            "legal_entity": r.get("legal_entity") or "",
            "bank_ref": r.get("bank_ref") or "",
            "poc": r.get("poc") or "",
            "notes": r.get("notes") or "",
        })
    return out


def _best_clue(clues: list[dict], db_bank_ref: str) -> dict | None:
    """When a (date, amount) collision has >1 sheet candidate, prefer the
    one whose bank_ref shares tokens with the DB row's bank_ref."""
    if not clues:
        return None
    if len(clues) == 1:
        return clues[0]
    db_n = _norm(db_bank_ref)
    if not db_n:
        return None
    scored = [(sum(1 for ch in _norm(c.get("bank_ref") or "")[:20]
                   if ch in db_n), c) for c in clues]
    scored.sort(key=lambda x: x[0], reverse=True)
    if scored[0][0] == 0:
        return None
    return scored[0][1]


def _load_sheet_rows(clues_json: str | None) -> list[dict]:
    if clues_json:
        with open(clues_json) as f:
            return json.load(f)
    print("Pulling 'Chase Bank Credits' from Sheets …")
    svc = _svc()
    raw = _fetch(svc, "Chase Bank Credits")
    return parse_chase(raw)


def dump(out_path: str) -> int:
    """Dump the sheet to a JSON file for transfer to environments that
    can't reach Sheets (e.g. the VM)."""
    rows = _load_sheet_rows(None)
    with open(out_path, "w") as f:
        json.dump(rows, f)
    print(f"  wrote {len(rows)} rows → {out_path}")
    return len(rows)


def run(apply: bool = False, limit: int | None = None,
        clues_json: str | None = None) -> dict:
    sheet_rows = _load_sheet_rows(clues_json)
    clues = _clue_index(sheet_rows)
    print(f"  {len(clues)} unique (date, amount, bank_ref) keys from sheet")

    accts = webdb.rows("accounts")
    by_name = {_norm(a.get("account_name")): a["account_id"]
               for a in accts if a.get("account_name")}
    aliases = webdb.rows("donation_aliases")
    by_alias = {_norm(a.get("alias")): a.get("account_id")
                for a in aliases if a.get("alias") and a.get("account_id")}

    donations = [d for d in webdb.rows("donations")
                 if d.get("platform") == "Chase"
                 and not (d.get("account_id") or "")
                 and (d.get("tag_type") or "") not in (
                     "Reimbursement", "Revenue", "Reconciliation",
                     "Udhyam-Pass-Through", "Platform-Payout")]
    print(f"  {len(donations)} Chase DB rows without account_id")

    stats = {"db_unmapped": len(donations), "matched_clue": 0,
             "resolved_to_account": 0, "ambiguous": 0, "no_clue": 0}
    writes: list[tuple[dict, dict, str]] = []   # (db_row, clue, account_id)
    no_acct: list[tuple[dict, dict]] = []        # clue found but no account match

    for d in donations:
        k = _key(d.get("date") or "", d.get("amount") or 0)
        cands = clues.get(k) or []
        clue = _best_clue(cands, d.get("bank_ref") or "")
        if not clue:
            if len(cands) > 1:
                stats["ambiguous"] += 1
            else:
                stats["no_clue"] += 1
            continue
        stats["matched_clue"] += 1
        # Try alias first, then exact account name, then donor name.
        candidates = []
        for hint in (clue["account_name"], clue["donor_name"]):
            n = _norm(hint)
            if not n:
                continue
            if n in by_alias:
                candidates.append(by_alias[n]); break
            if n in by_name:
                candidates.append(by_name[n]); break
        if not candidates:
            no_acct.append((d, clue))
            continue
        aid = candidates[0]
        writes.append((d, clue, aid))
        stats["resolved_to_account"] += 1

    print(f"  matched_clue={stats['matched_clue']}  "
          f"→ account hit {stats['resolved_to_account']}  "
          f"clue-only {len(no_acct)}  no_clue={stats['no_clue']}")

    if no_acct[:8]:
        print("  clues without an account (sample):")
        for d, clue in no_acct[:8]:
            print(f"   {d.get('date')} ${d.get('amount')} {d.get('bank_ref','')[:40]}"
                  f"  → donor='{clue['donor_name']}' acct='{clue['account_name']}'")

    if writes[:8]:
        print("  resolved (sample):")
        for d, clue, aid in writes[:8]:
            print(f"   {d.get('date')} ${d.get('amount')} {d.get('bank_ref','')[:30]}"
                  f"  → {aid}  ({clue['donor_name'] or clue['account_name']})")

    if not apply:
        return stats

    now = webdb.now_iso()
    with webdb._conn() as c:
        # Persist clue-only (no resolvable account) rows as a tag_suggestion
        # so the UI can surface them as "orphan with hint" for human review.
        for d, clue in no_acct:
            hint = (clue["account_name"] or clue["donor_name"]).strip()
            if not hint:
                continue
            suggestion = hint
            if clue["tag_type"]:
                suggestion = f"{hint} ({clue['tag_type']})"
            c.execute("UPDATE donations SET tag_suggestion=? "
                      "WHERE donation_id=? AND (tag_suggestion IS NULL OR tag_suggestion='')",
                      (suggestion, d["donation_id"]))
        for d, clue, aid in writes[:limit] if limit else writes:
            updates = {"account_id": aid}
            if clue["tag_type"] and not d.get("tag_type"):
                updates["tag_type"] = clue["tag_type"]
            if clue["donor_name"] and not d.get("donor_name"):
                updates["donor_name"] = clue["donor_name"]
            if clue["account_name"] and not d.get("account_name"):
                updates["account_name"] = clue["account_name"]
            if clue["legal_entity"] and not d.get("legal_entity"):
                updates["legal_entity"] = clue["legal_entity"]
            if clue["notes"]:
                # Preserve existing notes; append the clue context.
                existing = d.get("notes") or ""
                clue_note = "[from sheet] " + clue["notes"]
                if clue_note not in existing:
                    updates["notes"] = (existing + " · " + clue_note).lstrip(" ·") \
                                       if existing else clue_note
            set_clause = ", ".join(f"{k}=?" for k in updates)
            c.execute(f"UPDATE donations SET {set_clause} WHERE donation_id=?",
                      list(updates.values()) + [d["donation_id"]])
            # Persist alias so the next ingest also matches. Skip generic
            # bank descriptors ('Fidelity Investm', 'Amer Online Giv1',
            # 'Remote Online Deposit', etc.) because they apply to ALL of
            # that aggregator's deposits, not the specific donor — aliasing
            # those would tag every future Fidelity grant to one donor.
            from constants import is_generic_descriptor
            bank_ref = (d.get("bank_ref") or "")
            is_generic = is_generic_descriptor(bank_ref)
            alias = (clue["donor_name"] if not is_generic and bank_ref else
                     clue["donor_name"] or clue["account_name"])
            if is_generic:
                alias = clue["donor_name"] or clue["account_name"]
            alias = (alias or "")[:80]
            if alias:
                c.execute(
                    "INSERT OR IGNORE INTO donation_aliases"
                    "(alias,account_id,contact_id,added_by,added_at) "
                    "VALUES(?,?,?,?,?)",
                    (alias, aid, "", "chase_clue", now))
    stats["written"] = len(writes)
    return stats


if __name__ == "__main__":
    apply = "--apply" in sys.argv
    clues_arg = next((a.split("=", 1)[1] for a in sys.argv
                      if a.startswith("--clues=")), None)
    dump_arg = next((a.split("=", 1)[1] for a in sys.argv
                     if a.startswith("--dump=")), None)
    if dump_arg:
        dump(dump_arg)
        sys.exit(0)
    print(("[apply] " if apply else "[preview] ") + "Chase clue mining …")
    print("result:", run(apply=apply, clues_json=clues_arg))
