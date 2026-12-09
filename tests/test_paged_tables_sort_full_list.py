"""A paged table must sort its WHOLE list, not just the rows on screen.

The generic click-to-sort (_autoSortable / _domSortTable in Preview.html) reorders the <tr>s that
are drawn. On a table that draws one page at a time, that sorts the page and leaves everything
behind "Show more" out: on 10 Nov 2026 the Receipts queue showed 50 of 57 gifts, Date ▾ sorted
those 50, and the November gifts never appeared. Paged tables use the shared re-render sort
instead (data-sk headers + _sortArr on the full list + _wireSort), which _autoSortable skips.
"""
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
BANK = (ROOT / "apps_script" / "modules" / "bank_recon.js").read_text()


def _tables_before_more_bar(src):
    """Each `<table id="…">` whose block ends in a _reconMoreBar(...) call (i.e. it is paged)."""
    out = []
    for m in re.finditer(r"\+_reconMoreBar\(", src):   # call sites, not the definition
        start = src.rfind("<table id=\"", 0, m.start())
        tid = re.match(r'<table id="([^"]+)"', src[start:]).group(1)
        out.append((tid, src[start:m.start()]))
    return out


def test_every_paged_bank_recon_table_sorts_the_full_list():
    paged = _tables_before_more_bar(BANK)
    assert {t for t, _ in paged} == {"bdTbl", "txnTbl", "rqTbl"}
    for tid, block in paged:
        assert 'data-sk="' in block, f"{tid}: paged table without data-sk headers falls back to the page-only DOM sort"
        assert f"_wireSort('{tid}'" in BANK, f"{tid}: data-sk headers need _wireSort to re-render"


def test_receipts_default_to_most_recent_first():
    assert "window._sortState.rq={sortKey:'date',sortDir:'desc'}" in BANK


def test_account_donations_draw_every_loaded_row():
    html = (ROOT / "apps_script" / "Preview.html").read_text()
    assert "_tops.slice(0,30)" not in html
    assert "_tops.forEach(function(r){h+=_donRow(r);" in html
