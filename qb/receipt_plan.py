#!/usr/bin/env python3
"""Build two plans from the extracted receipt data (qb/receipt_rename_plan.csv):

  1. qb/receipt_match.csv   donation <-> receipt, matched on AMOUNT + YEAR (the
     reliable key — donor first-names collide, amounts rarely do), donor token as
     tiebreak. This is what populates donations.receipt_link.

  2. qb/receipt_renames.csv old_name -> new_name, standard
     `YYYY-MM-DD_<donor-slug>_<amount>.<ext>`, so every future match is trivial.
     Drive file IDs are stable across a rename, so renaming never breaks a link.

Read-only: writes CSVs only. The Drive rename and the CRM populate are separate,
explicitly-confirmed steps.
"""
import csv, json, re, sqlite3
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DB = REPO / "data/local/crm.sqlite"
EXTRACT = REPO / "qb/receipt_rename_plan.csv"
MATCH_OUT = REPO / "qb/receipt_match.csv"          # full review (has donor names — gitignored)
RENAME_OUT = REPO / "qb/receipt_renames.csv"
# deployed link map the webdb migration reads (donation_id -> url, no donor names)
LINKS_OUT = REPO / "data/sources/receipt_links.json"

STOP = {"donation","receipt","receipte","avanti","fellows","usa","inc","llc",
        "foundation","fund","the","and","update","sign","revised","final",
        "signed","acknowledgment","acknowledgement","for","of","2","1","22","10","8"}
AMT_TOK = re.compile(r"^\d+k$")


def tokens(s):
    s = re.sub(r"[^a-z0-9 ]+", " ", (s or "").lower())
    return {t for t in s.split()
            if t not in STOP and not AMT_TOK.match(t) and len(t) > 1 and not t.isdigit()}


def donor_slug(old_name):
    base = re.sub(r"^\d{4}[-_]\d{0,2}[-_]?\d{0,2}[ _]*", "", old_name)
    base = re.sub(r"^\d+\s+\w+\s+\d{4}\s*_?", "", base)
    base = re.sub(r"(?i)\.(docx?|pdf)$", "", base)
    base = re.sub(r"(?i)(copy of|donation[- ]receipte?|avanti[- ]fellows[- ]usa[- -]*)", "", base)
    base = re.sub(r"(?i)[-_ ]*(update[- ]?sign|revised|final|signed|\d+k|\d+-\d+)\b", "", base)
    base = re.sub(r"[^a-z0-9]+", "-", base.lower()).strip("-")
    return base or "unknown"


def load_receipts():
    out = []
    for r in csv.DictReader(open(EXTRACT)):
        if r["note"]:           # extraction error row
            continue
        out.append({
            "name": r["old_name"], "file_id": r["file_id"], "year": r["year"],
            "date": r["date"], "amount": int(r["amount"] or 0), "ext": r["ext"],
            "tokens": tokens(re.sub(r"^\d.*?[-_]", "", r["old_name"])),
            "slug": donor_slug(r["old_name"]),
        })
    return out


def build_renames(receipts):
    rows = []
    seen = {}
    for rc in receipts:
        date = rc["date"] or f"{rc['year']}-01-01"   # PDFs w/o body date: year, valid day
        amt = rc["amount"]
        new = f"{date}_{rc['slug']}_${amt:,}{rc['ext']}".replace(",", "")
        # dedup collisions (revisions of the same receipt) with -r2/-r3 before the ext
        if new in seen:
            seen[new] += 1
            stem, _, ext = new.rpartition(".")
            new = f"{stem}-r{seen[new]}.{ext}"
        else:
            seen[new] = 1
        rows.append({"file_id": rc["file_id"], "old_name": rc["name"], "new_name": new})
    with open(RENAME_OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["file_id", "old_name", "new_name"])
        w.writeheader(); w.writerows(rows)
    return rows


def build_match(receipts):
    con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
    dons = con.execute("""
        SELECT donation_id, date, amount_usd, donor_name, account_name
        FROM donations
        WHERE entity='AF USA' AND platform='Chase'
          AND tag_type IN ('Individual','Institution','Workplace-Match')
        ORDER BY date
    """).fetchall()

    def d2(s):
        try:
            return date.fromisoformat((s or "")[:10])
        except ValueError:
            return None

    # index receipts by exact amount
    by_amt = {}
    for rc in receipts:
        by_amt.setdefault(rc["amount"], []).append(rc)

    WINDOW = 75   # days: a receipt is the donation's iff written within ~2.5 months
    matched = missing = 0
    out = []
    for d in dons:
        amt = round(d["amount_usd"] or 0)
        donor = d["donor_name"] or d["account_name"] or ""
        dtok = tokens(donor)
        ddate = d2(d["date"])
        # Integrity rule: a match REQUIRES exact amount + donor-token overlap, then
        # the receipt whose date is closest to the gift (handles Dec-gift/Jan-receipt;
        # rejects a same-amount gift a full year apart).
        cands = [rc for rc in by_amt.get(amt, []) if dtok & rc["tokens"]]
        pick, why = None, ""
        if cands and ddate:
            scored = []
            for rc in cands:
                rd = d2(rc["date"])
                gap = abs((rd - ddate).days) if rd else 999
                scored.append((gap, rc))
            scored.sort(key=lambda x: x[0])
            if scored[0][0] <= WINDOW:
                pick, why = scored[0][1], f"amount+donor(+{scored[0][0]}d)"
        elif cands and not ddate:
            pick, why = cands[0], "amount+donor(no-gift-date)"
        status = "matched" if pick else "MISSING"
        matched += bool(pick); missing += not pick
        out.append({
            "date": d["date"], "amount": amt, "donor": donor, "status": status,
            "why": why, "receipt_file": pick["name"] if pick else "",
            "receipt_id": pick["file_id"] if pick else "", "donation_id": d["donation_id"],
        })
    with open(MATCH_OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader(); w.writerows(out)
    # deployed link map: donation_id -> Drive URL (no donor names), read by
    # webdb._migrate_receipt_links to populate donations.receipt_link on prod.
    links = {r["donation_id"]: f"https://drive.google.com/file/d/{r['receipt_id']}/view"
             for r in out if r["status"] == "matched" and r["receipt_id"]}
    json.dump(links, open(LINKS_OUT, "w"), indent=1)
    return matched, missing


def main():
    receipts = load_receipts()
    rn = build_renames(receipts)
    m, miss = build_match(receipts)
    print(f"renames: {len(rn)} -> {RENAME_OUT}")
    print(f"match: {m} matched, {miss} missing -> {MATCH_OUT}")


if __name__ == "__main__":
    main()
