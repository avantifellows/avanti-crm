"""Flag rules, documents family: the agreement and the budget document on file.

Moved unchanged from compliance.flags() (Dec 2026, PR 2 of the grant page redesign). Only these
two documents are flagged (the Giving cell always used just these); the Agreements page owns
the full four (compliance.DOC_FIELDS). A blank or whitespace link is missing. These rules read
only the grant, so they are never unknown.

DOC-NEEDED (PR 7, switched off until docs/FLAGS.md decision 5): replaces both. Each document in
flag_decisions.DOCS_NEEDED_BY_DEFAULT is Needed unless marked Not needed (a flag_suppressions row,
code DOC-NEEDED, item = its link column, with a note); a blank link on a Needed one fires, one
result per document. A document marked Not needed still gets its result, which apply() then marks
switched off, so the box shows the grey line. While it is off, the same Not needed rows cover
DOC-MOU and DOC-BUDGET (flag_decisions.ALIASES).
"""
from __future__ import annotations

import flag_decisions as D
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


# Every document the grant page's Documents box lists, in its order: label, the grant column.
# DOCS_NEEDED_BY_DEFAULT says which are Needed; the rest are optional (shown, never counted).
DOCUMENTS = [("MoU / grant letter", "mou_link"), ("Proposal", "proposal_link"),
             ("Budget", "budget_link"), ("Reports", "reports_link"),
             ("KPIs", "kpi_link"), ("Drive folder", "folder_link")]


def _needed(g, ctx):
    out = []
    for i, (lab, col) in enumerate(DOCUMENTS):
        if col not in D.DOCS_NEEDED_BY_DEFAULT:
            continue
        if (g.get(col) or "").strip():
            out.append(clear(col))
        else:
            out.append(fired(f"{lab} missing", f"A needed document has no link: add the {lab} link in "
                             "Documents, or mark it Not needed with a note.", item=col, seq=i))
    return out


RULES = [
    Rule("DOC-MOU", "docs", "documents", COMMITTED, "amber", True,
         _missing("mou_link", "Committed grant with no signed agreement on file."), 40,
         "No MoU or agreement linked."),
    Rule("DOC-BUDGET", "docs", "documents", COMMITTED, "amber", True,
         _missing("budget_link", "Committed grant with no budget DOCUMENT linked. (Different from "
                                 "'No budget', which means the Budget app has no line items.)"), 41,
         "No budget document linked."),
    Rule("DOC-NEEDED", D.FAMILY["DOC-NEEDED"], "documents", COMMITTED, D.SEVERITY["DOC-NEEDED"], True,
         _needed, 42, "A document the grant needs has no link (each can be marked Not needed)."),
]
