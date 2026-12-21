"""The flag engine changes nothing anyone sees: parity with the code it replaced.

tests/flag_parity_expected.py was captured from `origin/main` at 30f7255, BEFORE any rule
moved into flag_engine, by running compliance.flags / compliance.decorate and
grant_budget_flags.flags over tests/flag_fixtures.py (fake grants that between them fire every
rule that existed on 21 Dec 2026, under three contexts). The adapters must return exactly that,
field for field and in the same order. If a rule is meant to change, it changes in its own PR
with this file regenerated and the diff explained, never silently.
"""
from __future__ import annotations

import json
import os
import tempfile

os.environ.setdefault("AVANTI_DATASTORE", "sqlite")
os.environ.setdefault("AVANTI_SQLITE_PATH", os.path.join(tempfile.mkdtemp(), "crm.sqlite"))

import pytest  # noqa: E402

import compliance  # noqa: E402
import flag_fixtures as F  # noqa: E402
import grant_budget_flags  # noqa: E402
import grant_funnel  # noqa: E402

from flag_parity_expected import EXPECTED  # noqa: E402

_CASES = [(cname, g, funds) for cname in F.contexts() for g, funds in F.CASES]


def _now(cname, g, funds):
    ctx, codes, committed = F.contexts()[cname]
    bf = grant_budget_flags.flags(g, grant_funnel.grant_phase(g.get("status")), funds, codes, committed)
    row = {"budget_flags": bf}
    compliance.decorate(row, g, ctx)
    return {"budget_flags": bf, "flags": compliance.flags(g, bf, ctx),
            "health": row["health"], "why": row["why"]}


@pytest.mark.parametrize("cname,g,funds", _CASES, ids=[f"{c}/{g['grant_id']}" for c, g, _ in _CASES])
def test_adapters_return_what_the_old_code_returned(cname, g, funds):
    # A JSON round trip, so tuples and floats compare as the file stores them.
    assert json.loads(json.dumps(_now(cname, g, funds))) == EXPECTED[f"{cname}/{g['grant_id']}"]


def test_the_fixtures_fire_every_rule_that_exists_today():
    """The parity above only proves something if every existing flag fired at least once."""
    labels = {f["label"].split(" ·")[0] for v in EXPECTED.values() for f in v["flags"]}
    want = {"Quarterly Report 1 overdue",          # REP-OVERDUE
            "UC overdue",                          # REP-OVERDUE-ACCT
            "Q2 due in 8d", "Audit due in 3d",     # REP-SOON, tied and account-level
            "No reporting dates",                  # REP-NODATES
            "Tranche held", "Slow replies",        # CONCERN, red and amber
            "No MoU", "No budget doc",             # DOC-MOU, DOC-BUDGET
            "Renewal not started",                 # REN-NOTSTARTED
            "No budget", "Budget mismatch", "Under-allocated",          # BUD-NONE / OVER / UNDER
            "Line budget not checked", "Line budget changed since FR check",
            "Line budget differs from MoU"}        # FR-UNCHECKED / CHANGED / DIFFERS
    assert want <= labels
    assert len(EXPECTED) == len(_CASES)
