"""Flag rules, documents family: the agreement and the budget document on file.

Moved unchanged from compliance.flags() (Dec 2026, PR 2 of the grant page redesign). Only these
two documents are flagged (the Giving cell always used just these); the Agreements page owns
the full four (compliance.DOC_FIELDS). A blank or whitespace link is missing. These rules read
only the grant, so they are never unknown.
"""
from __future__ import annotations

from flag_engine import COMMITTED, Rule, clear, fired

# The Giving cell has always flagged just these two; the Agreements page owns the full four.
GIVING_DOCS = [("No MoU", "mou_link"), ("No budget doc", "budget_link")]


def _missing(col: str, detail: str):
    label = dict((c, lab) for lab, c in GIVING_DOCS)[col]

    def check(g, ctx):
        if not (g.get(col) or "").strip():
            return fired(label, detail, item=col)
        return clear(col)
    return check


RULES = [
    Rule("DOC-MOU", "docs", "documents", COMMITTED, "amber", True,
         _missing("mou_link", "Committed grant with no signed agreement on file."), 40,
         "No MoU or agreement linked."),
    Rule("DOC-BUDGET", "docs", "documents", COMMITTED, "amber", True,
         _missing("budget_link", "Committed grant with no budget DOCUMENT linked. (Different from "
                                 "'No budget', which means the Budget app has no line items.)"), 41,
         "No budget document linked."),
]
