"""Postal-code → 'City, ST ZIP' helper, used wherever we ingest a ZIP
but no city/state (Benevity donors who opt out of sharing address;
Bonterra/Fidelity ack rows with sparse Acknowledgement City data; etc.).

Backed by pgeocode (downloads a country's postal database to
~/.cache/pgeocode on first call, then offline). Cached per country
in-process via _NOMINATIM. Returns "" on miss.

Country inference: defaults to US for 5-digit / 4-digit numeric ZIPs,
falls back to passed country code if given.
"""
from __future__ import annotations

import re

_NOMINATIM: dict[str, object] = {}


def _nom(country: str):
    country = country.upper()
    n = _NOMINATIM.get(country)
    if n is None:
        try:
            import pgeocode
            n = pgeocode.Nominatim(country)
        except Exception:
            n = False  # mark as unusable so we don't retry
        _NOMINATIM[country] = n
    return n


def lookup(postal_code: str, country: str = "US") -> str:
    """Returns 'City, ST 12345' (US) / 'City, State, ZIP' (other) / "" on miss.

    Anchors: only digits-and-hyphens (US ZIP+4) or a single-token
    alphanumeric postcode get queried; other inputs return "".
    Leading-zero ZIPs are restored when the raw input is 3-4 digits.
    """
    z = (postal_code or "").strip()
    if not z:
        return ""
    # Strip ZIP+4 suffix for US lookups.
    if country.upper() == "US":
        z = z.split("-", 1)[0]
        if z.isdigit():
            if len(z) == 4:
                z = "0" + z
            elif len(z) == 3:
                z = "00" + z
            if len(z) != 5:
                return ""
    if not re.match(r"^[A-Za-z0-9 \-]+$", z):
        return ""
    n = _nom(country)
    if not n:
        return ""
    try:
        rec = n.query_postal_code(z)
    except Exception:
        return ""
    # pgeocode returns a pandas Series with NaN on miss.
    city = _s(rec.get("place_name"))
    state_code = _s(rec.get("state_code"))
    state_name = _s(rec.get("state_name"))
    if not city:
        return ""
    # Some country files (notably IN) glue several locality names with
    # commas into place_name; just keep the first.
    city = city.split(",", 1)[0].strip()
    if country.upper() == "US":
        return f"{city}, {state_code or state_name} {z}".strip()
    state = state_name or state_code
    if state:
        return f"{city}, {state} {z}"
    return f"{city} {z}"


def _s(v) -> str:
    if v is None:
        return ""
    try:
        import math
        if isinstance(v, float) and math.isnan(v):
            return ""
    except Exception:
        pass
    return str(v).strip()


if __name__ == "__main__":
    import sys
    for arg in sys.argv[1:]:
        print(arg, "→", lookup(arg))
