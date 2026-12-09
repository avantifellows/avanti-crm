"""Creating reporting obligations: one row (addReporting) or a dated series (addReportingSeries).

Moved out of server.py on 5 Dec 2026 (server.py may only shrink) when both learned to take the
input flags. Before, a row and its flags were two calls — addReporting, then setReportingInputs —
so a failure between them left a row with the wrong flags, and a retry of the pair added a second
row. That is what the connector hit writing the fundraising sheets into the CRM on 5 Dec. Now the
flags go in the same INSERT, and a series' rows go in in one transaction: all or nothing.

needs_program / needs_finance are optional and positional after the existing arguments, so every
older caller is unchanged. Left out (None), a row gets reporting_inputs.defaults (a UC needs
Finance); sent, they win, False included. setReportingInputs stays for changing them later.
"""
from __future__ import annotations

from calendar import monthrange
from datetime import date as _date

import reporting_inputs
import webdb

# Months between occurrences for each cadence (one-off = a single row, no recurrence).
FREQ = {"one-off": None, "monthly": 1, "quarterly": 3, "half-yearly": 6, "annual": 12}
SERIES_MAX = 60   # guardrail: never fan a single series past 60 rows


def add_months(d, months):
    """Add whole months to a date, clamping the day to the target month's length
    (Jan 31 + 1mo → Feb 28/29). Keeps a monthly series on a stable day-of-month."""
    m0 = d.month - 1 + months
    y = d.year + m0 // 12
    m = m0 % 12 + 1
    return _date(y, m, min(d.day, monthrange(y, m)[1]))


def _on(v) -> bool:
    """A checkbox from the form (true/false) or a chat ("1", "yes", "false")."""
    return v is True or str(v).strip().lower() in ("1", "true", "yes")


def input_flags(report_type: str, needs_program=None, needs_finance=None) -> dict:
    """The two flag columns for a new row: the type's defaults, overridden by whatever was sent."""
    out = {"needs_program": "", "needs_finance": "", **reporting_inputs.defaults(report_type)}
    if needs_program is not None:
        out["needs_program"] = "1" if _on(needs_program) else ""
    if needs_finance is not None:
        out["needs_finance"] = "1" if _on(needs_finance) else ""
    return out


def _parent(parentType, parentId):
    from server import _resolve_reporting_parent   # late import: server imports this module
    return _resolve_reporting_parent(parentType, parentId)


def _insert_all(rows: list[dict]) -> None:
    """Every row in one transaction: a failure part-way leaves none of them."""
    cols = list(rows[0])
    sql = (f'INSERT INTO reporting_timelines ({",".join(chr(34) + c + chr(34) for c in cols)}) '
           f'VALUES ({",".join("?" * len(cols))})')
    with webdb._conn() as c:
        c.executemany(sql, [[r[k] for k in cols] for r in rows])


def addReporting(user, parentType, parentId, reportType, reportFormat="", deadline="",
                 needs_program=None, needs_finance=None):
    """Create a reporting obligation under a grant ('grant') or account ('account'). needs_program /
    needs_finance (optional) set who must give input, in the same write; left out, a UC / finance
    report needs Finance and nothing else is ticked."""
    rtype = (reportType or "").strip()
    if not rtype:
        raise ValueError("report_type is required")
    if not str(deadline or "").strip():
        raise ValueError("deadline is required")
    grant_id, account_id = _parent(parentType, parentId)
    rid = webdb.new_id("REP")
    row = {"reporting_id": rid, "grant_id": grant_id, "account_id": account_id,
           "report_type": rtype, "report_format": str(reportFormat or "").strip(),
           **input_flags(rtype, needs_program, needs_finance),
           "deadline": str(deadline)[:10], "status": "open", "done_on": "",
           "created_by": user, "created_at": webdb.now_iso()}
    _insert_all([row])
    webdb.log_change("reporting_timelines", rid, "add", user,
                     [{"field": k, "old": "", "new": v} for k, v in row.items()
                      if v and k not in ("reporting_id", "created_at")])
    return {"ok": True, "id": rid}


def series_dates(frequency, start, count=0, end=""):
    """The deadlines a series makes. Raises ValueError on a bad frequency / start / bound."""
    freq = (frequency or "one-off").strip().lower()
    if freq not in FREQ:
        raise ValueError(f"bad frequency {frequency!r} (one-off/monthly/quarterly/half-yearly/annual)")
    start = str(start or "")[:10]
    if not start:
        raise ValueError("start date is required")
    try:
        cur = _date(*map(int, start.split("-")))
    except (ValueError, TypeError):
        raise ValueError("start date must be YYYY-MM-DD")
    step = FREQ[freq]
    dates = [cur]
    if step is None:
        return freq, dates
    end = str(end or "")[:10]
    try:
        n = int(count or 0)
    except (TypeError, ValueError):
        n = 0
    if n <= 0 and not end:
        raise ValueError("provide a count or an end date for a recurring series")
    limit = min(n, SERIES_MAX) if n > 0 else SERIES_MAX
    # Anchor every occurrence to the ORIGINAL start day (step*i months on), so a series that
    # started on the 31st stays on month-end and never drifts earlier because one short month
    # clamped it (Jan 31 → Apr 30 → Jul 31, not Jul 30).
    i = 1
    while len(dates) < limit:
        nxt = add_months(cur, step * i)
        if end and nxt.isoformat() > end:
            break
        dates.append(nxt)
        i += 1
    return freq, dates


def addReportingSeries(user, parentType, parentId, reportType, reportFormat="",
                       frequency="one-off", start="", count=0, end="",
                       needs_program=None, needs_finance=None):
    """Create a recurring reporting obligation in one call — e.g. monthly for a year = 12 rows.
    Every row shares a `series_id` so the cadence can be edited/deleted as a unit, but each
    occurrence stays its OWN dated row (per-period mark-done, the 14-day nudge). `one-off` makes a
    single row. Bound the series with `count` occurrences or an `end` date (capped at 60).
    needs_program / needs_finance (optional) go on every row in the same transaction."""
    rtype = (reportType or "").strip()
    if not rtype:
        raise ValueError("report_type is required")
    freq, dates = series_dates(frequency, start, count, end)
    grant_id, account_id = _parent(parentType, parentId)
    sid = webdb.new_id("RSER")
    fmt = str(reportFormat or "").strip()
    flags = input_flags(rtype, needs_program, needs_finance)
    now = webdb.now_iso()
    rows = [{"reporting_id": webdb.new_id("REP"), "series_id": sid, "grant_id": grant_id,
             "account_id": account_id, "report_type": rtype, "report_format": fmt, **flags,
             "deadline": dt.isoformat(), "status": "open", "done_on": "",
             "created_by": user, "created_at": now} for dt in dates]
    _insert_all(rows)
    ids = [r["reporting_id"] for r in rows]
    webdb.log_change("reporting_timelines", sid, "add-series", user,
                     [{"field": "report_type", "old": "", "new": rtype},
                      {"field": "frequency", "old": "", "new": freq},
                      {"field": "count", "old": "", "new": str(len(ids))},
                      *[{"field": k, "old": "", "new": v} for k, v in flags.items() if v]])
    return {"ok": True, "series_id": sid, "ids": ids, "count": len(ids)}
