"""The grant page's Documents box, worked out on the server (grant page redesign, PR 7, Dec 2026).

WHY. The box listed six link fields with "missing" as the only state, so a grant that will never
have a proposal (an internal transfer) showed it missing forever. Akshay asked for documents to be
markable "Not needed", with the note visible on the row (FR call, 19–21 Dec 2026). Each document
is now Needed or Not needed:

  Needed       by default the four in flag_decisions.DOCS_NEEDED_BY_DEFAULT (MoU, Proposal,
               Budget, Reports). A blank link on one is what DOC-NEEDED flags (switched off until
               decision 5; meanwhile DOC-MOU and DOC-BUDGET flag the MoU and Budget as today).
  Not needed   a flag_suppressions row: code DOC-NEEDED, item = the link column, kind not_needed,
               with a required note, set through PR 3's setNotNeeded (or an admin default for a
               kind of grant, setFlagDefault). It leaves the count and never flags. It also covers
               today's DOC-MOU / DOC-BUDGET, so marking the MoU Not needed clears "No MoU" now.
  Optional     KPIs and the Drive folder: shown with their link, never counted.

The box title reads "Documents · N of M needed": M needed documents, N of them linked.
"""
from __future__ import annotations

import flag_decisions
import flag_suppressions
from flag_rules_docs import DOCUMENTS

CODE = "DOC-NEEDED"   # the code every document's Not needed is stored under (flag_decisions.ALIASES)


def _s(v) -> str:
    return str(v or "").strip()


def view(g: dict, snap: dict | None = None, who=None) -> dict:
    """{rows: [...], needed, have, title}. Each row: label, col, link, state (have | missing |
    not_needed | optional), and for not_needed `off` (flag_suppressions' switched_off shape, with
    `by_name` when `who` maps an email to a name). `snap` is flag_suppressions.snapshot()."""
    snap = flag_suppressions.snapshot() if snap is None else snap
    rows, needed, have = [], 0, 0
    for label, col in DOCUMENTS:
        link = _s(g.get(col))
        row = {"label": label, "col": col, "link": link}
        off = flag_suppressions.covering(snap, g, CODE, col)
        if off:
            if who:
                off = dict(off, by_name=who(off.get("by")))
            row.update(state="not_needed", off=off)
        elif col in flag_decisions.DOCS_NEEDED_BY_DEFAULT:
            needed += 1
            have += bool(link)
            row["state"] = "have" if link else "missing"
        else:
            row["state"] = "optional"
        rows.append(row)
    return {"rows": rows, "needed": needed, "have": have,
            "title": f"Documents · {have} of {needed} needed"}
