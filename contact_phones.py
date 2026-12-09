"""Phone numbers for shared contacts — visible to CRM admins only.

WHY A SEPARATE TABLE, NOT A COLUMN ON `contacts`. The same reasoning as private_contacts.py:
the shared contacts are read in dozens of places (`_rows("contacts")`, getFormConfig, every
list view, the change log, the nightly parquet export, and the read-only MCP connector's
`crm_query`), none of which know who is asking. A `phone` column would reach every one of
them, and hiding it would mean remembering a filter at each. Here it is NEVER read by those
paths: the only readers are the two RPCs below, and both refuse anyone who is not an admin.

The number is free text, as the person gave it ("+91 90000 00080"); several are
comma-separated. Setting it to blank removes the row. The change log records THAT a phone was
changed and by whom, never the number, because the log is readable by the whole team.
"""
from __future__ import annotations

import re
import unicodedata

import webdb

DDL = ("CREATE TABLE IF NOT EXISTS contact_phones ("
       "contact_id TEXT PRIMARY KEY, phone TEXT, updated_by TEXT, updated_at TEXT)")


# Separators seen in the wild: our own ", ", the private address book's " · " join, and Google
# Contacts' " ::: " (several numbers inside one "Phone 1 - Value" cell).
_SEPS = re.compile(r",|:::|\u00b7")


# Phones copied out of iOS / Google Contacts carry invisible bidi marks (U+202A … U+202C around
# "+1 (857) 225‑0117") and Unicode hyphens; both survive a copy into WhatsApp or a dialer and
# break it. Every format character (category Cf) is dropped, every dash becomes "-" and a
# non-breaking space becomes a plain one.
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"), "-") | {0xA0: " "}


def _clean(p: str) -> str:
    return "".join(ch for ch in p.translate(_DASHES) if unicodedata.category(ch) != "Cf").strip()


def normalize(phone) -> str:
    """One number per slot, ", "-joined, as typed (minus invisible characters, see _clean).
    Splits on every separator above, and drops a repeat of the same number in another format
    (+919000000547 and 9000000547 are one number: they share their last ten digits). The first
    spelling wins, which is usually the one with the country code. A slot with fewer than 7 or
    more than 15 digits is not a phone number (15 is the international maximum; a float-mangled
    spreadsheet value like 18022120017733800000 is the usual culprit) and is dropped."""
    seen, out = set(), []
    for p in _SEPS.split(str(phone or "")):
        p = _clean(p)
        digits = re.sub(r"\D", "", p)
        if not 7 <= len(digits) <= 15 or digits[-10:] in seen:
            continue
        seen.add(digits[-10:])
        out.append(p)
    return ", ".join(out)


def normalize_all() -> int:
    """Re-normalize every stored phone; returns how many rows changed. Idempotent. Rows written
    before normalize() existed carried Google's " ::: " separator and duplicate spellings."""
    changed = 0
    with webdb._conn() as c:
        if not c.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='contact_phones'").fetchone():
            return 0
        for cid, phone in c.execute("SELECT contact_id, phone FROM contact_phones").fetchall():
            clean = normalize(phone)
            if clean == (phone or ""):
                continue
            if clean:
                c.execute("UPDATE contact_phones SET phone = ? WHERE contact_id = ?", (clean, cid))
            else:
                c.execute("DELETE FROM contact_phones WHERE contact_id = ?", (cid,))
            changed += 1
    return changed


def _require_admin(user: str) -> None:
    import server  # late: server imports this module
    if not server._is_admin(user):
        raise PermissionError("Only an admin can see or change phone numbers")


def ensure_table() -> None:
    with webdb._conn() as c:
        c.execute(DDL)


def getContactPhone(user, contact_id):
    """The contact's phone ("" if none). Admins only."""
    _require_admin(user)
    ensure_table()
    with webdb._conn() as c:
        r = c.execute("SELECT phone FROM contact_phones WHERE contact_id = ?",
                      (str(contact_id or ""),)).fetchone()
    return {"contact_id": contact_id, "phone": (r["phone"] if r else "") or ""}


def setContactPhone(user, contact_id, phone):
    """Set (or, with blank, clear) a contact's phone. Admins only; the contact must exist."""
    _require_admin(user)
    return store(contact_id, phone, user)


def store(contact_id, phone, user):
    """Write (or, with blank, clear) a contact's phone. No admin check: for trusted server-side
    writers only (signature_enrich). Every browser-reachable path goes through setContactPhone."""
    cid = str(contact_id or "").strip()
    typed, phone = str(phone or "").strip(), normalize(phone)
    if typed and not phone:   # e.g. "1234": refuse it, rather than read it as "clear the phone"
        raise ValueError(f"{typed!r} is not a phone number (7 to 15 digits)")
    ensure_table()
    with webdb._conn() as c:
        if not c.execute("SELECT 1 FROM contacts WHERE contact_id = ?", (cid,)).fetchone():
            raise ValueError(f"no contact {cid}")
        if phone:
            c.execute("INSERT INTO contact_phones (contact_id, phone, updated_by, updated_at) "
                      "VALUES (?,?,?,?) ON CONFLICT(contact_id) DO UPDATE SET phone=excluded.phone, "
                      "updated_by=excluded.updated_by, updated_at=excluded.updated_at",
                      (cid, phone, user, webdb.now_iso()))
        else:
            c.execute("DELETE FROM contact_phones WHERE contact_id = ?", (cid,))
    webdb.log_change("contacts", cid, "edit", user,
                     [{"field": "phone", "old": "", "new": "(set)" if phone else "(cleared)"}])
    return {"ok": True, "contact_id": cid, "phone": phone}


def _norm_name(s: str) -> str:
    return " ".join(str(s or "").lower().replace(".", " ").split())


def backfillPhonesFromMyContacts(user, apply=False):
    """Fill blank CRM phones from the CALLER's own private address book (private_contacts).

    Admins only, and only the caller's own rows are read (owner == user) — the address book
    stays owner-gated even here. Two tiers:
      - `email`: a private contact shares an address with the CRM contact (primary or other
        emails, case-insensitive). Applied.
      - `name`: no email match, but the full name is unique on BOTH sides. Reported, never
        applied — two people can share a name, and a phone on the wrong person is worse than
        none. Set those by hand from the list.
    Never overwrites a phone already set. `apply=False` (the default) is a dry run."""
    _require_admin(user)
    owner = str(user or "").strip().lower()
    ensure_table()
    with webdb._conn() as c:
        mine = [dict(r) for r in c.execute(
            "SELECT full_name, emails, phones FROM private_contacts "
            "WHERE lower(owner) = ? AND IFNULL(phones,'') <> ''", (owner,))]
        have = {r[0] for r in c.execute("SELECT contact_id FROM contact_phones")}
        crm = [dict(r) for r in c.execute(
            "SELECT contact_id, full_name, primary_email, other_emails FROM contacts "
            "WHERE IFNULL(archived,'') = ''")]
    by_email, by_name = {}, {}
    for p in mine:
        phone = normalize(p["phones"])
        for e in str(p.get("emails") or "").split(" · "):
            if e.strip():
                by_email.setdefault(e.strip().lower(), phone)
        by_name.setdefault(_norm_name(p["full_name"]), []).append(phone)
    crm_names = {}
    for k in crm:
        crm_names[_norm_name(k["full_name"])] = crm_names.get(_norm_name(k["full_name"]), 0) + 1
    email_hits, name_hits = [], []
    for k in crm:
        if k["contact_id"] in have:
            continue
        addrs = [k.get("primary_email") or ""] + str(k.get("other_emails") or "").split(",")
        phone = next((by_email[a.strip().lower()] for a in addrs if a.strip().lower() in by_email), "")
        if phone:
            email_hits.append({"contact_id": k["contact_id"], "full_name": k["full_name"], "phone": phone})
            continue
        n = _norm_name(k["full_name"])
        if n and len(n.split()) >= 2 and len(by_name.get(n, [])) == 1 and crm_names.get(n) == 1:
            name_hits.append({"contact_id": k["contact_id"], "full_name": k["full_name"],
                              "phone": by_name[n][0]})
    if apply:
        now = webdb.now_iso()
        with webdb._conn() as c:
            for h in email_hits:
                c.execute("INSERT OR IGNORE INTO contact_phones (contact_id, phone, updated_by, updated_at) "
                          "VALUES (?,?,?,?)", (h["contact_id"], h["phone"], user, now))
        webdb.log_change("contacts", "", "phone-backfill", user,
                         [{"field": "phone", "old": "", "new": f"{len(email_hits)} set from own contacts"}])
    return {"applied": bool(apply), "by_email": email_hits, "by_name_unapplied": name_hits,
            "address_book_with_phones": len(mine)}


# ---- WhatsApp links for the connector (Dec 2026) -----------------------------------------------
# The Avanti connector's crm_query refuses contact_phones outright, because it cannot tell an admin
# from anyone else. This is the one way a chat reaches a phone: the connector's crm_whatsapp_link
# tool calls it over the agent bridge as the signed-in person, and the CRM applies its own admin
# rule (server._is_admin, the same check as getContactPhone). It hands back wa.me links, built
# here so number cleaning and URL encoding have one owner.
WA_MAX_CONTACTS = 50
WA_MAX_MESSAGE = 2000


def _wa_number(phone: str, default_cc: str) -> tuple[str, str]:
    """(digits for wa.me, "") or ("", why not). wa.me wants the full international number,
    digits only. '+…' and '00…' are international; 11 to 15 digits not starting with 0 are taken
    to carry their country code (919000000547); anything shorter, or with a leading trunk 0, is a
    national number and needs `default_cc` — a guess between +91 and +1 would message a stranger."""
    p = _clean(phone)
    digits = re.sub(r"\D", "", p)
    if p.startswith("+"):
        full = digits
    elif digits.startswith("00"):
        full = digits[2:]
    elif digits.startswith("0") or len(digits) <= 10:
        if not default_cc:
            return "", "no country code on this number (pass default_country_code, e.g. 91 or 1)"
        full = default_cc + digits.lstrip("0")
    else:
        full = digits
    if not 8 <= len(full) <= 15:
        return "", "not a valid international number"
    return full, ""


def agentWhatsappLinks(user, contact_ids, message="", default_country_code=""):
    """WhatsApp (wa.me) links to contacts, recipient and message filled in. Any CRM editor
    (8 Dec 2026: "FR should be able to WA any contact"); reading the bare number on the
    website stays admin-only. `message` may use {name} for the contact's
    goes_by (else first name). Numbers stored without a country code are skipped unless
    default_country_code (digits, e.g. "91") is given. Returns one entry per contact id, with a
    link per stored number."""
    import server  # late: server imports this module
    from urllib.parse import quote
    from apierrors import Forbidden, UserError
    if not server._is_editor(user):   # FR may WhatsApp any contact (8 Dec 2026); viewers may not
        raise Forbidden("Only a CRM editor can make WhatsApp links")
    if isinstance(contact_ids, str):
        contact_ids = [contact_ids]
    ids = list(dict.fromkeys(str(x or "").strip() for x in (contact_ids or []) if str(x or "").strip()))
    if not ids:
        raise UserError("Give at least one contact_id (C-...)")
    if len(ids) > WA_MAX_CONTACTS:
        raise UserError(f"At most {WA_MAX_CONTACTS} contacts per call")
    message = str(message or "")
    if len(message) > WA_MAX_MESSAGE:
        raise UserError(f"Message is over {WA_MAX_MESSAGE} characters")
    cc = re.sub(r"\D", "", str(default_country_code or ""))
    if str(default_country_code or "").strip() and not 1 <= len(cc) <= 3:
        raise UserError("default_country_code is 1 to 3 digits, e.g. 91 or 1")
    ensure_table()
    marks = ",".join("?" * len(ids))
    with webdb._conn() as c:
        people = {r["contact_id"]: dict(r) for r in c.execute(
            f"SELECT contact_id, full_name, goes_by, archived FROM contacts WHERE contact_id IN ({marks})", ids)}
        phones = dict(c.execute(
            f"SELECT contact_id, phone FROM contact_phones WHERE contact_id IN ({marks})", ids).fetchall())
    out = []
    for cid in ids:
        k = people.get(cid)
        if not k:
            out.append({"contact_id": cid, "error": "no such contact"})
            continue
        name = (k.get("goes_by") or "").strip() or (k.get("full_name") or "").strip().split(" ")[0]
        text = message.replace("{name}", name)
        entry = {"contact_id": cid, "full_name": k.get("full_name") or "", "greeting_name": name,
                 "archived": str(k.get("archived") or "") == "1", "links": [], "skipped": []}
        for p in [x for x in normalize(phones.get(cid, "")).split(", ") if x]:
            num, why = _wa_number(p, cc)
            if why:
                entry["skipped"].append({"phone": p, "why": why})
            else:
                entry["links"].append({"phone": p, "url": f"https://wa.me/{num}"
                                       + (f"?text={quote(text, safe='')}" if text else "")})
        if not entry["links"] and not entry["skipped"]:
            entry["error"] = "no phone number on file"
        out.append(entry)
    return {"contacts": out, "with_links": sum(1 for e in out if e.get("links"))}
