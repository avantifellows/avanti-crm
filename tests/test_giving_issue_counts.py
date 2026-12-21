"""Giving's Issues counts come from the server (grant page redesign, cleanup PR, Dec 2026).

Until this PR the browser bucketed each grant's flags itself (`_issueBuckets` in issues.js). Now
compliance.decorate tags every Giving row with `issues` (flag_engine.issue_items) and the browser
only counts distinct keys (`_issSum`). These tests hold three things:

1. PARITY. The numbers equal what the browser's rule gave before it was deleted. EXPECTED was taken
   by running the old `_issueBuckets` under node on tests/test_flag_engine._rows(), the fixture
   grants plus the awkward cases, before the JS was removed: per grant (the count columns on a
   grant row), per account (the account row) and all of them (the summary line).
2. ONE RULE. For every such set, the browser's sum of the server's items equals
   flag_engine.counts(), the numbers getGrantPage and getAccountIssues show.
3. SWITCH-OFFS. A switched-off flag is not an item, so it drops out of every count.

Fake data only: Example Foundation, Acme Trust, Sample Corp, Test Donor.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import tempfile

import pytest

import flag_engine as E
from test_flag_engine import _rows

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

MODS = pathlib.Path(__file__).parent.parent / "apps_script" / "modules"

# [docs, overdue, other] from the deleted _issueBuckets, 21 Dec 2026.
EXPECTED = json.loads('''{"acct:":[1,2,2],"acct:ACC-ACME":[3,1,3],"acct:ACC-EXAMPLE":[3,1,3],"acct:ACC-SAMPLE":[0,0,4],"acct:ACC-TESTDONOR":[0,0,4],"acct:Acme Trust":[0,0,1],"acct:Unknown Org":[2,0,1],"all":[9,4,18],"row:G-0":[0,0,0],"row:G-1":[0,0,0],"row:G-2":[0,0,0],"row:G-3":[0,0,0],"row:G-4":[0,0,0],"row:G-5":[0,0,0],"row:G-6":[0,0,0],"row:G-7":[0,0,0],"row:G-8":[0,0,0],"row:G-9":[0,0,0],"row:G-ACME-1":[1,1,2],"row:G-ACME-2":[2,1,2],"row:G-ARCH":[2,0,1],"row:G-BARE":[2,0,1],"row:G-FLEX":[0,0,2],"row:G-LATER":[0,0,1],"row:G-NORENEW":[1,0,1],"row:G-OVERDUE":[0,1,2],"row:G-PIPE":[0,0,0],"row:G-RENEWED":[0,0,1],"row:G-SAMPLE":[0,0,3],"row:G-SOON":[0,0,2],"row:G-TD-1":[0,0,3],"row:G-TD-2":[0,0,1],"row:X1":[0,0,1],"row:X2":[0,0,1],"row:X3":[1,2,2],"row:X4":[0,0,0],"row:X5":[0,0,0]}''')


def _sets(rows):
    accts: dict[str, list] = {}
    for r in rows:
        accts.setdefault(r.get("account_id") or r.get("account") or "", []).append(r)
    return {"all": rows, **{f"row:{r['grant_id']}": [r] for r in rows},
            **{f"acct:{k}": v for k, v in accts.items()}}


def _js_sum(sets: dict) -> dict:
    """The browser's numbers: issues.js _issSum over each set of server-tagged rows."""
    tagged = {k: [dict(r, issues=E.issue_items(r)) for r in v] for k, v in sets.items()}
    js = ((MODS / "issues.js").read_text() + "\nvar S=" + json.dumps(tagged) + ";var o={};"
          "for(var k in S){var b=_issSum(S[k]);o[k]=[b.docs.length,b.overdue.length,b.other.length];}"
          "process.stdout.write(JSON.stringify(o));")
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as f:
        f.write(js)
    out = subprocess.run(["node", f.name], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_giving_shows_the_counts_it_showed_before_the_rule_moved():
    got = _js_sum(_sets(_rows()))
    assert got == EXPECTED
    assert all(EXPECTED["all"])                                  # every count exercised


def test_the_browser_sum_is_flag_engine_counts_for_every_set():
    sets = _sets(_rows())
    got = _js_sum(sets)
    for k, rows in sets.items():
        c = E.counts(rows)
        assert got[k] == [c["docs"], c["overdue"], c["other"]], k


def test_a_switched_off_flag_drops_out_of_every_count():
    rows = _rows()
    hit = next(r for r in rows if r["grant_id"] == "G-ACME-2")
    off = [dict(f, switched_off={"kind": "dont_flag", "note": "test"}) if f.get("family") == "docs" else f
           for f in hit["flags"]]
    rows = [dict(r, flags=off) if r is hit else r for r in rows]
    got = _js_sum(_sets(rows))
    before = EXPECTED["row:G-ACME-2"]
    assert got["row:G-ACME-2"] == [0, before[1], before[2]]
    assert got["all"] == [EXPECTED["all"][0] - before[0]] + EXPECTED["all"][1:]


def test_compliance_decorate_sends_the_items():
    import compliance
    row = {"grant_id": "G-X", "account_id": "ACC-EXAMPLE", "budget_flags": []}
    ctx = {"by_grant": {}, "by_acct": {}, "today": "2026-12-21", "acct_id": {}}
    compliance.decorate(row, {"grant_id": "G-X", "status": "Signed", "mou_link": "", "budget_link": "https://example.org/b", "account": "Example Foundation"}, ctx)
    assert [i["issue"] for i in row["issues"]] == ["docs"] and row["issues"][0]["key"] == "grant:G-X#0"
