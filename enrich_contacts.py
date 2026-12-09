"""Enrich account contacts via one grounded LinkedIn lookup: current job title +
LinkedIn URL (Gemini web search, structured JSON), plus a Gmail search
(the co-CEO) for a missing email.

The single contact-enrichment script: targets every contact LINKED to an
account (account_id set) that's missing a LinkedIn URL or title — not just
event attendees. Safe by default: fills BLANK job_title/linkedin/email. With
--overwrite it also refreshes an existing job_title when the search returns a
confident different one (designations go stale). Names are never auto-changed.
Idempotent — a contact with a LinkedIn URL is skipped on re-runs. Preview unless
--apply.

  python enrich_contacts.py [--limit N] [--apply] [--overwrite] [--all]
Run on the VM (contact DB + Gmail tokens + Vertex). Manual/periodic — one
Gemini search per contact, so use --limit; not wired into the nightly pipeline.
"""
from __future__ import annotations

import json
import re
import sys

import llm_utils
import webdb
from event_attendees import _gmail_services, _gmail_email_for

LINKEDIN_RE = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/in/[^\s)\"'<>]+", re.I)


def _s(v) -> str:
    return "" if v is None else str(v).strip()


def _clean_linkedin(url: str) -> str:
    m = LINKEDIN_RE.search(url or "")
    return m.group(0).rstrip("/.,") if m else ""


def _search(name: str, org: str) -> tuple[str, str]:
    """One web-grounded lookup → (job_title, linkedin_url). Structured JSON with a
    regex fallback so a non-JSON reply still yields a LinkedIn URL."""
    q = (f"Find the current professional details for '{name}'"
         + (f" who works at '{org}'" if org else "")
         + ". Use web search. Return ONLY JSON, no prose:\n"
         '{"job_title": "<current title, or empty>", "linkedin": "<full https LinkedIn profile URL, or empty>"}')
    try:
        txt, _ = llm_utils.gemini_search(q, max_tokens=220)
    except Exception:  # noqa: BLE001
        return "", ""
    title, linkedin = "", ""
    try:
        d = json.loads(llm_utils.strip_fences(txt))
        title = _s(d.get("job_title"))
        linkedin = _clean_linkedin(_s(d.get("linkedin")))
    except Exception:  # noqa: BLE001
        m = re.search(r"TITLE:\s*(.+?)\s*(?:\|\||$)", txt, re.I)
        title = m.group(1).strip().strip(".") if m else ""
        linkedin = _clean_linkedin(txt)
    if title.lower() in ("unknown", "n/a", "none", "not found", ""):
        title = ""
    return title[:80], linkedin


def run(limit: int | None = None, apply: bool = False, overwrite: bool = False,
        all_contacts: bool = False) -> dict:
    webdb.ensure_schema()
    # Every contact linked to an account (account_id set). --all also includes
    # unlinked contacts (broader, noisier). Event-attendee-only gating is gone.
    cs = [c for c in webdb.rows("contacts")
          if all_contacts or _s(c.get("account_id"))]
    svcs = _gmail_services() if apply or limit else []
    stats = {"checked": 0, "title": 0, "linkedin": 0, "email": 0, "name_flags": 0}
    for c in cs:
        if limit and stats["checked"] >= limit:
            break
        name, org = _s(c.get("full_name")), _s(c.get("organisation"))
        cur_title, cur_li, cur_em = _s(c.get("job_title")), _s(c.get("linkedin")), _s(c.get("primary_email"))
        need_search = (not cur_title) or (not cur_li) or overwrite  # title/linkedin come from search
        need_email = (not cur_em) and bool(svcs)
        if not need_search and not need_email:  # already complete — skip search (idempotent re-runs)
            continue
        stats["checked"] += 1
        title, linkedin = _search(name, org) if need_search else ("", "")
        upd = {}
        if title and (not cur_title or (overwrite and title.lower() != cur_title.lower())):
            upd["job_title"] = title
        if linkedin and not cur_li:
            upd["linkedin"] = linkedin
        if need_email:
            em = _gmail_email_for(name, name.split()[-1] if name.split() else "", svcs)
            if em:
                upd["primary_email"] = em
        if upd:
            print("  %-28s %s" % (name[:28], {k: v[:50] for k, v in upd.items()}))
            for k in upd:
                stats[{"job_title": "title", "linkedin": "linkedin", "primary_email": "email"}[k]] += 1
            if apply:
                webdb.update_fields("contacts", "contact_id", c["contact_id"], upd)
                webdb.log_change("contacts", c["contact_id"], "enrich", "enrich",
                                 [{"field": k, "old": _s(c.get(k)), "new": v} for k, v in upd.items()])
    return stats


if __name__ == "__main__":
    lim = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    print(("[apply] " if "--apply" in sys.argv else "[preview] ") + "enriching contact LinkedIn/title...")
    print("result:", run(limit=lim, apply="--apply" in sys.argv,
                         overwrite="--overwrite" in sys.argv, all_contacts="--all" in sys.argv))
