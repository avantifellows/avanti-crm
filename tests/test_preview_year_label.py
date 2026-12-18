"""What a `fyNN_amount` column is CALLED depends on the entity.

AF USA books on the calendar year (`fy26_amount` = CY2026); AF India on the fiscal year
(`fy27_amount` = FY2026-27). The grant page got this right and every other view hardcoded `'FY'+y`,
because the rule lived in a closure (`_yl`) instead of at the top level. The same grant therefore
read **CY26 on its own page and FY26 on the donor snapshot** — one column, two labels, which is what
The AF USA ops lead reported with two screenshots.

So the rule is tested directly, and the term builder that consumes it is run for real.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

from conftest import preview_js

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

_STUB = """
var esc=function(s){return String(s==null?'':s);};
var gnum=function(v){var n=parseFloat(String(v==null?'':v).replace(/[^0-9.-]/g,''));return isNaN(n)?0:n;};
"""


# The account page moved to its own module on 18 Dec 2026; _gterm is top-level there.
_PAGE = (pathlib.Path(__file__).resolve().parent.parent / "apps_script" / "modules" / "account_page.js").read_text()


def _run(js: str, *decls: str, page: bool = False) -> dict:
    src = _STUB + preview_js(*decls) + "\n" + (_PAGE if page else "") + "\n" + js
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, f"node failed:\n{r.stderr}"
    return json.loads(r.stdout)


def test_the_label_follows_the_entity():
    got = _run("""console.log(JSON.stringify({
          usa:_yLabel('AF USA',26), india:_yLabel('AF India',27),
          both:_yLabelBoth(26)}));""",
               "function _yLabel(", "function _yLabelBoth(")
    assert got["usa"] == "CY26", "AF USA books on the calendar year"
    assert got["india"] == "FY27"
    assert got["both"] == "FY/CY 26"


@pytest.mark.parametrize("entity", ["", None, "Unknown", "AF India"])
def test_anything_that_is_not_af_usa_reads_as_a_fiscal_year(entity):
    """AF India is the default reading; only AF USA is the calendar-year exception. A blank entity
    must not silently become CY."""
    got = _run("console.log(JSON.stringify({l:_yLabel(%s,26)}));" % json.dumps(entity),
               "function _yLabel(")
    assert got["l"] == "FY26"


def test_a_grants_term_uses_its_own_entitys_label():
    """`_gterm` is what the donor page shows next to an ask and in the grants tab — the two places
    the mismatch was visible."""
    got = _run("""
        var usa={entity:'AF USA', fy25_amount:'100', fy26_amount:'200'};
        var ind={entity:'AF India', fy26_amount:'100', fy27_amount:'200'};
        var one={entity:'AF USA', fy26_amount:'50'};
        var none={entity:'AF India'};
        console.log(JSON.stringify({usa:_gterm(usa), ind:_gterm(ind), one:_gterm(one), none:_gterm(none)}));""",
               "function _yLabel(", page=True)
    assert got["usa"] == "CY25–CY26"
    assert got["ind"] == "FY26–FY27"
    assert got["one"] == "CY26", "a single-year grant shows one label, not a range"
    assert got["none"] == "—"


def test_no_view_hardcodes_the_year_prefix_any_more():
    """The regression guard. Any new `'FY'+y` is a view that will disagree with the grant page —
    which is exactly how this shipped. The two legitimate exceptions are named below."""
    import re
    from pathlib import Path
    html = (Path(__file__).resolve().parent.parent / "apps_script" / "Preview.html").read_text()
    offenders = []
    for n, line in enumerate(html.split("\n"), 1):
        # `FY` then the closing quote then `+y` — matches both `'FY'+y` and `">FY'+y`, which is
        # how it actually appears inside an HTML string. Requiring a quote BEFORE FY made this
        # guard match nothing at all, and it passed while the bug was reintroduced to prove it.
        if re.search(r"""FY['"]\s*\+\s*(y|fys\[)""", line):
            # _fyLabel: AF India by construction (the AF USA branch returns earlier).
            # lastSub:  inside `if(isIndia)`.
            if "function _fyLabel(" in line or "isIndia" in line or "committed'" in line:
                continue
            offenders.append(f"{n}: {line.strip()[:90]}")
    assert not offenders, "these build a year label without the entity:\n" + "\n".join(offenders)
