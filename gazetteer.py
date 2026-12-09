"""The GeoNames city gazetteer the CRM stores locations against — loaded once, in memory.

WHY THIS EXISTS. Location used to be free text (contacts/accounts/events), entered a dozen
ways ("Bay Area, CA, USA", "Bay Area", "Mumbai, Maharashtra", "not shared by donor") and
papered over with string surgery. The CRM now stores a stable GeoNames `geoname_id` per
record and resolves everything human-readable — city, region, country, lat/lon — from this
module at read time, so there is ONE source of truth and no denormalised copy to drift.

DATA. `data/sources/geonames_cities.tsv.gz` (world cities pop>=15k + India pop>=5k top-up,
trimmed by scripts/build_gazetteer.py), plus admin1-code->region and country-code->name
side files. GeoNames is CC-BY 4.0 (https://www.geonames.org/) — attribution is in the file
headers, the README and the in-app Learn page. The dump is offline and shipped with the app:
no external geocoding API, no billing (the lean-infra path chosen 2026-09-19).

The `asciiname` column was dropped to keep the gzip comfortably under the 1 MB-in-git rule;
search folds `name` at load instead (GeoNames `name` is Latin for the cities we carry).
"""
from __future__ import annotations

import csv
import gzip
import os
import threading
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
_CITIES = os.path.join(HERE, "data", "sources", "geonames_cities.tsv.gz")
_ADMIN1 = os.path.join(HERE, "data", "sources", "geonames_admin1.tsv")
_COUNTRIES = os.path.join(HERE, "data", "sources", "geonames_countries.tsv")

_lock = threading.Lock()
_loaded = False
_BY_ID: dict[str, dict] = {}          # geoname_id -> {name, admin1_code, country, lat, lon, pop}
_ADMIN1_NAME: dict[str, str] = {}     # "US.NY" -> "New York"
_COUNTRY_NAME: dict[str, str] = {}    # "US" -> "United States"
_ORDER: list[str] = []               # geoname_ids, population desc (search rank baseline)
_FOLDED: list[tuple] = []            # (folded_name, geoname_id), in _ORDER order


# Common alternate / former city spellings, folded. GeoNames keeps these in its multi-MB
# `alternatenames` column, which we drop for size — but donors type "Bangalore", not
# "Bengaluru". A curated map covers the renames that actually occur in this data; a search or
# a backfill hitting one is redirected to the canonical name. Extend as gaps surface.
_ALIASES = {
    "bangalore": "bengaluru", "bombay": "mumbai", "calcutta": "kolkata",
    "madras": "chennai", "poona": "pune", "gurgaon": "gurugram",
    "baroda": "vadodara", "trivandrum": "thiruvananthapuram", "cochin": "kochi",
    "mysore": "mysuru", "mangalore": "mangaluru", "pondicherry": "puducherry",
    "gauhati": "guwahati", "simla": "shimla", "benares": "varanasi",
    "new york": "new york city", "nyc": "new york city", "sf": "san francisco",
    "bengaluru": "bengaluru",
    # Metros / colloquial areas people write where a single city is meant.
    "bay area": "san francisco", "sf bay area": "san francisco",
    "silicon valley": "san jose", "delhi ncr": "delhi", "ncr": "delhi",
    "greater london": "london", "geneva metropolitan area": "geneva",
}


def fold(s: str) -> str:
    """Accent/case-fold for search matching — 'Zürich' -> 'zurich', 'São Paulo' -> 'sao paulo'."""
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).strip().lower()


def _read_tsv(path):
    with open(path, encoding="utf-8") as f:
        r = csv.reader((ln for ln in f if not ln.startswith("#")), delimiter="\t")
        next(r, None)  # header
        yield from r


def _load():
    global _loaded
    if _loaded:
        return
    with _lock:
        if _loaded:
            return
        for code, name in _read_tsv(_ADMIN1):
            _ADMIN1_NAME[code] = name
        for code, name in _read_tsv(_COUNTRIES):
            _COUNTRY_NAME[code] = name
        with gzip.open(_CITIES, "rt", encoding="utf-8") as f:
            r = csv.reader((ln for ln in f if not ln.startswith("#")), delimiter="\t")
            next(r, None)  # header
            for gid, name, adm1, cc, lat, lon, pop in r:
                _BY_ID[gid] = {"name": name, "admin1_code": adm1, "country": cc,
                               "lat": lat, "lon": lon, "pop": int(pop or 0)}
                _ORDER.append(gid)            # file is already population-desc
                _FOLDED.append((fold(name), gid))
        _loaded = True


def _region_name(rec: dict) -> str:
    """The state/province name for a record; '' when unknown."""
    return _ADMIN1_NAME.get("%s.%s" % (rec["country"], rec["admin1_code"]), "")


def country_name(cc: str) -> str:
    return _COUNTRY_NAME.get(cc or "", cc or "")


def exists(geoname_id) -> bool:
    _load()
    return str(geoname_id or "") in _BY_ID


def by_id(geoname_id) -> dict:
    """Structured fields for a geoname_id: {geoname_id, city, admin1, admin1_code, country,
    country_name, lat, lon}. Empty dict for an unknown/blank id."""
    _load()
    rec = _BY_ID.get(str(geoname_id or ""))
    if not rec:
        return {}
    return {"geoname_id": str(geoname_id), "city": rec["name"],
            "admin1": _region_name(rec), "admin1_code": rec["admin1_code"],
            "country": rec["country"], "country_name": country_name(rec["country"]),
            "lat": rec["lat"], "lon": rec["lon"]}


def display(geoname_id) -> str:
    """Human 'City, Region' for a stored id — the string every legacy consumer still reads.
    US -> 'City, ST' (admin1 code IS the postal abbrev); other with a state -> 'City, State';
    otherwise -> 'City, Country'. '' for an unknown id."""
    _load()
    rec = _BY_ID.get(str(geoname_id or ""))
    if not rec:
        return ""
    city = rec["name"]
    if rec["country"] == "US" and rec["admin1_code"]:
        return "%s, %s" % (city, rec["admin1_code"])
    region = _region_name(rec)
    if region and region.lower() != city.lower():
        return "%s, %s" % (city, region)
    return "%s, %s" % (city, country_name(rec["country"]))


def label(geoname_id) -> str:
    """Picker label — display plus the country for disambiguation ('Springfield, IL · United
    States'). Country is dropped when it is already the display's tail (non-state places)."""
    _load()
    d = display(geoname_id)
    rec = _BY_ID.get(str(geoname_id or ""))
    if not rec or not d:
        return d
    cn = country_name(rec["country"])
    return d if d.endswith(cn) else "%s · %s" % (d, cn)


def region_of(geoname_id) -> str:
    """Coarse grouping for the list filters: the state/province, else the country. Keyed on the
    id, so it never suffers the name-collision problem the old _REGION_CITIES string map did.
    (Metro grouping — 'Bay Area' spanning several cities — is layered on in a later phase.)"""
    _load()
    rec = _BY_ID.get(str(geoname_id or ""))
    if not rec:
        return ""
    return _region_name(rec) or country_name(rec["country"])


def find(city: str, country: str = "", admin1_code: str = "") -> list[str]:
    """geoname_ids whose name folds to `city` exactly, optionally filtered to a country and/or
    admin1 code, population-desc. The resolver's primitive (search is for humans typing)."""
    _load()
    cf = _ALIASES.get(fold(city), fold(city))
    if not cf:
        return []
    out = []
    for name_f, gid in _FOLDED:
        if name_f != cf:
            continue
        rec = _BY_ID[gid]
        if country and rec["country"] != country:
            continue
        if admin1_code and rec["admin1_code"] != admin1_code:
            continue
        out.append(gid)
    return out


# Informal country names/codes people actually type but that are not the ISO2 or the official
# GeoNames name — mapped to ISO2 so a resolve of "London, UK" pins Britain, not Ontario.
_COUNTRY_ALIASES = {
    "uk": "GB", "u.k.": "GB", "england": "GB", "scotland": "GB", "wales": "GB",
    "northern ireland": "GB", "britain": "GB", "great britain": "GB",
    "usa": "US", "u.s.a.": "US", "u.s.": "US", "america": "US",
    "uae": "AE", "u.a.e.": "AE",
}


def country_code_of(name: str) -> str:
    """ISO2 for a country NAME (case-insensitive), '' if unknown. Reverse of country_name,
    plus the informal aliases people type ('UK' -> GB, 'USA' -> US)."""
    _load()
    nf = fold(name)
    if nf in _COUNTRY_ALIASES:
        return _COUNTRY_ALIASES[nf]
    for cc, cn in _COUNTRY_NAME.items():
        if fold(cn) == nf:
            return cc
    return ""


def view(geoname_id, note="", fallback="") -> dict:
    """The location fields a list/detail row emits, from a stored geoname_id. Resolves the
    display string, region (for filters), country, city and lat/lon in one shot. Falls back to
    the legacy free-text `fallback` (the old `location` column) for a row not yet backfilled,
    so a partly-migrated table still renders. `note` is the optional free-text nuance.

    {location, region, city, admin1, country, country_name, lat, lon, geoname_id, location_note}
    """
    d = by_id(geoname_id)
    if d:
        return {"location": display(geoname_id), "region": region_of(geoname_id),
                "city": d["city"], "admin1": d["admin1"], "country": d["country"],
                "country_name": d["country_name"], "lat": d["lat"], "lon": d["lon"],
                "geoname_id": str(geoname_id), "location_note": note or ""}
    fb = (fallback or "").strip()
    return {"location": fb or (note or ""), "region": "", "city": "", "admin1": "",
            "country": "", "country_name": "", "lat": "", "lon": "",
            "geoname_id": "", "location_note": note or ""}


def search(q: str, limit: int = 20) -> list[dict]:
    """Type-ahead over the gazetteer: prefix matches first, then substring, each already in
    population order. Returns [{value: geoname_id, label}] — the shape the picker wants."""
    _load()
    qf = fold(q)
    if not qf:
        return []
    qf = _ALIASES.get(qf, qf)
    prefix, sub = [], []
    for name_f, gid in _FOLDED:
        if name_f.startswith(qf):
            prefix.append(gid)
        elif qf in name_f:
            sub.append(gid)
        if len(prefix) >= limit:
            break
    ids = (prefix + sub)[:limit]
    return [{"value": gid, "label": label(gid)} for gid in ids]


def searchLocations(user, q="", limit=20):
    """RPC: type-ahead for the location picker. Read-only."""
    return {"results": search(q or "", int(limit or 20))}
