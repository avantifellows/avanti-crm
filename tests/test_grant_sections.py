"""Detail-page navigation. grant_sections.js (collapsible _gSec sections and the chip strip) is
the account page's until PR 8 of the redesign. The grant page left it in PR 4 (Dec 2026): every
box open, drawn by box() (box.js) beside the "On this page" rail (page_rail.js); see
tests/test_grant_page_shell.py for those modules run under node."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
MODULE = (ROOT / "apps_script" / "modules" / "grant_sections.js").read_text()
PAGE = (ROOT / "apps_script" / "modules" / "grant_page.js").read_text()


def _render_grant():
    start = PAGE.index("function renderGrant(")
    return PAGE[start:]


def test_module_exports_what_the_account_page_uses():
    for fn in ("_gSec", "_gSecStrip", "_gSecInit", "_gSecToggle", "_gSecJump", "_gSecAll"):
        assert f"window.{fn}=" in MODULE, fn


def test_render_grant_draws_boxes_beside_the_rail():
    src = _render_grant()
    assert "_gSec" not in src and "_nfSlot" not in src, "the grant page left the chip strip"
    assert src.index("_boxStart()") < src.index("setView(h+_pgShell(boxes))") < src.index("_pgInit()")
    keys = re.findall(r"\['([a-z]+)','[^']+','(?:top|money|delivery|relationship)'\]", PAGE)
    assert len(keys) == len(set(keys)), "box keys must be unique"
    # Needs attention, then this grant's tasks, then Details; Money, Delivery, Relationship after.
    assert keys == ["attention", "tasks", "details", "budget", "years", "disb", "documents", "reporting",
                    "mou", "meetings", "comms", "notes", "ai"], keys
    assert "closed:true" not in src, "every box is open"


def test_status_shows_once_in_the_header_and_board_poc_beside_it():
    src = _render_grant()
    assert src.count("statusMenu(g,GS)") == 1 and "statusPill(" not in src
    det = src[src.index("var det="):src.index("_grantRenewalCard(p)")]
    assert "statusMenu" not in det and "'Status'" not in det
    head = src[:src.index("var det=")]
    assert "statusMenu(g,GS)" in head and "p.board_poc" in head and "Board POC" in head


def test_grant_page_links_clearly_to_its_account():
    src = _render_grant()
    assert "Open account: " in src and "Account: " in src
    assert src.count("go(\\'donor\\'") >= 3, "breadcrumb, button and the account name all open the account"


def test_details_holds_the_old_rail_and_renewal_buttons():
    src = _render_grant()
    det = src[src.index("var det="):src.index("var _docs=")]
    for label in ("Pipeline", "Term and people", "Classification", "FR POC", "Ops POC", "Line-item adherence", "Cost centres"):
        assert label in det, label
    assert "_grantRenewalCard(p)" in det


def test_storage_access_is_guarded():
    # A blocked localStorage (private window, blocked site data) must not break the page.
    uses = [ln for ln in MODULE.splitlines() if "localStorage." in ln]
    assert uses and all("try{" in ln for ln in uses)


FIT = (ROOT / "apps_script" / "modules" / "fit_rail.js").read_text()


def test_both_detail_rails_fit_the_window():
    """Neither detail page has a rail since 18 Dec 2026 (both one column), so neither may call
    the rail fitter: a leftover data-fit-rail would cap a section's height for no reason."""
    assert "window._fitRails=" in FIT and "window._fitRailsNow=" in FIT
    assert "data-fit-rail" not in _render_grant()
    acct = (ROOT / "apps_script" / "modules" / "account_page.js").read_text()
    assert "data-fit-rail" not in acct and "_fitRails" not in acct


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
