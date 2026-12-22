"""Detail-page navigation. Both detail pages draw every box open with box() (box.js) beside the
"On this page" rail (page_rail.js): the grant page since PR 4 of the redesign, the account page
since PR 8, which removed grant_sections.js (the collapsible _gSec sections and the chip strip).
See tests/test_grant_page_shell.py and tests/test_account_page_render.py for them under node."""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
PREVIEW = (ROOT / "apps_script" / "Preview.html").read_text()
PAGE = (ROOT / "apps_script" / "modules" / "grant_page.js").read_text()


def _render_grant():
    start = PAGE.index("function renderGrant(")
    return PAGE[start:]


def test_the_chip_strip_is_gone():
    assert not (ROOT / "apps_script" / "modules" / "grant_sections.js").exists()
    for f in (ROOT / "apps_script" / "modules").glob("*.js"):
        src = f.read_text()
        assert "_gSecJump(" not in src and "_gSecStrip(" not in src and "_gSecInit(" not in src, f.name


def test_render_grant_draws_boxes_beside_the_rail():
    src = _render_grant()
    assert "_gSec" not in src and "_nfSlot" not in src, "the grant page left the chip strip"
    assert src.index("_boxStart()") < src.index("setView(h+_pgShell(boxes))") < src.index("_pgInit()")
    keys = re.findall(r"\['([a-z]+)','[^']+','(?:top|money|delivery|relationship)'\]", PAGE)
    assert len(keys) == len(set(keys)), "box keys must be unique"
    # Needs attention, then this grant's tasks, then Details; Money, Delivery, Relationship after.
    assert keys == ["attention", "tasks", "details", "money", "budget", "documents", "reporting",
                    "mou", "meetings", "comms", "notes", "ai", "log"], keys
    assert "closed:true" not in src, "every box is open"


def test_status_shows_once_in_the_header_and_board_poc_beside_it():
    src = _render_grant()
    assert src.count("statusMenu(g,GS)") == 1 and "statusPill(" not in src
    # Details is drawn by grant_details.js from field_stages.py since PR 7: no status there.
    det = (ROOT / "apps_script" / "modules" / "grant_details.js").read_text()
    assert "statusMenu" not in det and "'status'" not in det
    import field_stages
    assert "status" not in field_stages.BY_KEY
    head = src[:src.index("_gDetailsHtml(")]
    assert "statusMenu(g,GS)" in head and "p.board_poc" in head and "Board POC" in head


def test_grant_page_links_clearly_to_its_account():
    src = _render_grant()
    # Since 22 Dec 2026: the name beside the Grant label, and a button. Rendered in test_page_kind.py.
    assert "Open account →" in src and "'in <a " in src
    assert src.count("go(\\'donor\\'") == 2, "the account name beside the label, and the button"


def test_details_holds_the_old_rail_and_renewal_buttons():
    # Since PR 7 the fields come from field_stages.py and grant_details.js draws them by stage.
    import field_stages
    labels = {f["group"] for f in field_stages.FIELDS} | {f["label"] for f in field_stages.FIELDS}
    for label in ("Pipeline", "Term and people", "Classification", "FR POC", "Ops POC", "Line-item adherence", "Cost centres"):
        assert label in labels, label
    assert "_gDetailsHtml(p,opt)" in _render_grant()
    assert "_grantRenewalCard(p)" in (ROOT / "apps_script" / "modules" / "grant_details.js").read_text()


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
