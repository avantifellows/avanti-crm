"""The open-item merge rules for the account summaries (summaries.py).

Until Dec 2026 this module was also a nightly step of its own: a "where things stand" brief per
donor with a live grant (table `account_briefs`, pipeline step 7h), shown on the account page.
The AI account summary replaced it (the internal PLAN-summaries doc §7, not in this repo). What is left is the part that
must not drift, which the summaries still use every night:
  * an item is only resolved when the reply names a date and what resolved it -- a bare or
    hedged "resolved" keeps it open (removing a real problem is the expensive mistake);
  * a prior item the reply forgets is kept, not dropped;
  * a new item that repeats an open one is dropped;
  * past key dates are filtered by code, not trusted to the model.
"""
from __future__ import annotations

import difflib
from datetime import date

STALE_DAYS = 45
RESOLVED_KEEP_DAYS = 21
MAX_OPEN = 10


def _d(s) -> str:
    """'YYYY-MM-DD' or '' -- anything that is not a real date is not a date."""
    s = str(s or "")[:10]
    try:
        date.fromisoformat(s)
        return s
    except ValueError:
        return ""


def _strs(v, n=12) -> list[str]:
    out = []
    for x in (v or [])[:n]:
        s = x if isinstance(x, str) else " — ".join(str(y) for y in x.values()) \
            if isinstance(x, dict) else str(x)
        s = " ".join(s.split())
        if s:
            out.append(s[:400])
    return out


def merge(prior: dict, reply: dict, today: str, max_open: int = MAX_OPEN) -> dict:
    """Fold a reply into last night's brief. The rules that must not drift live here.
    `max_open` caps the open items kept (summaries.py keeps all and shows the first 10)."""
    prior = prior or {}
    open_prev = {i["id"]: dict(i) for i in prior.get("needs_attention", [])}
    resolved = [r for r in prior.get("resolved", [])
                if _d(r.get("resolved_on")) and
                (date.fromisoformat(today) - date.fromisoformat(r["resolved_on"])).days
                <= RESOLVED_KEEP_DAYS]
    verdicts = {str(p.get("id")): p for p in reply.get("prior_items") or [] if isinstance(p, dict)}
    still = []
    for iid, item in open_prev.items():
        v = verdicts.get(iid, {})
        st = str(v.get("status") or "").lower()
        on, how = _d(v.get("resolved_on")), " ".join(str(v.get("how") or "").split())
        # A hedged "how" is not a resolution: the model sometimes marks an item resolved while
        # saying it is unclear. Removing a real open problem is the expensive mistake.
        hedged = any(w in how.lower() for w in ("unclear", "not clear", "not sure", "unknown",
                                                 "may have", "might have", "possibly"))
        if st == "resolved" and on and how and not hedged and on >= (item.get("since") or ""):
            resolved.append({"id": iid, "text": item["text"], "resolved_on": on, "how": how[:300]})
            continue
        if st == "open":
            if str(v.get("text") or "").strip():
                item["text"] = " ".join(str(v["text"]).split())[:400]
            item["last_seen"] = max(item.get("last_seen") or "", _d(v.get("last_seen")))
        still.append(item)                       # open, no_news, forgotten, or unproven resolve
    n = max([int(i[1:]) for i in list(open_prev) + [r["id"] for r in resolved]
             if str(i)[1:].isdigit()] + [0])
    for new in reply.get("new_items") or []:
        text = " ".join(str((new or {}).get("text") if isinstance(new, dict) else new).split())
        if not text or any(difflib.SequenceMatcher(None, text.lower(), s["text"].lower()).ratio()
                           > 0.8 for s in still):
            continue
        n += 1
        since = _d(new.get("since")) if isinstance(new, dict) else ""
        seen = _d(new.get("last_seen")) if isinstance(new, dict) else ""
        still.append({"id": f"N{n}", "text": text[:400], "since": since or today,
                      "last_seen": seen or since or today})
    for item in still:
        ls = _d(item.get("last_seen"))
        item["stale"] = bool(ls) and (date.fromisoformat(today) - date.fromisoformat(ls)).days > STALE_DAYS
    still.sort(key=lambda i: (i["stale"], -(date.fromisoformat(_d(i.get("last_seen")) or "1970-01-01")
                                            .toordinal())))
    kd = [{"date": _d(k.get("date")), "what": " ".join(str(k.get("what") or "").split())[:200]}
          for k in reply.get("key_dates") or [] if isinstance(k, dict)]
    return {"standing": " ".join(str(reply.get("standing") or "").split())[:900],
            "going_well": _strs(reply.get("going_well"), 8),
            "needs_attention": still[:max_open],
            "resolved": sorted(resolved, key=lambda r: r["resolved_on"], reverse=True),
            "suggested_moves": _strs(reply.get("suggested_moves"), 8),
            "key_dates": sorted([k for k in kd if k["date"] and k["date"] >= today and k["what"]],
                                key=lambda k: k["date"]),
            "people": _strs(reply.get("people"), 12)}
