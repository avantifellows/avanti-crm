"""Grant page redesign, PR 6: the "Committed and received" box (grant_money.js), drawn under node
with the real fmt.js and ui_table.js from a grant_money.view payload. The browser adds nothing up:
every figure on the box is one the server sent."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
MODS = ROOT / "apps_script" / "modules"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_STUBS = r"""
var window=globalThis;
function esc(s){return String(s==null?'':s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/"/g,'&quot;');}
function aesc(s){return esc(s).replace(/'/g,"\\'");}
var CAN=true;function _canEdit(){return CAN;}
function _who(){return '';}function gnum(v){return +v||0;}function _yLabel(e,y){return 'FY'+y;}
function _inlineText(k,i,f,v){return '<span data-f="'+f+'">'+esc(v)+'</span>';}
"""


def _render(m: dict, g: dict, can: bool = True) -> str:
    js = (_STUBS + (MODS / "fmt.js").read_text() + "\n" + (MODS / "ui_table.js").read_text() + "\n" +
          (MODS / "grant_money.js").read_text() +
          f"\nCAN={json.dumps(can)};process.stdout.write(JSON.stringify(_gMoneyHtml({json.dumps(m)},{json.dumps(g)})));")
    out = subprocess.run(["node", "-e", js], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _money():
    return {"grant_id": "GR-EXF", "entity": "AF India",
            "summary": {"currency": "INR", "committed": 1000000, "received": 400000, "received_by_currency": {"INR": 400000},
                        "gifts": 1, "approx": False, "on_way": 0, "pending": 600000, "overdue": 100000,
                        "unscheduled": 0, "scheduled": 1000000, "payouts": 2, "current_year": 27,
                        "current_year_funds": 1000000},
            "by_year": [{"year": 27, "budgeted": 1000000, "carry": 0, "funds": 1000000}],
            "rows": [{"kind": "payout", "disb_id": "DISB-1", "date": "2026-05-01", "amount": 400000, "currency": "INR",
                      "status": "received", "covered": 400000, "note": "on signing"},
                     {"kind": "gift", "donation_id": "DON-EX1", "date": "2026-05-03", "amount": 400000, "currency": "INR",
                      "value": 400000, "approx": False, "state": "received", "via": "Bank", "receipt_no": "",
                      "has_receipt": False, "has_link": False},
                     {"kind": "payout", "disb_id": "DISB-2", "date": "2026-10-01", "amount": 600000, "currency": "INR",
                      "status": "due", "covered": 0, "note": "after the Q2 report"}],
            "linkable": [{"donation_id": "DON-EX2", "date": "2026-11-01", "amount": 600000, "currency": "INR", "via": "Bank"}]}


@needs_node
def test_box_shows_the_four_figures_and_one_table():
    h = _render(_money(), {"grant_id": "GR-EXF", "currency": "INR", "fy27_amount": "1000000"})
    assert 'id="gMoney"' in h and 'id="gmTbl"' in h
    for lbl in ("Committed", "Received to date", "Pending", "Scheduled"):
        assert lbl in h, lbl
    assert "overdue" in h, "an overdue payout shows under Pending"
    # Payout, gift, payout: in the server's order.
    assert h.index("on signing") < h.index("DON-EX1") < h.index("after the Q2 report")
    assert "Link a receipt" in h and "Link a gift" in h and "+ Add payout" in h
    assert "Edit amounts by year" in h and 'data-f="fy27_amount"' in h
    assert "unlinked-gifts" in h


@needs_node
def test_viewer_sees_no_editing():
    h = _render(_money(), {"grant_id": "GR-EXF", "currency": "INR"}, can=False)
    assert "+ Add payout" not in h and "Link a receipt" not in h and "Link a gift" not in h and "<input" not in h
    assert "No receipt" in h


@needs_node
def test_empty_grant():
    h = _render({"grant_id": "GR-EXF", "summary": {"currency": "INR"}, "rows": [], "by_year": []},
                {"grant_id": "GR-EXF", "currency": "INR"})
    assert "No payouts scheduled and no gifts linked yet" in h and "+ Add payout" in h
