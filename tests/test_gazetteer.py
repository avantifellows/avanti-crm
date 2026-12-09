"""The GeoNames gazetteer: load, canonical display, search ranking, size + attribution."""
import gzip
import os

import gazetteer as g

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CITIES = os.path.join(HERE, "data", "sources", "geonames_cities.tsv.gz")


def test_loads_all_three_sources():
    g._load()
    assert len(g._BY_ID) > 30000          # world 15k + India 5k top-up
    assert g._ADMIN1_NAME.get("US.NY") == "New York"
    assert g._ADMIN1_NAME.get("IN.16") == "Maharashtra"
    assert g._COUNTRY_NAME.get("US") == "United States"


def test_display_is_canonical():
    ny = g.search("new york city", 1)[0]["value"]
    assert g.display(ny) == "New York City, NY"          # US -> City, ST (admin1 code)
    mum = g.search("mumbai", 1)[0]["value"]
    assert g.display(mum) == "Mumbai, Maharashtra"        # non-US with a state
    assert g.display("") == "" and g.display("nope") == ""


def test_search_prefix_ranks_by_population():
    # "New York City" (pop ~8M) must lead a "new york" search over lesser matches.
    res = g.search("new york", 5)
    assert res and g.display(res[0]["value"]) == "New York City, NY"
    assert all("value" in r and "label" in r for r in res)


def test_search_handles_aliases_and_accents():
    assert g.display(g.search("bangalore", 1)[0]["value"]) == "Bengaluru, Karnataka"
    assert g.display(g.search("bombay", 1)[0]["value"]) == "Mumbai, Maharashtra"
    assert "Zürich" in g.search("zurich", 1)[0]["label"]   # accent-folded match


def test_by_id_and_region():
    ny = g.search("new york city", 1)[0]["value"]
    d = g.by_id(ny)
    assert d["city"] == "New York City" and d["admin1_code"] == "NY" and d["country"] == "US"
    assert d["lat"] and d["lon"]
    assert g.region_of(ny) == "New York"                  # state, keyed by id (no collisions)


def test_searchLocations_rpc_shape():
    out = g.searchLocations("u", "mumbai")
    assert out["results"] and out["results"][0]["value"]


def test_file_under_one_mb_and_attributed():
    # The 1 MB-in-git rule. If this ever fails, trim harder or move to GCS + manifest.
    assert os.path.getsize(CITIES) < 1_000_000
    with gzip.open(CITIES, "rt", encoding="utf-8") as f:
        assert "CC-BY" in f.readline()                    # attribution in the header
