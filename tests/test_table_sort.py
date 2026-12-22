"""Click-to-sort headers on the Giving page (table_sort.js, Dec 2026).

Every Giving table sorts on every column: ascending, then descending, then the table's own
order. Amounts and counts sort as numbers and dates as dates, not as text, and a blank cell goes
last whichever way the column is sorted.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

from tests.test_giving_view_render import DATA, HIST, WITH_HIST, _render, _sheet, _tables

MODS = Path(__file__).resolve().parent.parent / "apps_script" / "modules"

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_STUB = ("var window=globalThis;function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;')"
         ".replace(/>/g,'&gt;');}function aesc(s){return esc(s).replace(/\"/g,'&quot;').replace(/'/g,'&#39;');}\n")


def _js(expr: str):
    src = _STUB + (MODS / "table_sort.js").read_text() + "\nconsole.log(JSON.stringify(" + expr + "));"
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def _sorted(vals, d):
    return _js(f"(function(){{window._tsState={{k:{{col:'v',dir:{json.dumps(d)}}}}};"
               f"return _tsSort('k',{json.dumps([{'v': v} for v in vals])},function(r,c){{return r[c];}}).map(function(r){{return r.v;}});}})()")


def test_numbers_sort_as_numbers_and_blanks_go_last_both_ways():
    vals = [100, "", 9, None, 25000, 0]
    assert _sorted(vals, "asc") == [0, 9, 100, 25000, "", None]
    assert _sorted(vals, "desc") == [25000, 100, 9, 0, "", None], "blanks stay last when reversed"


def test_dates_sort_in_date_order_and_text_ignores_case():
    assert _sorted(["2026-12-01", "", "2026-03-05", "2025-11-30"], "asc") == ["2025-11-30", "2026-03-05", "2026-12-01", ""]
    assert _sorted(["beta", "Alpha", "", "gamma 10", "gamma 9"], "asc") == ["Alpha", "beta", "gamma 9", "gamma 10", ""]


def test_no_sort_keeps_the_tables_own_order_and_ties_keep_theirs():
    assert _js("_tsSort('none',[3,1,2],function(r){return r;})") == [3, 1, 2]
    rows = [{"n": "a", "v": 1}, {"n": "b", "v": 1}, {"n": "c", "v": 0}]
    out = _js(f"(function(){{window._tsState={{k:{{col:'v',dir:'desc'}}}};return _tsSort('k',{json.dumps(rows)},"
              "function(r,c){return r[c];}).map(function(r){return r.n;});})()")
    assert out == ["a", "b", "c"]


def test_a_header_click_goes_ascending_descending_then_off():
    out = _js("(function(){var n=0;window.redraw=function(){n++;};var s=[];"
              "for(var i=0;i<3;i++){_tsClick('k',2,'redraw');s.push(window._tsState.k?window._tsState.k.dir:null);}"
              "_tsClick('k',2,'redraw');_tsClick('k',5,'redraw');s.push(window._tsState.k.col+':'+window._tsState.k.dir);"
              "return {s:s,n:n};})()")
    assert out == {"s": ["asc", "desc", None, "5:asc"], "n": 5}


def test_the_header_shows_an_arrow_on_the_sorted_column_only():
    out = _js("(function(){window._tsState={k:{col:1,dir:'desc'}};"
              "return [_tsTh('k',1,'Amount',{cls:'text-right'}),_tsTh('k',0,'Account')];})()")
    assert "▾" in out[0] and 'aria-sort="descending"' in out[0] and 'class="text-right"' in out[0]
    assert "▾" not in out[1] and "▴" not in out[1] and 'aria-sort="none"' in out[1]
    assert "_tsClick(&quot;k&quot;,1," in out[0]


def test_cell_text_treats_a_lone_dash_as_blank():
    assert _js("_tsText('<span class=\"x\">Asha &amp; Co</span>')") == "Asha & Co"
    assert _js("[_tsText('<span>—</span>'),_tsText('<span>…</span>'),_tsText('')]") == ["", "", ""]


# ── The Giving sheet ──

def _order(html: str, lane: int = 0):
    t = _tables(html)[lane]
    return re.findall(r'<tr class="gacct[^"]*".*?go\(\'donor\',\'([^\']+)\'\)">', t, re.S)


def _col(tab: str, label: str) -> int:
    """The sort key of a column: its place among the columns after Account."""
    return _sheet(_render(tab))[0].index(label) - 1


def _state(lane, col, d):
    return "window._tsState={" + json.dumps("gsheet:" + lane) + ":{col:" + json.dumps(col) + ",dir:'" + d + "'}};"


def test_every_named_giving_column_is_a_sort_header():
    for tab in ("committed", "pipeline", "cultivation"):
        t = _tables(_render(tab))[0].split("</thead>")[0]
        heads = re.findall(r"<th[ >](?:(?!</th>).)*</th>", t)
        for h in heads:
            label = re.sub(r"<[^>]+>", "", h).strip()
            if label:
                assert "_tsClick(" in h, (tab, label)


def test_the_sheet_sorts_accounts_by_money_as_numbers():
    yr = [x for x in _sheet(_render("committed"))[0] if re.fullmatch(r"FY\d\d", x)][1]
    col = _col("committed", yr)
    plain = _order(_render("committed", pre=WITH_HIST))
    asc = _order(_render("committed", pre=WITH_HIST + _state("committed", col, "asc")))
    desc = _order(_render("committed", pre=WITH_HIST + _state("committed", col, "desc")))
    assert sorted(asc) == sorted(plain) and asc != plain
    n = len(re.findall(r'<tr class="gacct[^"]*".*?go\(\'donor\'', _tables(_render("committed", pre=WITH_HIST))[0].split("gindgrp")[0], re.S))
    orgs = lambda o: o[:n]  # noqa: E731
    assert orgs(asc) == list(reversed(orgs(desc))) or len(orgs(asc)) == 1, "the organisations reverse"
    assert desc[0] == "ACC-Acme", "Acme holds the most money in the viewed year"
    html = _render("committed", pre=WITH_HIST + _state("committed", col, "asc"))
    assert "▴" in _tables(html)[0].split("</thead>")[0]


def test_the_sheet_sorts_by_account_name_and_keeps_grants_under_their_account():
    expand = "window._shExp={'ACC-Acme':1};"
    html = _render("committed", pre=WITH_HIST + expand + _state("committed", "acct", "desc"))
    for part in _tables(html)[0].split("gindgrp"):    # the organisations, then the Individuals group
        names = re.findall(r'go\(\'donor\',\'[^\']+\'\)">([^<]+)</a>', part)
        assert names == sorted(names, key=str.lower, reverse=True)
    t = _tables(html)[0]
    i = t.index(">Acme</a>")
    nxt = t.find('<tr class="gacct', i)
    kids = t[i:nxt if nxt > 0 else len(t)]
    assert "G7" in kids and "Old Labs" in kids, "the expanded grants follow their own account"


def test_days_since_sorts_as_numbers_and_blanks_go_last_both_ways():
    hist = json.loads(json.dumps(HIST))
    hist["accounts"]["ACC-Gamma"].update(last_heard="2026-11-01", last_heard_days=40)
    hist["accounts"]["ACC-Eta"] = {"given": {}, "grants": [], "next_step": None,
                                   "last_heard": "2026-12-15", "last_heard_days": 5}
    pre = "window._HIST=" + json.dumps(hist) + ";"
    col = _col("pipeline", "Days since")             # Epsilon (a renewal ask) has no interaction: always last
    asc = _order(_render("pipeline", pre=pre + _state("pipeline", col, "asc")))
    desc = _order(_render("pipeline", pre=pre + _state("pipeline", col, "desc")))
    assert asc == ["ACC-Eta", "ACC-Gamma", "ACC-Epsilon"], "5 days before 40"
    assert desc == ["ACC-Gamma", "ACC-Eta", "ACC-Epsilon"]
    # With no interaction recorded an account stays last, whichever way the column is sorted.
    del hist["accounts"]["ACC-Eta"]["last_heard"], hist["accounts"]["ACC-Eta"]["last_heard_days"]
    pre = "window._HIST=" + json.dumps(hist) + ";"
    for d in ("asc", "desc"):
        assert _order(_render("pipeline", pre=pre + _state("pipeline", col, d)))[0] == "ACC-Gamma", d


def test_money_on_its_way_sorts_by_amount():
    data = json.loads(json.dumps(DATA))
    data["pipeline"]["AF India"]["pending"] = [
        {"account_id": "ACC-A", "account_name": "Acme Trust", "date": "2026-11-02", "how": "Cheque", "amount": 900},
        {"account_id": "ACC-B", "account_name": "Beta", "date": "2026-12-10", "how": "", "amount": 50000},
        {"account_id": "ACC-C", "account_name": "Sample Corp", "date": "2026-10-01", "how": "Bank transfer", "amount": 7000}]
    src = (_STUB + "function money(n,c){return '₹'+n;}function go(){}\n" + (MODS / "table_sort.js").read_text() + "\n"
           + (MODS / "account_gifts.js").read_text() + "\nvar out=[];var L=" + json.dumps(data["pipeline"]["AF India"]["pending"]) + ";"
           + "[['amt','desc'],['date','asc'],['how','desc']].forEach(function(s){window._tsState={gpending:{col:s[0],dir:s[1]}};"
           + "out.push((_givingPendingPanel(L,'INR').match(/go\\('donor','[^']+'\\)/g)||[]).map(function(m){return m.replace(/^go\\('donor','|'\\)$/g,'');}));});"
           + "console.log(JSON.stringify(out));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    by_amt, by_date, by_how = json.loads(r.stdout)
    assert by_amt == ["ACC-B", "ACC-C", "ACC-A"], "50,000 > 7,000 > 900 as numbers, not as text"
    assert by_date == ["ACC-C", "ACC-A", "ACC-B"]
    assert by_how[-1] == "ACC-B", "a blank How goes last even sorted descending"


# ── One engine for every table ──

def test_money_text_sorts_by_value_with_its_unit():
    vals = ["₹9.6L", "₹75,000", "₹2.50Cr", "—", "₹45.0L", "$1.3K", "≈₹4.3Cr"]
    out = _js(f"_tsOrder({json.dumps(vals)},function(v){{return v;}},1)")
    assert out == ["$1.3K", "₹75,000", "₹9.6L", "₹45.0L", "₹2.50Cr", "≈₹4.3Cr", "—"]
    assert _js("[_tsNum('4 Pillars Foundation'),_tsNum('2026-12-01'),_tsNum('-3.5'),_tsNum('45,000')]") == [None, None, -3.5, 45000]


def _list_engine(expr: str):
    from conftest import preview_js
    src = (_STUB + (MODS / "table_sort.js").read_text() + "\n" + preview_js("function _sortArr(")
           + "\nconsole.log(JSON.stringify(" + expr + "));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
    r = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_the_list_engine_sorts_through_the_same_rule():
    rows = [{"n": "a", "v": "1,200"}, {"n": "b", "v": ""}, {"n": "c", "v": 90}, {"n": "d", "v": None}, {"n": "e", "v": "15"}]
    for d, want in (("asc", ["e", "c", "a", "b", "d"]), ("desc", ["a", "c", "e", "b", "d"])):
        got = _list_engine(f"_sortArr({json.dumps(rows)},{{sortKey:'v',sortDir:'{d}'}}).map(function(r){{return r.n;}})")
        assert got == want, (d, "numbers by value, blanks last both ways")
    assert _list_engine(f"_sortArr({json.dumps(rows)},{{}}).map(function(r){{return r.n;}})") == list("abcde")
    owner = _list_engine("_sortArr([{o:'T2'},{o:'T1'}],{sortKey:'o',sortDir:'asc'},function(r,k){return {T1:'Zed',T2:'Amy'}[r[k]];})"
                         ".map(function(r){return r.o;})")
    assert owner == ["T2", "T1"], "a column's accessor still decides what it sorts by"


def test_a_table_declared_by_its_columns():
    out = _js("(function(){var cols=[{id:'n',label:'Name',val:function(r){return r.n;}},"
              "{id:'a',label:'Amount',cls:'text-right',val:function(r){return r.a;}},{id:'x',label:''}];"
              "var rows=[{n:'b',a:5},{n:'a',a:''},{n:'c',a:20}];var o=[];"
              "o.push(_tsRows('t',rows,cols).map(function(r){return r.n;}));"
              "window._tsState={t:{col:'a',dir:'desc'}};o.push(_tsRows('t',rows,cols).map(function(r){return r.n;}));"
              "o.push(_tsHead('t',cols,{redraw:'r'}));return o;})()")
    assert out[0] == ["b", "a", "c"], "no sort: the rows as given"
    assert out[1] == ["c", "b", "a"]
    head = out[2]
    assert head.count("_tsClick(") == 2, "the column with no label does not sort"
    assert "Amount" in head and "▾" in head and head.endswith("<th class=\"\"></th>")
