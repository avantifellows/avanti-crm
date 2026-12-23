"""Promote untagged Benevity donors into accounts + contacts (+ aliases).
Also backfills contact location with the Benevity ZIP when it's the first
useful piece of address info available.

For each Benevity donation row with no account_id:
  1. Look up account by donor_name (case-insensitive, honorific-stripped).
  2. If no match → mint ACC-IND-<SLUG> (type='Individual',
     created_by='benevity-promote').
  3. If donor_email present and no contact has it → mint a contact under
     that account. If contact exists but location is empty, fill it with
     the Benevity ZIP (if extractable from a CSV pass-through).
  4. Insert donation_aliases row so next ingest reuses the link.
  5. Back-link the donation row.

Idempotent. Default is dry-run; pass --apply to write.
"""
from __future__ import annotations

import csv
import io
import re
import sys
from pathlib import Path

import account_names
import donor_match
import webdb

REPO = Path(__file__).resolve().parent
BENEVITY_USA_DIR = REPO / "Benevity USA Reports"
BENEVITY_INDIA_DIR = REPO / "Benevity India"


_HONORIFIC_RE = re.compile(r"\b(dr|mr|mrs|ms|sir|jr|sr|prof)\.?\b", re.I)


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", s or "").upper()[:22]


def _norm(s: str) -> str:
    s = _HONORIFIC_RE.sub("", (s or "").lower())
    return re.sub(r"[^a-z0-9]", "", s)


def _scan_benevity_zips() -> dict[str, str]:
    """Build {email_lower -> 'City, ST ZIP'} from every Benevity USA/India
    CSV. When the donor opted out of sharing City/State but kept the ZIP,
    we look up the ZIP via zip_lookup (pgeocode) and synthesize a city.
    Country inferred from folder (USA → US, India → IN)."""
    from zip_lookup import lookup as _zip_lookup
    out: dict[str, str] = {}
    for dirpath, country in ((BENEVITY_USA_DIR, "US"),
                              (BENEVITY_INDIA_DIR, "IN")):
        if not dirpath.exists():
            continue
        for p in sorted(dirpath.glob("*.csv")):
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
                email = (r.get("Email") or "").strip().lower()
                if not email or email == "not shared by donor":
                    continue
                city = _opt(r.get("City"))
                state = _opt(r.get("State/Province"))
                zipc = _opt(r.get("Postal Code"))
                if zipc.isdigit() and len(zipc) == 4:
                    zipc = "0" + zipc
                if not (city or state or zipc):
                    continue
                # Prefer ZIP-derived city/state — more accurate than the
                # donor's free-text entry. Fall back to row's city+state.
                loc = ""
                if zipc:
                    loc = _zip_lookup(zipc, country=country)
                if not loc:
                    parts = []
                    if city: parts.append(city)
                    tail = " ".join(p2 for p2 in (state, zipc) if p2).strip()
                    if tail:
                        parts.append(tail) if not parts else parts.append(tail)
                    loc = ", ".join(parts) if len(parts) == 2 else " ".join(parts)
                if loc and email not in out:
                    out[email] = loc
    return out


def _opt(v) -> str:
    s = (v or "").strip()
    if re.match(r"^not shared by donor$|^n/?a$|^none$|^-+$", s, re.I):
        return ""
    return s


def run(apply: bool = False) -> dict:
    accts = webdb.rows("accounts")
    have_ids = {a["account_id"] for a in accts}
    by_name  = {_norm(a.get("account_name")): a["account_id"] for a in accts
                if a.get("account_name")}
    contacts = webdb.rows("contacts")
    have_emails = {(c.get("primary_email") or "").strip().lower()
                   for c in contacts if c.get("primary_email")}
    contact_by_email = {(c.get("primary_email") or "").strip().lower(): c
                        for c in contacts if c.get("primary_email")}
    zips = _scan_benevity_zips()

    rows = [d for d in webdb.rows("donations")
            if d.get("platform") in ("Benevity-USA", "Benevity-India")
            and not (d.get("account_id") or "") and not donor_match.held(d)
            and (d.get("donor_name") or "").strip()
            and "anonymous" not in (d.get("donor_name") or "").lower()]

    now = webdb.now_iso()
    new_accts: dict[str, dict] = {}
    new_contacts: dict[str, dict] = {}
    new_aliases: list[tuple[str, str]] = []
    link_back: list[tuple[str, str]] = []
    contact_loc_updates: list[tuple[str, str]] = []  # (contact_id, loc)

    for d in rows:
        name = (d.get("donor_name") or "").strip()
        nk = _norm(name)
        aid = by_name.get(nk)
        if not aid:
            base = "ACC-IND-" + _slug(name)
            aid, suffix = base, 1
            while aid in have_ids or aid in new_accts:
                suffix += 1
                aid = f"{base}-{suffix}"
            new_accts[aid] = {
                "account_id": aid, "account_name": account_names.clean(name), "type": "Individual",
                "fr_poc": "", "board_poc": "", "fc_nfc": "",
                "engagement_level": "", "domain": "",
                "notes": "Individual donor via Benevity.",
                "created_by": "benevity-promote", "created_at": now,
                "discord_channel": "", "summary": "", "next_steps": "",
            }
            by_name[nk] = aid
        link_back.append((d["donation_id"], aid))

        email = (d.get("donor_email") or "").strip()
        ek = email.lower()
        loc_hint = zips.get(ek, "")
        if ek:
            if ek not in have_emails and ek not in new_contacts:
                cid = "CON-BEN-" + _slug(name) + "-" + _slug(ek)[:8]
                cid = cid[:48]
                new_contacts[ek] = {
                    "contact_id": cid, "account": account_names.clean(name), "full_name": name,
                    "primary_email": email, "other_emails": "",
                    "job_title": "", "organisation": "", "linkedin": "",
                    "priority": "",
                    "notes": "From Benevity import.",
                    "created_by": "benevity-promote", "created_at": now,
                    "partner": "", "location": loc_hint, "comm_status": "",
                    "last_contact_on": "", "next_steps": "",
                }
            else:
                # Existing contact — backfill location if empty.
                existing = contact_by_email.get(ek)
                if existing and loc_hint:
                    cur = (existing.get("location") or "").strip()
                    if not cur or cur.lower() in ("bay area, ca, usa",
                                                  "not shared by donor"):
                        contact_loc_updates.append((existing["contact_id"], loc_hint))
        new_aliases.append((name, aid))

    stats = {
        "donation_rows_seen": len(rows),
        "new_accounts": len(new_accts),
        "new_contacts": len(new_contacts),
        "contact_loc_updates": len(contact_loc_updates),
        "new_aliases": len(new_aliases),
        "donations_relinked": len(link_back),
    }
    if not apply:
        for a in list(new_accts.values())[:8]:
            print(f"  {a['account_id']:32s} {a['account_name']}")
        for cid, loc in contact_loc_updates[:8]:
            print(f"  loc {cid:42s} → {loc}")
        return stats

    with webdb._conn() as c:
        for a in new_accts.values():
            cols = ",".join(a.keys()); qs = ",".join("?" * len(a))
            c.execute(f"INSERT INTO accounts ({cols}) VALUES ({qs})", tuple(a.values()))
        for ct in new_contacts.values():
            cols = ",".join(ct.keys()); qs = ",".join("?" * len(ct))
            c.execute(f"INSERT INTO contacts ({cols}) VALUES ({qs})", tuple(ct.values()))
        for cid, loc in contact_loc_updates:
            c.execute("UPDATE contacts SET location=? WHERE contact_id=?",
                      (loc, cid))
        for alias, aid in new_aliases:
            c.execute(
                "INSERT OR IGNORE INTO donation_aliases"
                "(alias,account_id,contact_id,added_by,added_at) "
                "VALUES(?,?,?,?,?)",
                (alias, aid, "", "benevity-promote", now))
        for did, aid in link_back:
            c.execute("UPDATE donations SET account_id=? "
                      "WHERE donation_id=?", (aid, did))
    return stats


if __name__ == "__main__":
    apply = "--apply" in sys.argv
    print(("[apply] " if apply else "[preview] ") + "Benevity promote …")
    print("result:", run(apply=apply))
