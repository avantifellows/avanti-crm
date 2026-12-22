"""Giving sheet column widths (giving_widths.js): every column of every stage has a declared width,
the header and its cells carry the same one, and a column with a set width sets the minimum too.

Without a minimum the browser shrinks the only columns allowed to wrap, which is how Next move
ended up squeezed beside a Status three times its size.
"""
from __future__ import annotations

import re
import shutil

import pytest
from test_giving_view_render import EXPAND, LANES, MODS, WITH_HIST, _render, _sheet, _tables

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

SRC = (MODS / "giving_widths.js").read_text()
WIDTH = dict(re.findall(r"'([^']*)':'(c\w+)'", SRC.split("var _SH_WIDTH={")[1].split("};")[0]))
WIDTH_CLASS = re.compile(r"\b(cmove|cstat|cstep|csum|ctxt|cwho|cwhy|cstage|cnum|cfit)\b")


def _widths(cells):
    return [(WIDTH_CLASS.findall(c) or [""])[0] for c in cells]


@pytest.mark.parametrize("lane", [ln for ln in LANES if ln != "all"])
def test_every_column_has_a_declared_width(lane):
    html = _render(lane, pre=EXPAND + WITH_HIST)
    heads = re.findall(r"<th[ >](?:(?!</th>).)*</th>", _tables(html)[0].split("</thead>")[0])
    assert len(heads) > 5
    for h in heads[1:]:                                    # the first is Account, sized by td.gname
        label = re.sub(r"<[^>]+>", "", h).strip()
        got = _widths([h.split(">")[0]])[0]
        if "text-right" in h.split(">")[0]:
            assert got == "cnum", (lane, label)
        else:
            assert label in WIDTH, f"{lane}: give {label!r} a width in giving_widths.js _SH_WIDTH"
            assert got == WIDTH[label], (lane, label)


@pytest.mark.parametrize("lane", [ln for ln in LANES if ln != "all"])
def test_cells_carry_their_headers_width(lane):
    html = _render(lane, pre=EXPAND + WITH_HIST)
    heads = _widths(re.findall(r"<th(?: [^>]*)?>", _tables(html)[0].split("</thead>")[0]))
    rows = [r for r in _sheet(html)[1] if "_shIndToggle" not in r]   # not the Individuals group row
    assert rows
    for r in rows:
        assert _widths(re.findall(r"<td[^>]*>", r)) == heads, lane


def test_a_set_width_sets_the_minimum_too():
    assert "min-width:'+W[k]+';max-width:'+W[k]" in SRC
    rem = {k: float(v) for k, v in re.findall(r"'([\w.]+)':'([\d.]+)rem'", SRC)}
    assert max(rem, key=rem.get) == ".cmove", "Next move gets the most room"
    assert rem[".cstat"] < rem[".cmove"]


def test_set_widths_leave_the_phone_cards_alone():
    assert "'@media (min-width:769px){'+css" in SRC


def test_widths_are_defined_in_one_place():
    sheet = (MODS / "giving_sheet.js").read_text() + "\n" + (MODS / "person_stage.js").read_text()
    assert not re.search(r"td\.(?:gname|c\w+)\{[^}]*(?:min|max)-width", sheet)
