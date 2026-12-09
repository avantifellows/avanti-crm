"""Fuzzy free-text location -> GeoNames geoname_id, for the one-time backfill and for importers.

The gazetteer (gazetteer.py) is the data; this is the matcher that turns the CRM's historical
free text — "Palo Alto, CA", "Mumbai, Maharashtra", "London, UK", "Bay Area", "Bangalore" —
into a stable id. It reuses webdb._US_STATES for the US-state code/name handling.

resolve(text) -> {"geoname_id", "confidence", "candidates"} where confidence is:
  high    an unambiguous match (city pinned by a state/country, or a globally unique city) —
          the backfill auto-applies these.
  medium  a real match but ambiguous (city name in several places) — defaulted to the most
          populous, with the alternatives in `candidates` for a human to confirm.
  none    nothing matched — the caller parks the original text in a note and flags it.
"""
from __future__ import annotations

import webdb
import gazetteer
import re as _re

# LinkedIn-style civic wrappers people never mean literally: "City Of New Rochelle" -> "New
# Rochelle", "Greater London" -> "London", "Pune Metropolitan Area" -> "Pune".
_CIVIC_PREFIX = _re.compile(r"^(?:city|town|village|township|borough|municipality)\s+of\s+", _re.I)
_METRO_SUFFIX = _re.compile(r"\s+(?:metropolitan\s+area|metro\s+area)$", _re.I)


def _strip_civic(city: str) -> str:
    c = _CIVIC_PREFIX.sub("", (city or "").strip())
    c = _re.sub(r"^greater\s+", "", c, flags=_re.I)
    c = _METRO_SUFFIX.sub("", c)
    return c.strip()


def _split(text: str):
    """('city', 'region-or-country hint') from a 'City, X, Y' string — last segment is the hint."""
    parts = [p.strip() for p in (text or "").split(",") if p.strip()]
    if not parts:
        return "", ""
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[-1]


def _us_state_code(hint: str) -> str:
    """A US state code from a hint that is either a 2-letter code or a full state name."""
    h = (hint or "").strip()
    if len(h) == 2 and h.upper() in set(webdb._US_STATES.values()):
        return h.upper()
    return webdb._US_STATES.get(h.lower(), "")


def _result(gids, confidence):
    if not gids:
        return {"geoname_id": "", "confidence": "none", "candidates": []}
    # gids come population-desc from the gazetteer; default to the top, keep the rest as options.
    conf = confidence if len(gids) == 1 else "medium"
    cands = [{"value": g, "label": gazetteer.label(g)} for g in gids[:6]]
    return {"geoname_id": gids[0], "confidence": conf, "candidates": cands}


def resolve(text: str) -> dict:
    text = (text or "").strip()
    if not text:
        return {"geoname_id": "", "confidence": "none", "candidates": []}
    city, hint = _split(text)
    city = _strip_civic(city)
    if not city:
        return {"geoname_id": "", "confidence": "none", "candidates": []}

    # 1. city pinned by a US state (code or name)
    code = _us_state_code(hint)
    if code:
        hit = gazetteer.find(city, country="US", admin1_code=code)
        if hit:
            return _result(hit, "high")

    # 2. city pinned by a country (name or ISO2)
    if hint:
        cc = gazetteer.country_code_of(hint) or (hint.upper() if len(hint) == 2 else "")
        if cc:
            hit = gazetteer.find(city, country=cc)
            if hit:
                return _result(hit, "high")

    # 3. city pinned by an admin1/state NAME in any country (e.g. "Mumbai, Maharashtra")
    if hint:
        by_admin = [g for g in gazetteer.find(city)
                    if gazetteer.by_id(g).get("admin1", "").lower() == hint.lower()]
        if by_admin:
            return _result(by_admin, "high")

    # 4. city alone — unique folded name is high, otherwise medium (defaulted to most populous)
    hit = gazetteer.find(city)
    if hit:
        return _result(hit, "high" if len(hit) == 1 else "medium")

    return {"geoname_id": "", "confidence": "none", "candidates": []}


def coerce(value: str) -> dict:
    """Normalise a location field value for storage: {"geoname_id", "note"}.

    A blank clears it; a value that is already a valid gazetteer id is kept; anything else is
    free text that gets resolved — a high/medium hit yields the id, an unmatched string comes
    back as `note` so the caller can park it in location_note rather than lose it. This is the
    one place saveRecord / setInlineField and the importers agree on what a stored location is."""
    import gazetteer
    v = str(value or "").strip()
    if not v or gazetteer.exists(v):
        return {"geoname_id": v, "note": ""}
    r = resolve(v)
    return {"geoname_id": r["geoname_id"], "note": "" if r["geoname_id"] else v}


# --- one-time backfill of the legacy free-text `location` -> structured geoname_id -----------
# The three entities that carry a location, and their key columns.
_LOC_TABLES = (("accounts", "account_id"), ("contacts", "contact_id"), ("events", "event_id"))


def backfill(dry_run: bool = False) -> dict:
    """Resolve the legacy free-text `location` on every contact/account/event into a geoname_id.

    Per row (only rows NOT yet processed — geoname_id empty AND loc_review empty, so a re-run
    just picks up newly-imported free text and never re-touches a decided row):
      high   -> set geoname_id, leave loc_review empty (done, trusted).
      medium -> set geoname_id (best guess) AND loc_review='1' (queued to confirm).
      none   -> park the original string in location_note (if empty) and loc_review='1'.
    The old `location` column is left intact throughout (dual-read). dry_run counts only.

    Returns {table: {resolved, review, none, scanned}} — the numbers to eyeball on staging
    against a backup before this is trusted on prod.
    """
    import webdb
    out = {}
    for table, keycol in _LOC_TABLES:
        r = {"resolved": 0, "review": 0, "none": 0, "scanned": 0}
        for row in webdb.rows(table):
            if str(row.get("geoname_id") or "").strip() or str(row.get("loc_review") or "").strip():
                continue                                   # already decided — idempotent
            text = str(row.get("location") or "").strip()
            if not text:
                continue
            r["scanned"] += 1
            res = resolve(text)
            gid, conf = res["geoname_id"], res["confidence"]
            if conf == "high":
                fields = {"geoname_id": gid}
                r["resolved"] += 1
            elif conf == "medium":
                fields = {"geoname_id": gid, "loc_review": "1"}
                r["review"] += 1
            else:
                fields = {"loc_review": "1"}
                if not str(row.get("location_note") or "").strip():
                    fields["location_note"] = text
                r["none"] += 1
            if not dry_run:
                webdb.update_fields(table, keycol, row[keycol], fields)
        out[table] = r
    return out


def unresolved(limit_per_table: int = 500) -> dict:
    """The review worklist: rows flagged loc_review='1' (a medium guess to confirm, or an
    unmatched string), each with the original text and resolve() candidates for one-click assign."""
    import webdb
    out = {}
    for table, keycol in _LOC_TABLES:
        items = []
        for row in webdb.rows(table, "IFNULL(loc_review,'') <> ''"):
            text = str(row.get("location") or row.get("location_note") or "").strip()
            res = resolve(text) if text else {"geoname_id": "", "confidence": "none", "candidates": []}
            items.append({"id": row[keycol],
                          "name": row.get("account_name") or row.get("full_name") or row.get("name") or "",
                          "text": text,
                          "current": row.get("geoname_id") or "",
                          "confidence": res["confidence"],
                          "candidates": res["candidates"]})
            if len(items) >= limit_per_table:
                break
        out[table] = items
    return out
