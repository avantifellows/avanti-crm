"""Which teams a reporting obligation needs input from — Program and/or Finance.

The FR team's ask (2026-10-05): a report due to a donor usually needs a program update from Ops,
a financial update from Finance, or both, and those people should hear it is coming instead of
being chased the week it is due. Each reporting row now carries two flags:

  * `needs_program` = "1" → the grant's Ops PoC becomes a co-owner of the report task, so it
    lands on their Tasks page in the same 14-day lead window as the FR owner's.
  * `needs_finance` = "1" → the task says so. Finance staff are not CRM team members, so the FR
    owner stays the one who asks them (2026-10-05). That is a label, not routing.

Both are TEXT flags: "1" or "" (never 0). One task per report, not one per team, so marking the
report done still closes it for everyone.
"""
from __future__ import annotations

import re

import webdb
from apierrors import UserError

FLAGS = (("needs_program", "Program"), ("needs_finance", "Finance"))

# Utilisation certificates and finance/utilisation reports are finance documents, so they need
# Finance by default (the FR team + 2026-10-05). Matches "UC", "Audited UC",
# "Utilization Certificate (Company Certified)", "Finance / Utilization Reports",
# "Interim Financial report" — British or American spelling. The reporting form uses the same
# pattern (_RT_UC in Preview.html) to pre-tick the box.
_UC = re.compile(r"\bUC\b|utili[sz]ation|financ", re.I)


def is_uc(report_type: str) -> bool:
    """True for a report type that needs Finance by default (UC, utilisation, financial)."""
    return bool(_UC.search(report_type or ""))


def defaults(report_type: str) -> dict:
    """Flags a NEW reporting row starts with. The form then sends the checkbox state, so a person
    who unticks Finance on a UC still wins."""
    return {"needs_finance": "1"} if is_uc(report_type) else {}


def label(r: dict) -> str:
    """' · needs Program + Finance input', or '' when neither is ticked."""
    parts = [name for col, name in FLAGS if (r.get(col) or "") == "1"]
    return (" · needs %s input" % " + ".join(parts)) if parts else ""


def owners(fr_owner: str, grant: dict | None, r: dict) -> str:
    """The report task's owners: the FR owner, plus the grant's Ops PoC when a program update
    is needed. An account-level row has no grant and so no Ops PoC — it stays with FR."""
    out = [x.strip() for x in str(fr_owner or "").split(",") if x.strip()]
    if (r.get("needs_program") or "") == "1":
        for x in str((grant or {}).get("ops_poc") or "").split(","):
            x = x.strip()
            if x and x not in out:
                out.append(x)
    return ",".join(out)


def setReportingInputs(user, target, program=False, finance=False, series=False):
    """Set both flags on one reporting row (target = reporting_id) or on every occurrence of a
    recurring series (series=True, target = series_id). Change-logged per row."""
    on = lambda v: v is True or str(v).strip().lower() in ("1", "true", "yes")   # "false" from a chat is off
    col = "series_id" if on(series) else "reporting_id"
    rows = webdb.rows("reporting_timelines", f"{col}=?", (target,)) if target else []
    if not rows:
        raise UserError(f"No reporting deadline found for {target!r}.")
    fields = {"needs_program": "1" if on(program) else "", "needs_finance": "1" if on(finance) else ""}
    for r in rows:
        changes = [{"field": k, "old": r.get(k) or "", "new": v}
                   for k, v in fields.items() if (r.get(k) or "") != v]
        if changes:
            webdb.update_fields("reporting_timelines", "reporting_id", r["reporting_id"], fields)
            webdb.log_change("reporting_timelines", r["reporting_id"], "edit", user, changes)
    return {"ok": True, "updated": len(rows)}
