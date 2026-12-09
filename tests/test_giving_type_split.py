"""Giving's Organisations rows group by account AND funder type.

Grouping by account alone was right until the funder type became a column: an account whose
grants carry different types (a foundation that also gives a personal gift) has no single
value to put in the cell. The call: split the lines. (The three accounts that actually
disagreed turned out to be data to fix — funder_type.account_fixes() — so the fixture here is
hypothetical; the rule still has to hold for the next one.)

So the group key carries the type, which makes two follow-on facts load-bearing and easy to
break:

  * a row is one (account, type) pair — the amount only sums grants of that type;
  * the tab counts still say "organisations", so they must count DISTINCT ACCOUNTS, not rows.

Runs the shipped JS in node rather than a copy of it, so a rename breaks the test.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile

import pytest

from conftest import PREVIEW_HTML as PREVIEW, preview_js

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

# One account giving two ways, one giving one way twice, one dangling grant with no account.
# The mixed account here is hypothetical on purpose: the three real ones that disagreed were
# corrected (funder_type.account_fixes()), and the grouping rule still has to hold for the next.
GRANTS = [
    {"grant_id": "G1", "account": "Sample Trust", "account_id": "ACC-JT",
     "grant_type": "Foundation", "amount": 300, "budgeted": 300, "fr_poc": "TM-1"},
    {"grant_id": "G2", "account": "Sample Trust", "account_id": "ACC-JT",
     "grant_type": "Individual", "amount": 100, "budgeted": 100, "fr_poc": "TM-1"},
    {"grant_id": "G3", "account": "Acme Corp", "account_id": "ACC-CR",
     "grant_type": "CSR", "amount": 900, "budgeted": 900, "fr_poc": "TM-2"},
    {"grant_id": "G4", "account": "Acme Corp", "account_id": "ACC-CR",
     "grant_type": "CSR", "amount": 50, "budgeted": 50, "fr_poc": "TM-2"},
    {"grant_id": "G5", "account": "Orphan", "account_id": "",
     "grant_type": "", "amount": 10, "budgeted": 10, "fr_poc": ""},
]


def _run_js(body: str):
    src = preview_js("function _grpByAcct(", "function _nAccts(") + "\n" + body
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(src)
        path = f.name
    r = subprocess.run(["node", path], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.fixture(scope="module")
def groups():
    return _run_js("console.log(JSON.stringify(_grpByAcct(%s)));" % json.dumps(GRANTS))


@needs_node
def test_a_mixed_account_becomes_two_rows(groups):
    rows = [(g["account"], g["grant_type"]) for g in groups]
    assert ("Sample Trust", "Foundation") in rows
    assert ("Sample Trust", "Individual") in rows


@needs_node
def test_each_row_sums_only_its_own_type(groups):
    by = {(g["account"], g["grant_type"]): g for g in groups}
    assert by[("Sample Trust", "Foundation")]["amount"] == 300
    assert by[("Sample Trust", "Individual")]["amount"] == 100


@needs_node
def test_grants_of_one_type_still_collapse_into_one_row(groups):
    """The original point of the grouping — a donor's Mumbai + Pune grants are one line."""
    cr = [g for g in groups if g["account"] == "Acme Corp"]
    assert len(cr) == 1
    assert cr[0]["amount"] == 950
    assert len(cr[0]["grants"]) == 2


@needs_node
def test_the_counts_say_organisations_not_rows(groups):
    """4 rows, 3 accounts. Counting rows would report a mixed donor twice on the tab."""
    assert len(groups) == 4
    n = _run_js("console.log(JSON.stringify(_nAccts(_grpByAcct(%s))));" % json.dumps(GRANTS))
    assert n == 3


@needs_node
def test_a_dangling_grant_stays_its_own_row(groups):
    """No account_id → keyed on its own grant_id, so unlinked grants never merge together."""
    orph = [g for g in groups if g["account"] == "Orphan"]
    assert len(orph) == 1 and orph[0]["grant_type"] == ""


def test_the_no_grant_panel_columns_line_up():
    """The 'gave — no grant record' panel is hand-counted (no _nCol), and adding the Type
    column there is exactly the edit that shifts every cell one to the left."""
    html = (PREVIEW.parent / "modules" / "giving_view.js").read_text()
    block = html[html.index("// Organisations that GAVE with no grant record"):html.index("// ── Individuals")]
    assert len(re.findall(r"<th[ >]", block)) == 8
    assert len(re.findall(r"<td[ >]", block)) == 8
