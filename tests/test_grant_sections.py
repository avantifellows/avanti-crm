"""Grant page navigation (apps_script/modules/grant_sections.js): renderGrant
(apps_script/modules/grant_page.js) must wrap every section in a collapsible _gSec, render the
chip strip, and initialise after setView, or the chips are empty. Since 18 Dec 2026 the page is
one column: Issues and tasks first, then Details (the old right rail), and no rail."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
MODULE = (ROOT / "apps_script" / "modules" / "grant_sections.js").read_text()
PAGE = (ROOT / "apps_script" / "modules" / "grant_page.js").read_text()


def _render_grant():
    start = PAGE.index("function renderGrant(")
    return PAGE[start:]


def test_module_exports_what_render_grant_uses():
    for fn in ("_gSec", "_gSecStrip", "_gSecInit", "_gSecToggle", "_gSecJump", "_gSecAll"):
        assert f"window.{fn}=" in MODULE, fn


def test_render_grant_wires_sections_strip_and_rail():
    src = _render_grant()
    assert "_gSecStrip()" in src
    assert 'id="gMain"' in src and 'id="gRail"' not in src, "one column: no right rail"
    assert src.index("setView(h)") < src.index("_gSecInit()")
    keys = re.findall(r"_gSec\('([a-z]+)'", src)
    assert len(keys) == len(set(keys)), "section keys must be unique"
    for k in ("tasks", "details", "funds", "lines", "projection", "docs", "mou", "notes", "ai", "comms", "reporting", "meetings"):
        assert k in keys, k
    # Issues and tasks first, then Details; the MoU summary at the bottom (Akshay, 18 Dec 2026).
    assert keys[:2] == ["tasks", "details"] and keys[-1] == "mou", keys


def test_grant_page_links_clearly_to_its_account():
    src = _render_grant()
    assert "Open account: " in src and "Account: " in src
    assert src.count("go(\\'donor\\'") >= 3, "breadcrumb, button and the account name all open the account"


def test_details_holds_the_old_rail_and_renewal_buttons():
    src = _render_grant()
    det = src[src.index("var det="):src.index("h+=_gSecStrip()")]
    for label in ("Status", "Term and people", "Classification", "FR POC", "Ops POC", "Line-item adherence", "Cost centres"):
        assert label in det, label
    assert "_grantRenewalCard(p)" in det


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
    """The account rail is marked data-fit-rail and fitted after render, or its last card
    (People / Institution) falls off-screen on a short page. (The grant page has no rail now.)"""
    assert "window._fitRails=" in FIT and "window._fitRailsNow=" in FIT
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
