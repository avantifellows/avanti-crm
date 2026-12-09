#!/usr/bin/env python3
"""Build the trimmed GeoNames gazetteer the CRM ships with (dev-only, not run in prod).

Source: the public GeoNames dumps (CC-BY 4.0, https://download.geonames.org/export/dump/).
  cities15000.zip   world cities, population >= 15,000 (~34k rows) — the global base
  cities5000.zip    population >= 5,000 (~70k rows) — used ONLY to top up India, whose
                    donors list tier-2/3 towns that the 15k threshold drops
  admin1CodesASCII.txt   admin1 code ("US.CA") -> region/state name

Output (committed to data/sources/, both well under the 1 MB-in-git rule):
  geonames_cities.tsv.gz   geonameid,name,asciiname,admin1_code,country_code,lat,lon,population
  geonames_admin1.tsv      admin1_code<TAB>name

Usage: download the three source files, then
    ./venv/bin/python scripts/build_gazetteer.py <src_dir> [out_dir]
The trimmed output is what gazetteer.py loads at runtime; the raw dumps are never shipped.
"""
import csv
import gzip
import os
import sys

# GeoNames "geoname" table column positions (see the dump readme).
GID, NAME, LAT, LON, CC, ADM1, POP = 0, 1, 4, 5, 8, 10, 14
COLS = ["geonameid", "name", "admin1_code", "country_code", "lat", "lon", "population"]


def _rows(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) > POP:
                yield p


def build(src_dir, out_dir):
    seen, out = set(), []
    # World base: every cities15000 row. India top-up: cities5000 rows in IN not already in.
    for fname, only_in in (("cities15000.txt", False), ("cities5000.txt", True)):
        for p in _rows(os.path.join(src_dir, fname)):
            if only_in and p[CC] != "IN":
                continue
            gid = p[GID]
            if gid in seen:
                continue
            seen.add(gid)
            out.append([gid, p[NAME], p[ADM1], p[CC], p[LAT], p[LON], p[POP] or "0"])
    out.sort(key=lambda r: -int(r[6]))          # population desc — search ranking baseline

    cities = os.path.join(out_dir, "geonames_cities.tsv.gz")
    with gzip.open(cities, "wt", encoding="utf-8", newline="") as f:
        f.write("# GeoNames cities, CC-BY 4.0 (https://www.geonames.org/). Trimmed by scripts/build_gazetteer.py.\n")
        w = csv.writer(f, delimiter="\t")
        w.writerow(COLS)
        w.writerows(out)

    admin1 = os.path.join(out_dir, "geonames_admin1.tsv")
    with open(admin1, "w", encoding="utf-8", newline="") as f:
        f.write("# GeoNames admin1 codes, CC-BY 4.0 (https://www.geonames.org/).\n")
        w = csv.writer(f, delimiter="\t")
        w.writerow(["admin1_code", "name"])
        # admin1CodesASCII columns: code, name, asciiname, geonameid (4 cols, not the geoname table)
        with open(os.path.join(src_dir, "admin1CodesASCII.txt"), encoding="utf-8") as af:
            for line in af:
                q = line.rstrip("\n").split("\t")
                if len(q) >= 2:
                    w.writerow([q[0], q[1]])

    countries = os.path.join(out_dir, "geonames_countries.tsv")
    with open(countries, "w", encoding="utf-8", newline="") as f:
        f.write("# GeoNames countryInfo, CC-BY 4.0 (https://www.geonames.org/).\n")
        w = csv.writer(f, delimiter="\t")
        w.writerow(["country_code", "name"])
        with open(os.path.join(src_dir, "countryInfo.txt"), encoding="utf-8") as cf:
            for line in cf:
                if line.startswith("#"):
                    continue
                q = line.rstrip("\n").split("\t")
                if len(q) > 4 and q[0] and q[4]:
                    w.writerow([q[0], q[4]])   # ISO2, country name

    print("wrote %d cities -> %s (%d bytes)" % (len(out), cities, os.path.getsize(cities)))
    print("wrote admin1 -> %s (%d bytes)" % (admin1, os.path.getsize(admin1)))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: build_gazetteer.py <src_dir> [out_dir]")
    build(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "data/sources")
