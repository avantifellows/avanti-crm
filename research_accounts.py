"""Per-account web research: CSR / philanthropy / giving intel.

One Gemini call per account WITH Google Search grounding (llm_utils.gemini_search).
We store the LLM summary + source links only — no file downloads (avoids copyright
reproduction and the download-permission rule).

Staleness-gated: a row is re-researched only when it's missing or older than
AVANTI_RESEARCH_MAX_AGE_DAYS (default 30), so the daily pipeline run is a cheap
no-op once everything is fresh; ~monthly each account refreshes.

Writes a `research` parquet table (the web app serves it on the account view).
Pure helpers are unit-tested.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time

import pandas as pd

import datastore
import llm_utils

RESEARCH_COLS = ["account_id", "account_name", "researched_on", "csr_focus", "recent_giving",
                 "csr_mandate", "foundation_arm", "key_people", "confidence", "summary",
                 "next_steps", "comms_emails", "sources"]
MAX_AGE_DAYS = int(os.environ.get("AVANTI_RESEARCH_MAX_AGE_DAYS", "30"))
COMMS_MAX = 12  # email threads pulled into the internal-context blob

_PROMPT = """You are briefing a fundraiser at an education nonprofit (Avanti Fellows) on one donor/prospect. Combine EXTERNAL web research with the INTERNAL context provided below.
Organization: {name}
{legal}{domain}
Use web search for recent, factual CSR / philanthropy / giving information. Then write an internal-facing briefing grounded in BOTH the web findings and the internal context.

== Internal context (our own comms + donations; may be empty) ==
{internal}

Return ONLY JSON, no prose:
{{
 "csr_focus": ["funding/giving theme they support", ...],
 "recent_giving": ["YYYY-MM — grant / pledge / CSR announcement", ...],
 "csr_mandate": "e.g. India 2% CSR pool size, foundation endowment — or empty string",
 "foundation_arm": "name of their philanthropic/CSR arm, or empty string",
 "key_people": ["CSR / foundation lead — title", ...],
 "confidence": "high | medium | low",
 "summary": "4-6 sentences: who they are, giving posture, our relationship/history (from internal context), how it maps to Avanti. Bold key facts with **…**. Fact-grounded — do not invent.",
 "next_steps": ["concrete follow-up action implied by the internal context", ...]
}}
If little is found, use empty arrays/strings and confidence "low". Do not invent facts."""


def _s(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()


def build_prompt(account_name: str, legal_name: str = "", domain: str = "",
                 internal: str = "") -> str:
    legal = f"Legal name: {legal_name}\n" if legal_name and legal_name != account_name else ""
    dom = f"Website: {domain}\n" if domain else ""
    return _PROMPT.format(name=account_name, legal=legal, domain=dom,
                          internal=internal or "(none on file)")


_GENERIC_EMAIL_DOMAINS = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com",
                          "icloud.com", "me.com", "aol.com", "avantifellows.org",
                          "avantifellowsusa.org"}


def _email_addrs(*fields) -> list[str]:
    out = []
    for f in fields:
        out += re.findall(r"[\w.+\-]+@[\w.\-]+\.\w+", str(f or "").lower())
    return out


def internal_comms(name: str, domain: str, contact_emails: list[str],
                   emails_df, max_threads: int = COMMS_MAX) -> tuple[str, list[str]]:
    """Scan already-pulled email (matched OR not) for the org name, its domain,
    or any known contact address in any header/subject/snippet. Returns a compact
    comms-history blob + a list of *candidate* external addresses we've corresponded
    with that aren't already known contacts ('possible emails' to surface)."""
    if emails_df is None or getattr(emails_df, "empty", True):
        return "", []
    name_l = name.lower().strip()
    dom = (domain or "").lower().strip()
    known = {e.lower() for e in contact_emails if e}

    def matches(r) -> bool:
        blob = " ".join(_s(r.get(c)) for c in
                        ("sender", "to_recipients", "cc_recipients", "subject", "snippet")).lower()
        if name_l and len(name_l) >= 5 and name_l in blob:
            return True
        if dom and dom in blob:
            return True
        return bool(known) and any(e in blob for e in known)

    hits = emails_df[emails_df.apply(matches, axis=1)]
    if hits.empty:
        return "", []
    hits = hits.sort_values("ts", ascending=False)

    lines, cands = [], []
    for _, r in hits.head(max_threads).iterrows():
        ts = _s(r.get("ts"))[:10]
        subj = _s(r.get("subject"))[:120]
        frm = _s(r.get("sender"))[:60]
        lines.append(f"[{ts}] {frm} — {subj}")
    for _, r in hits.iterrows():
        for e in _email_addrs(r.get("sender"), r.get("to_recipients"), r.get("cc_recipients")):
            d = e.split("@", 1)[1] if "@" in e else ""
            if e in known or d in _GENERIC_EMAIL_DOMAINS:
                continue
            if dom and d == dom and e not in cands:
                cands.append(e)
    blob = "Recent correspondence:\n" + "\n".join(lines)
    return blob, cands[:10]


def untagged_discord_mentions(name: str, max_lines: int = 8) -> str:
    """Grep the raw messages of general/untagged fundraising channels (e.g.
    fundraising-core) for the org name — surfaces discussion not in a donor
    channel. Best-effort: no-op if the raw L1 files aren't present."""
    name_l = (name or "").lower().strip()
    if len(name_l) < 5:
        return ""
    import glob
    out = []
    try:
        import discord_in
        general = {g.lower() for g in getattr(discord_in, "GENERAL_CHANNELS", set())}
    except Exception:
        general = set()
    for path in glob.glob("data/discord_channels/*.parquet"):
        try:
            df = pd.read_parquet(path)
        except Exception:
            continue
        cname = _s(df["channel_name"].iloc[0]).lower() if "channel_name" in df.columns and len(df) else ""
        if general and cname not in general:
            continue
        if "content" not in df.columns:
            continue
        hit = df[df["content"].astype(str).str.lower().str.contains(re.escape(name_l), na=False)]
        for _, r in hit.head(max_lines).iterrows():
            out.append(f"[#{cname}] {_s(r.get('author'))}: {_s(r.get('content'))[:160]}")
        if len(out) >= max_lines:
            break
    return ("General-channel mentions:\n" + "\n".join(out[:max_lines])) if out else ""


def parse_research(text: str) -> dict:
    raw = llm_utils.strip_fences(text or "")
    d = {}
    try:
        d = json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                d = json.loads(m.group(0))
            except Exception:
                d = {}

    def lst(k):
        v = d.get(k) or []
        if isinstance(v, list):
            return [_s(x) for x in v if _s(x)]
        return [_s(v)] if _s(v) else []

    return {
        "csr_focus": lst("csr_focus"),
        "recent_giving": lst("recent_giving"),
        "csr_mandate": _s(d.get("csr_mandate")),
        "foundation_arm": _s(d.get("foundation_arm")),
        "key_people": lst("key_people"),
        "confidence": (_s(d.get("confidence")) or "low").lower(),
        "summary": _s(d.get("summary")),
        "next_steps": lst("next_steps"),
    }


def is_stale(researched_on, now=None, days: int = MAX_AGE_DAYS) -> bool:
    if not _s(researched_on):
        return True
    now = now or pd.Timestamp.now(tz="UTC")
    ts = pd.to_datetime(researched_on, utc=True, errors="coerce")
    if pd.isna(ts):
        return True
    return (now - ts).days >= days


def research_account(account_name: str, legal_name: str = "", domain: str = "",
                     internal: str = "", comms_emails: list[str] | None = None) -> dict:
    text, sources = llm_utils.gemini_search(
        build_prompt(account_name, legal_name, domain, internal))
    d = parse_research(text)
    d["sources"] = sources
    d["comms_emails"] = comms_emails or []
    return d


def _row(aid, name, now, d) -> dict:
    return {
        "account_id": aid, "account_name": name, "researched_on": now.strftime("%Y-%m-%d"),
        "csr_focus": " · ".join(d["csr_focus"]), "recent_giving": " | ".join(d["recent_giving"]),
        "csr_mandate": d["csr_mandate"], "foundation_arm": d["foundation_arm"],
        "key_people": " · ".join(d["key_people"]), "confidence": d["confidence"],
        "summary": d["summary"], "next_steps": "\n".join(f"- {x}" for x in d.get("next_steps", [])),
        "comms_emails": " · ".join(d.get("comms_emails", [])),
        "sources": json.dumps(d.get("sources", [])),
    }


def run_research(force: bool = False, limit: int | None = None, throttle: float = 1.0):
    force = force or os.environ.get("AVANTI_RESEARCH_FORCE", "0") == "1"
    if limit is None and os.environ.get("AVANTI_RESEARCH_LIMIT"):
        limit = int(os.environ["AVANTI_RESEARCH_LIMIT"])
    if not llm_utils.gemini_available():
        print("[research_accounts] no Gemini (service_account.json) — skipping", file=sys.stderr)
        return
    accounts = datastore.read("accounts")
    prev = datastore.read("research") if datastore.exists("research") else pd.DataFrame(columns=RESEARCH_COLS)
    prev_by = {r["account_id"]: r.to_dict() for _, r in prev.iterrows()} if not prev.empty else {}
    now = pd.Timestamp.now(tz="UTC")

    # Internal-context sources (best-effort; the merged briefing degrades cleanly
    # when any are absent). emails: surface comms history + candidate addresses.
    emails_df = datastore.read("emails") if datastore.exists("emails") else None
    contacts = datastore.read("contacts") if datastore.exists("contacts") else pd.DataFrame()
    emails_by_acct: dict = {}
    if not contacts.empty and "account_id" in contacts.columns:
        for aid, sub in contacts.dropna(subset=["account_id"]).groupby("account_id"):
            emails_by_acct[aid] = [_s(e) for e in sub.get("primary_email", []) if _s(e)]

    rows, done = [], 0
    for _, a in accounts.iterrows():
        aid = a["account_id"]
        name = _s(a.get("account_name"))
        old = prev_by.get(aid)
        fresh = old is not None and not force and not is_stale(old.get("researched_on"), now)
        capped = limit is not None and done >= limit
        if fresh or capped:
            if old is not None:
                rows.append(old)
            continue
        try:
            comms_blob, comms_emails = internal_comms(
                name, _s(a.get("domain")), emails_by_acct.get(aid, []), emails_df)
            disc = untagged_discord_mentions(name)
            internal = "\n\n".join(x for x in (comms_blob, disc) if x)
            d = research_account(name, _s(a.get("legal_name")), _s(a.get("domain")),
                                 internal=internal, comms_emails=comms_emails)
            rows.append(_row(aid, name, now, d))
            done += 1
            print(f"[research_accounts] {aid}: {d['confidence']} · "
                  f"{len(d.get('sources', []))} sources · {len(comms_emails)} cand-emails", file=sys.stderr)
            if throttle:
                time.sleep(throttle)
        except Exception as e:  # noqa: BLE001
            print(f"[research_accounts] {aid} failed: {type(e).__name__}: {e}", file=sys.stderr)
            if old is not None:
                rows.append(old)

    research = pd.DataFrame(rows, columns=RESEARCH_COLS)
    datastore.write(research, "research")
    print(f"[research_accounts] researched {done} new/stale; {len(research)} rows total")


def main():
    run_research()


if __name__ == "__main__":
    main()
