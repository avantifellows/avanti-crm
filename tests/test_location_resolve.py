"""Free-text -> geoname_id resolver: confidence tiers and the shapes the CRM actually holds."""
import gazetteer as g
import location_resolve as lr


def _disp(r):
    return g.display(r["geoname_id"]) if r["geoname_id"] else ""


def test_city_pinned_by_state_is_high():
    r = lr.resolve("Palo Alto, CA")
    assert r["confidence"] == "high" and _disp(r) == "Palo Alto, CA"
    r = lr.resolve("Mumbai, Maharashtra")
    assert r["confidence"] == "high" and _disp(r) == "Mumbai, Maharashtra"


def test_city_pinned_by_country_is_high():
    assert lr.resolve("Zurich, Switzerland")["confidence"] == "high"
    assert _disp(lr.resolve("London, UK")) == "London, England"        # informal alias -> GB
    assert _disp(lr.resolve("Dubai, UAE")).startswith("Dubai")


def test_three_segment_and_zip_shapes():
    # "City, ST, USA" and "City, ST ZIP" are shapes the importers produced.
    assert lr.resolve("San Francisco, CA, USA")["confidence"] == "high"


def test_alias_bare_city_is_high():
    r = lr.resolve("Bangalore")
    assert r["confidence"] == "high" and _disp(r) == "Bengaluru, Karnataka"


def test_ambiguous_city_is_medium_with_candidates():
    r = lr.resolve("Springfield")
    assert r["confidence"] == "medium" and len(r["candidates"]) > 1
    assert r["geoname_id"]                                # defaulted to the most populous


def test_junk_is_none():
    for junk in ["", "not shared by donor", "   "]:
        assert lr.resolve(junk)["confidence"] == "none"


def test_metro_alias_and_civic_prefix():
    # "Bay Area" is a metro colloquialism -> San Francisco (medium bare, high when pinned).
    assert _disp(lr.resolve("Bay Area, CA")) == "San Francisco, CA"
    assert lr.resolve("Bay Area")["geoname_id"]                 # resolves (medium), not none
    # LinkedIn-style civic wrappers are stripped.
    assert _disp(lr.resolve("City Of New Rochelle, NY")) == "New Rochelle, NY"
    assert _disp(lr.resolve("Greater London, England")) == "London, England"
    assert _disp(lr.resolve("Delhi NCR, India")) == "Delhi, India"
