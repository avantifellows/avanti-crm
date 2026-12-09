"""Open-question store — things the pipeline needs a human to decide.

When the nightly job can't confidently resolve something (an email from an
unknown sender, a fundraising channel with no matching donor, an ambiguous
donor), it files an open question here. These surface as **tagging tasks in
the web app**, where the team resolves them (link / new donor / ignore) — see
server.resolveTagging. Each question keeps a stable, never-reused number so a
reference always points at the same question.

Append-only for new questions; status is updated in place. GCS-aware so state
survives Cloud Run's ephemeral filesystem. (Questions used to be posted to
#fundraising-crm-bot for numbered replies; that Discord loop is retired.)
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import gcs_sync
import datastore

PATH = datastore.path("open_questions")
COLUMNS = [
    "question_id", "display_number", "kind", "question_text", "context", "candidates",
    "suggested_owner", "status", "resolution", "created_at", "resolved_at",
]
KINDS = {"unmatched_email", "new_channel", "ambiguous_donor", "followup", "other"}
STATUSES = {"open", "resolved", "stale"}


def _load() -> pd.DataFrame:
    if not Path(PATH).exists():
        return pd.DataFrame(columns=COLUMNS)
    return pd.read_parquet(PATH)


def _save(df: pd.DataFrame) -> None:
    tmp = f"{PATH}.tmp.{os.getpid()}"
    df.to_parquet(tmp, index=False)
    os.replace(tmp, PATH)
    gcs_sync.push_file(PATH)


def pull_from_gcs_if_configured() -> None:
    gcs_sync.pull_file(PATH)


def _next_id(df: pd.DataFrame, today: str) -> str:
    prefix = f"Q-{today}-"
    todays = [q for q in df["question_id"].tolist() if isinstance(q, str) and q.startswith(prefix)]
    n = len(todays) + 1
    return f"{prefix}{n:02d}"


def dedup_key(kind: str, context: dict) -> str:
    """Stable key to avoid re-asking the same question across runs."""
    if kind == "unmatched_email":
        return f"unmatched_email:{(context.get('sender') or '').lower()}"
    if kind == "new_channel":
        return f"new_channel:{context.get('channel_id') or context.get('channel_name')}"
    if kind == "ambiguous_donor":
        return f"ambiguous_donor:{(context.get('query') or '').lower()}"
    if kind == "followup":
        # Keyed on a stable topic slug so a re-worded ask about the same thing
        # (optionally scoped to an account) collapses to one tracked item.
        topic = (context.get("topic") or "").lower().strip()
        acct = (context.get("account") or "").lower().strip()
        return f"followup:{acct}:{topic}" if acct else f"followup:{topic}"
    return f"other:{json.dumps(context, sort_keys=True)[:120]}"


def existing_open_keys(include_resolved: bool = True) -> set[str]:
    """Dedup keys for questions we should NOT re-ask. Includes resolved by
    default (don't nag about an answered item); stale ones are excluded so
    they can resurface."""
    df = _load()
    if df.empty:
        return set()
    statuses = {"open", "resolved"} if include_resolved else {"open"}
    out = set()
    for _, r in df[df["status"].isin(statuses)].iterrows():
        try:
            ctx = json.loads(r["context"]) if r["context"] else {}
        except Exception:
            ctx = {}
        out.add(dedup_key(r["kind"], ctx))
    return out


def _next_display_number(df: pd.DataFrame) -> int:
    """Monotonic: one greater than the highest display number EVER used,
    across ALL statuses (open, resolved, stale). Numbers are never recycled.

    Why monotonic and not "lowest free": a display number is a stable, permanent
    handle on one question. Reusing a resolved question's number for a later one
    would make a stale reference resolve to the WRONG question. (This originally
    guarded the Discord numbered-reply loop, now retired; the web triage UI keys
    off question_id, but stable numbers are still the right invariant.)"""
    if df.empty or "display_number" not in df.columns:
        return 1
    mx = 0
    for n in df["display_number"]:
        if pd.notna(n):
            try:
                mx = max(mx, int(n))
            except (TypeError, ValueError):
                pass
    return mx + 1


def append(kind: str, question_text: str, *, context: dict | None = None,
           candidates: list | None = None, suggested_owner: str | None = None) -> str:
    if kind not in KINDS:
        kind = "other"
    df = _load()
    today = datetime.now(timezone.utc).strftime("%Y%m%d")
    qid = _next_id(df, today)
    row = {
        "question_id": qid,
        "display_number": _next_display_number(df),
        "kind": kind,
        "question_text": question_text,
        "context": json.dumps(context or {}),
        "candidates": json.dumps(candidates or []),
        "suggested_owner": suggested_owner or "",
        "status": "open",
        "resolution": "",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "resolved_at": "",
    }
    df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
    _save(df)
    return qid


def open_items() -> pd.DataFrame:
    df = _load()
    if df.empty:
        return df
    out = df[df["status"] == "open"].copy()
    if "display_number" in out.columns:
        out["_n"] = pd.to_numeric(out["display_number"], errors="coerce").fillna(9999)
        out = out.sort_values(["_n", "created_at"]).drop(columns="_n")
    else:
        out = out.sort_values("created_at")
    return out.reset_index(drop=True)


def resolve(question_id: str, resolution: str) -> bool:
    df = _load()
    if df.empty:
        return False
    mask = df["question_id"] == question_id
    if not mask.any():
        return False
    df.loc[mask, "status"] = "resolved"
    df.loc[mask, "resolution"] = resolution
    df.loc[mask, "resolved_at"] = datetime.now(timezone.utc).isoformat()
    _save(df)
    return True


def mark_stale(older_than_days: int = 7) -> int:
    df = _load()
    if df.empty:
        return 0
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=older_than_days)
    created = pd.to_datetime(df["created_at"], utc=True, errors="coerce")
    mask = (df["status"] == "open") & (created < cutoff)
    n = int(mask.sum())
    if n:
        df.loc[mask, "status"] = "stale"
        _save(df)
    return n
