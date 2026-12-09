"""A PRIVATE, per-user address book inside the CRM — a personal Google Contacts import that only
its owner can see. Kept rigorously apart from the shared `contacts` table.

WHY A SEPARATE STORE, NOT A FLAG ON `contacts`. The shared contacts are read in ~38 places
(`_rows("contacts")` and friends), none of which carry the current user, so a per-row "private"
flag would have to be re-filtered at every one of them — and a single miss would leak thousands
of personal contacts to the whole team. This table is instead NEVER read by those paths; it is
only ever served through `search()`, which hard-filters `owner == the caller`. Leakage is
structural, not filter-dependent.

The data is personal PII (emails, phones, home cities). It lives in the CRM SQLite DB (replicated
to the private GCS bucket, owner-gated), never in git, and the source CSV is never committed.
"""
from __future__ import annotations

import csv
import uuid

import webdb

# Google Contacts CSV → our columns. We keep display values only (joined), not a parsed model —
# these are for the owner's eyeball lookup, not for the shared donor pipeline.
_MULTI = " · "


def _join(row, *keys):
    seen, out = set(), []
    for k in keys:
        v = (row.get(k) or "").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return _MULTI.join(out)


def parse_google_csv(path: str) -> list[dict]:
    """Google Contacts export -> private_contacts rows (no owner/id yet). Dedups within the file
    on (full_name, first email, first phone). Drops rows with no name AND no email/phone."""
    rows, seen = [], set()
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            first = (r.get("First Name") or "").strip()
            last = (r.get("Last Name") or "").strip()
            full = " ".join(p for p in (first, (r.get("Middle Name") or "").strip(), last) if p).strip()
            full = full or (r.get("File As") or "").strip() or (r.get("Organization Name") or "").strip()
            emails = _join(r, "E-mail 1 - Value", "E-mail 2 - Value", "E-mail 3 - Value", "E-mail 4 - Value")
            phones = _join(r, "Phone 1 - Value", "Phone 2 - Value", "Phone 3 - Value", "Phone 4 - Value")
            if not full and not emails and not phones:
                continue
            key = (full.lower(), emails.split(_MULTI)[0].lower() if emails else "",
                   phones.split(_MULTI)[0] if phones else "")
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "first_name": first, "last_name": last, "full_name": full,
                "org": (r.get("Organization Name") or "").strip(),
                "title": (r.get("Organization Title") or "").strip(),
                "emails": emails, "phones": phones,
                "city": (r.get("Address 1 - City") or "").strip(),
                "region": (r.get("Address 1 - Region") or "").strip(),
                "country": (r.get("Address 1 - Country") or "").strip(),
                "notes": (r.get("Notes") or "").strip(),
                # Google labels: "* myContacts ::: Family" -> "myContacts, Family" (drop the
                # "* " system prefix and the " ::: " separator so the chip reads cleanly).
                "labels": ", ".join(x.lstrip("* ").strip()
                                    for x in (r.get("Labels") or "").split(" ::: ") if x.strip()),
            })
    return rows


def replace_for_owner(owner: str, rows: list[dict], source: str = "google-csv") -> int:
    """Wholesale replace one owner's private contacts (a re-import supersedes the last). Only ever
    touches rows with this owner — never anyone else's. Returns the count written."""
    owner = (owner or "").strip().lower()
    if not owner:
        raise ValueError("owner (email) required")
    with webdb._conn() as c:
        c.execute("DELETE FROM private_contacts WHERE lower(owner)=?", (owner,))
        for r in rows:
            insert(c, owner, r, source)
    return len(rows)


def insert(c, owner: str, r: dict, source: str) -> None:
    """One row, on an open connection. `resource_name` is Google's id for the contact (set by the
    live sync, blank for a CSV import) — what an incremental pull updates and deletes by."""
    c.execute(
        "INSERT INTO private_contacts(pc_id, owner, first_name, last_name, full_name, org, "
        "title, emails, phones, city, region, country, notes, labels, source, created_at, resource_name) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("PC-" + uuid.uuid4().hex[:10], owner, r["first_name"], r["last_name"], r["full_name"],
         r["org"], r["title"], r["emails"], r["phones"], r["city"], r["region"], r["country"],
         r["notes"], r["labels"], source, webdb.now_iso(), r.get("resource_name") or ""))


def count_for_owner(owner: str) -> int:
    owner = (owner or "").strip().lower()
    with webdb._conn() as c:
        return c.execute("SELECT COUNT(*) FROM private_contacts WHERE lower(owner)=?", (owner,)).fetchone()[0]


def search(owners, q: str, limit: int = 50) -> dict:
    """Owner-gated search over one person's private contacts. `owners` is the caller's email, or
    the set of their verified identities (a book synced from Google is owned by the Google account
    they connected, which may not be the address they signed in with). Matches the query across
    name / org / title / email / phone (case-insensitive substring). NEVER returns another
    person's rows."""
    owners = sorted({(o or "").strip().lower() for o in ([owners] if isinstance(owners, str) else owners)} - {""})
    if not owners:
        return {"results": [], "total": 0}
    mine = "lower(owner) IN (" + ",".join("?" * len(owners)) + ")"
    q = (q or "").strip().lower()
    with webdb._conn() as c:
        total = c.execute(f"SELECT COUNT(*) FROM private_contacts WHERE {mine}", owners).fetchone()[0]
        if not q:
            return {"results": [], "total": total}
        like = f"%{q}%"
        cur = c.execute(
            "SELECT pc_id, full_name, org, title, emails, phones, city, region, country, labels "
            f"FROM private_contacts WHERE {mine} AND ("
            "  lower(full_name) LIKE ? OR lower(org) LIKE ? OR lower(title) LIKE ? "
            "  OR lower(emails) LIKE ? OR lower(phones) LIKE ? OR lower(labels) LIKE ?) "
            "ORDER BY full_name LIMIT ?",
            (*owners, like, like, like, like, like, like, int(limit)))
        cols = [d[0] for d in cur.description]
        results = [dict(zip(cols, row)) for row in cur.fetchall()]
    return {"results": results, "total": total}
