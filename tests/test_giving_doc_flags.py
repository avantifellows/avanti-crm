"""Giving's "No MoU" / "No budget" flags, and what `grant_flexibility` does and does not excuse.

Flexibility is read off the GRANT's own `grant_flexibility` field, never off `cost_centre` —
that string names budget-app cost centres, and what a grant is FOR stays in the CRM (the
CRM/budget contract, rule 4). EXF-ORG is why: 36 named centres, 6 DLIs, and a cost-centre
tag reading "Flexible".

**It no longer excuses a budget** (16 Sep 2026). It briefly did, on the reasoning
that unrestricted money has nothing to allocate in advance; that was not safe, because five
flexible grants carry deliverable-linked indicators the budget app reports against. A
flexible grant budgets like any other — it may simply do it in ONE line, "General Funds",
which is where its DLI hangs. So the SPA's `_dshFlexCC` twin is gone (with its drift test:
there is only one implementation left to drift from), and every committed grant owes a
budget on Giving.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

import grant_guards
from conftest import PREVIEW_HTML as PREVIEW, preview_js

# (grant_flexibility, is_flexible?) — every value live in prod on 16 Sep 2026, plus the traps.
FLEXIBILITY = [
    ("Flexible", True),
    ("Flexible ", True),                              # a stored trailing space
    ("Flexible to be used within CoEs", True),
    ("Flexible to be used for CoEs", True),
    ("Restricted", False),
    ("Not Flexible", False),                          # the trap: contains "flex"
    ("Non-flexible", False),
    ("to be used for Girls in STEM", False),
    ("", False),                                      # blank is a question, not a permission
]


needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def test_python_says_which_grants_are_flexible():
    for v, want in FLEXIBILITY:
        assert grant_guards.is_flexible({"grant_flexibility": v}) is want, v


def test_a_flexible_cost_centre_tag_does_not_make_a_grant_flexible():
    """The EXF-ORG shape: the tag says flexible, the grant does not."""
    assert grant_guards.is_flexible({"cost_centre": "Flexible — Org Wide"}) is False



def test_a_grant_still_in_the_pipeline_owes_nothing():
    """An ask that hasn't been won has no agreement yet by definition — flagging it would
    bury the real gaps in noise. Same scope as the Agreements page.

    Ported (2026-09-23) from the client-side _dshDocGaps to the server-side owner,
    compliance.flags, when the Docs/Budget/needs cells became one Flags list. Same five
    statuses, same promise: no flags and no Health rating."""
    import compliance
    ctx = {"by_grant": {}, "by_acct": {}, "today": "2026-09-23", "acct_id": {}}
    for s in ("Sent", "Final stages of approval", "Qualified lead",
              "Rejected", "Grant Complete / Ended"):
        g = {"grant_id": "G", "account": "A", "status": s, "grant_flexibility": "Restricted",
             "mou_link": "", "budget_link": "", "reporting_frequency": "Quarterly"}
        assert compliance.flags(g, [], ctx) == [], s
        assert compliance.health(g, []) == "", s

