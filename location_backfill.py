"""Backfill contacts.location from donation CSV addresses.

The CSV-based importers (Benevity, Crowdrise, Bonterra) write donation
rows + sometimes mint contact rows, but never carried over the donor
address columns that those CSVs include. This script scans the source
CSVs on disk, builds {email → address} from them, then fills
contacts.location for any contact whose location is empty.

We keep what's already there: contacts whose location is already set are
left alone — donor profiles may have a manually-cleaned address that we
shouldn't clobber with stale 2012 data.

Sources (in order — first non-empty address per email wins):
  1. Bonterra payment_detail CSVs (Donor Address / City / State / ZIP)
  2. Benevity disbursement CSVs   (Address / City / State/Province / Postal Code)
  3. Crowdrise donation CSV       (Donor Address 1/2/3 / City / State / Zip / Country)

Format: 'City, ST ZIP' for US — falls back to whatever city/state/zip
are present. Lookup by primary_email (case-insensitive).

Run with --apply to write. Default is dry-run.
"""
from __future__ import annotations

import csv
import io
import os
import re
import sys
from pathlib import Path

import webdb


REPO = Path(__file__).resolve().parent
BONTERRA_DIR  = REPO / "Bonterra"
BENEVITY_DIR  = REPO / "Benevity USA Reports"
CROWDRISE_CSV = REPO / "AF USA Tax Returns & Annual Filings" / "2012" \
                     / "Crowdrise-Donations_2012-04-22_01-55-53.csv"


def _s(v): return "" if v is None else str(v).strip()


_OPT_OUT = re.compile(r"^not shared by donor$|^n/?a$|^none$|^-+$", re.I)


def _clean(v) -> str:
    s = _s(v)
    return "" if _OPT_OUT.match(s) else s


def _fmt_location(city: str, state: str, zipc: str, country: str = "") -> str:
    city = _clean(city); state = _clean(state); zipc = _clean(zipc); country = _clean(country)
    # US ZIPs lose their leading zero when CSV-typed as a number — restore it.
    if zipc.isdigit() and len(zipc) == 4:
        zipc = "0" + zipc
    elif zipc.isdigit() and len(zipc) == 3:
        zipc = "00" + zipc
    # If we have a ZIP but no city/state, look up via pgeocode so every
    # row gets "City, ST ZIP" instead of just the ZIP.
    if zipc and not (city and state):
        try:
            from zip_lookup import lookup as _zip_lookup
            lkp_country = country if country and country.upper() not in (
                "USA", "UNITED STATES") else "US"
            if lkp_country.upper() in ("US", "USA", "UNITED STATES"):
                lkp_country = "US"
            looked = _zip_lookup(zipc, country=lkp_country)
            if looked:
                return looked
        except Exception:
            pass
    if not (city or state or zipc):
        return ""
    parts = []
    if city: parts.append(city)
    tail = " ".join(p for p in (state, zipc) if p).strip()
    if tail: parts.append(tail) if not parts else parts.append(tail)
    out = ", ".join(parts) if len(parts) == 2 else " ".join(parts)
    if country and country.upper() not in ("US", "USA", "UNITED STATES"):
        out = (out + ", " + country) if out else country
    return out


def _scan_benevity() -> dict[str, str]:
    out: dict[str, str] = {}
    if not BENEVITY_DIR.exists():
        return out
    for p in sorted(BENEVITY_DIR.glob("*.csv")):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        reader = csv.reader(io.StringIO(txt))
        headers = None
        for row in reader:
            if not row:
                continue
            if not headers:
                if (row[0] or "").strip() == "Company" and any(
                        "project" in (c or "").lower() for c in row):
                    headers = [(c or "").strip() for c in row]
                continue
            if (row[0] or "").lower().startswith("total"):
                break
            r = dict(zip(headers, row))
            email = _s(r.get("Email")).lower()
            if not email or email == "not shared by donor":
                continue
            loc = _fmt_location(r.get("City"), r.get("State/Province"),
                                r.get("Postal Code"))
            if loc and email not in out:
                out[email] = loc
    return out


def _scan_crowdrise() -> dict[str, str]:
    out: dict[str, str] = {}
    if not CROWDRISE_CSV.exists():
        return out
    try:
        txt = CROWDRISE_CSV.read_text(encoding="latin-1")
    except OSError:
        return out
    for r in csv.DictReader(io.StringIO(txt)):
        email = _s(r.get("Donor Email")).lower()
        if not email:
            continue
        loc = _fmt_location(r.get("City"), r.get("State"), r.get("Zip"),
                            r.get("Country"))
        if loc and email not in out:
            out[email] = loc
    return out


def _scan_bonterra() -> dict[str, str]:
    out: dict[str, str] = {}
    if not BONTERRA_DIR.exists():
        return out
    for p in sorted(BONTERRA_DIR.glob("*.csv")):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for r in csv.DictReader(io.StringIO(txt)):
            email = _s(r.get("Donor Email Address")).lower()
            if not email:
                continue
            state = _s(r.get("Donor State")) or _s(r.get("Donor Province"))
            loc = _fmt_location(r.get("Donor City"), state,
                                r.get("Donor ZIP/Postal Code"),
                                r.get("Donor Country"))
            if loc and email not in out:
                out[email] = loc
    return out


def run(apply: bool = False) -> dict:
    # Priority: Bonterra (most recent) wins over Benevity wins over Crowdrise.
    by_email: dict[str, str] = {}
    crowdrise = _scan_crowdrise()
    benevity  = _scan_benevity()
    bonterra  = _scan_bonterra()
    for src in (crowdrise, benevity, bonterra):
        by_email.update(src)
    stats = {
        "crowdrise_with_addr": len(crowdrise),
        "benevity_with_addr":  len(benevity),
        "bonterra_with_addr":  len(bonterra),
        "unique_emails":       len(by_email),
    }

    contacts = webdb.rows("contacts")
    updates: list[tuple[str, str]] = []
    for c in contacts:
        em = (c.get("primary_email") or "").strip().lower()
        if not em or em not in by_email:
            continue
        current = (c.get("location") or "").strip()
        if current:
            continue
        loc = by_email[em]
        if loc:
            updates.append((c["contact_id"], loc))
    stats["contacts_to_update"] = len(updates)

    if not apply:
        for cid, loc in updates[:10]:
            print(f"  {cid:40s} → {loc}")
        return stats

    with webdb._conn() as c:
        for cid, loc in updates:
            c.execute("UPDATE contacts SET location=? WHERE contact_id=?", (loc, cid))
    stats["contacts_updated"] = len(updates)
    return stats


if __name__ == "__main__":
    apply = "--apply" in sys.argv
    print(("[apply] " if apply else "[preview] ") + "location backfill...")
    print("result:", run(apply=apply))
