"""The list-view search semantics, executed in node rather than eyeballed.

Two real defects sat in `_lvFilt` for as long as the engine existed:

  * `searchText(r).indexOf(q)` required the WHOLE query to appear CONTIGUOUSLY, so any multi-word
    search failed whenever the words lived in different fields. "acme ins 896" could never match
    the file 896.pdf in the Acme Ins folder — the donor is one field and the name another. This is
    what "search is not picking up the file names" was.
  * the haystack was rebuilt for every row on every keystroke: 6,747 donor files averaging 352
    searchable characters is 2.4M characters of concatenation and lowercasing per character typed,
    before any rendering.

The Python suite never executes the SPA, so these are checked by pulling the helpers out of
Preview.html and running them under node with fixture rows.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from conftest import PREVIEW_HTML as PREVIEW, preview_js  # noqa: E402

# The helpers under test, lifted verbatim from Preview.html by name.
_WANT = ("var _LVHAY=new WeakMap();", "function _lvHay(", "function _lvHayDrop(",
         "function _lvMatchQ(", "function _lvTokens(")


def _run(js: str) -> dict:
    src = preview_js(*_WANT) + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}\n--- source ---\n{src}"
    return json.loads(r.stdout)


pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# One donor file, with the words a person would search spread across DIFFERENT fields.
_ROW = """
var LIST={key:'df', searchText:function(r){return (r.name||'')+' '+(r.description||'')+' '+
  (r.orig_path||'')+' '+(r.donor||'')+' '+(r.grant_id||'')+' '+(r.grant_name||'')+' '+(r.tag||'');}};
var TREE={key:'dftree', searchText:function(r){return (r.name||'')+' '+(r.donor||'')+' '+
  (r.grant_id||'')+' '+(r.type_section||'')+' '+(r.description||'')+' '+(r.orig_path||'');}};
var row={name:'896.pdf', donor:'Acme Insurance Limited', grant_id:'ACM-SCH',
  grant_name:'ACME INS Girls Scholarship Project', type_section:'Invoice / Bill',
  description:'Invoice for laptops supplied to the scholarship programme.',
  orig_path:'/ACME INS/Yr 2 (2021-22)/Laptop Receipts/896.pdf', tag:''};
var m=function(cfg,q){return _lvMatchQ(cfg,row,_lvTokens(q));};
"""


def test_words_may_live_in_different_fields():
    """The defect: donor in one field, filename in another, so no contiguous match ever existed."""
    got = _run(_ROW + """console.log(JSON.stringify({
      multi_word_across_fields: m(LIST,'acme ins 896'),
      order_does_not_matter:    m(LIST,'896 acme'),
      single_word_still_works:  m(LIST,'896.pdf'),
      description_word:         m(LIST,'laptops'),
      path_word:                m(LIST,'receipts'),
      one_word_absent:          m(LIST,'acme ins peanut'),
      empty_query_no_tokens:    _lvTokens('').length,
      whitespace_only:          _lvTokens('   ').length}));""")
    assert got["multi_word_across_fields"] is True
    assert got["order_does_not_matter"] is True
    assert got["single_word_still_works"] is True
    assert got["description_word"] is True
    assert got["path_word"] is True
    assert got["one_word_absent"] is False       # AND, not OR
    assert got["empty_query_no_tokens"] == 0     # blank query must not filter anything out
    assert got["whitespace_only"] == 0


def test_a_quoted_query_is_one_phrase():
    """Token-AND makes word order irrelevant, so quotes are the way back to a phrase search."""
    got = _run(_ROW + """console.log(JSON.stringify({
      phrase_present: m(LIST,'"laptop receipts"'),
      phrase_absent:  m(LIST,'"receipts laptop"'),
      tokens:         _lvTokens('"laptop receipts"')}));""")
    assert got["phrase_present"] is True
    assert got["phrase_absent"] is False
    assert got["tokens"] == ["laptop receipts"]


def test_the_haystack_is_built_once_and_dropped_on_an_edit():
    """Rebuilding per keystroke was the slowness. Cached, but an inline edit must invalidate it or
    search goes on matching the value the row had before it was changed."""
    got = _run(_ROW + """
      var calls=0;
      var CFG={key:'df', searchText:function(r){calls++;return (r.name||'')+' '+(r.type_section||'');}};
      _lvMatchQ(CFG,row,_lvTokens('896'));
      _lvMatchQ(CFG,row,_lvTokens('8'));
      _lvMatchQ(CFG,row,_lvTokens('89'));
      var afterThreeSearches=calls;
      row.type_section='Photos'; _lvHayDrop(row);
      var matchesNewValue=_lvMatchQ(CFG,row,_lvTokens('photos'));
      var matchesOldValue=_lvMatchQ(CFG,row,_lvTokens('invoice'));
      console.log(JSON.stringify({afterThreeSearches:afterThreeSearches,
        rebuiltAfterDrop:calls, matchesNewValue:matchesNewValue, matchesOldValue:matchesOldValue}));""")
    assert got["afterThreeSearches"] == 1        # three searches, one build
    assert got["rebuiltAfterDrop"] == 2         # the drop forced exactly one rebuild
    assert got["matchesNewValue"] is True
    assert got["matchesOldValue"] is False


def test_two_views_over_the_same_row_do_not_share_a_haystack():
    """The tree searches the Type and the list does not. A single cache entry per row would let
    whichever view ran first answer for the other."""
    # "bill" occurs ONLY in type_section — "invoice" would not do, it is in the description that
    # the list searches too, so the test would pass whether or not the caches were separate.
    got = _run(_ROW + """
      var listFirst=m(LIST,'bill');             // list does NOT search type_section
      var treeSees =m(TREE,'bill');             // tree DOES
      console.log(JSON.stringify({listFirst:listFirst, treeSees:treeSees}));""")
    assert got["listFirst"] is False
    assert got["treeSees"] is True


def test_the_engine_debounces_typing_but_not_the_filters():
    """A filter change is one event; typing is one per character, each re-filtering, re-sorting and
    re-rendering up to rowCap rows. Only the search box is debounced."""
    html = PREVIEW.read_text()
    assert 'oninput="window._lvQ_' in html                      # search box → debounced wrapper
    assert re.search(r"_lvQT_'\+K\]=setTimeout\(window\['_lvFilt_'\+K\],\s*\d+\)", html)
    # the dropdown filters still call the filter directly
    assert "var filtFn='window._lvFilt_'+K+'()'" in html


def test_a_capped_table_says_so():
    """The header count reports the full matched set while the body stops at rowCap, so a file could
    be missing from a list that claimed 6,747 rows with nothing to say it had been cut."""
    html = PREVIEW.read_text()
    assert "Showing the first " in html and "narrow the search or filters" in html
