"""Grant page navigation (apps_script/modules/grant_sections.js): renderGrant must wrap its
middle cards in collapsible sections, render the chip strip, and initialise after setView —
otherwise the chips are empty and the rail is not capped (People falls off the screen again)."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
MODULE = (ROOT / "apps_script" / "modules" / "grant_sections.js").read_text()


def _render_grant():
    start = PREVIEW.index("function renderGrant(")
    end = PREVIEW.index("// ----- Account detail -----", start)
    return PREVIEW[start:end]


def test_module_exports_what_render_grant_uses():
    for fn in ("_gSec", "_gSecStrip", "_gSecInit", "_gSecToggle", "_gSecJump", "_gSecAll", "_gSecJumpRail"):
        assert f"window.{fn}=" in MODULE, fn


def test_render_grant_wires_sections_strip_and_rail():
    src = _render_grant()
    assert "_gSecStrip()" in src
    assert 'id="gMain"' in src and 'id="gRail"' in src
    assert src.index("setView(h)") < src.index("_gSecInit()")
    keys = re.findall(r"_gSec\('([a-z]+)'", src)
    assert len(keys) == len(set(keys)), "section keys must be unique"
    for k in ("funds", "lines", "projection", "docs", "mou", "notes", "ai", "comms", "reporting", "meetings"):
        assert k in keys, k


def test_long_readonly_cards_default_collapsed():
    src = _render_grant()
    for k in ("lines", "projection", "ai"):
        assert re.search(r"_gSec\('" + k + r"'[^\n]*closed:true", src), k


def test_storage_access_is_guarded():
    # A blocked localStorage (private window, blocked site data) must not break the page.
    uses = [ln for ln in MODULE.splitlines() if "localStorage." in ln]
    assert uses and all("try{" in ln for ln in uses)


FIT = (ROOT / "apps_script" / "modules" / "fit_rail.js").read_text()


def test_both_detail_rails_fit_the_window():
    """Grant and account rails are marked data-fit-rail and fitted after render, or their last
    card (People / Institution) falls off-screen on a short page."""
    assert "window._fitRails=" in FIT and "window._fitRailsNow=" in FIT
    assert 'id="gRail" data-fit-rail' in _render_grant()
    start = PREVIEW.index("function _drawDonor(")
    donor = PREVIEW[start:PREVIEW.index("// ----- Contacts list -----", start)]
    assert "data-fit-rail" in donor
    assert donor.rindex("setView(h)") < donor.rindex("_fitRails()")


KEEP = (ROOT / "apps_script" / "modules" / "keep_place.js").read_text()


def test_card_actions_refresh_in_place():
    """Marking a report done (and the other reporting/meeting actions) must not jump the page
    back to the top: they refresh with _routeKeep, and setView honours _keepPlace."""
    assert "window._routeKeep=" in KEEP and "window._keepPlace=" in KEEP
    sv = PREVIEW[PREVIEW.index("function setView("):]
    assert "_keepPlace()" in sv[:sv.index("\n}") if "\n}" in sv else 400]
    for fn in ("function _rtStatus(", "function _rtDelete(", "function _rtDeleteSeries(", "function _mtgStatus("):
        rest = PREVIEW[PREVIEW.index(fn):]
        body = rest[:rest.index("\nfunction ", 1)]        # up to the next top-level function
        assert "_routeKeep()" in body and "route()" not in body.replace("_routeKeep()", ""), fn
