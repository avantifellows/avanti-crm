"""Personal / HNI context per contact — birthdays, anniversaries, family,
interests, gift/dietary preferences, private notes.

Critical property: this file is NEVER overwritten by the pipeline. The CSV
re-ingestion and LLM enrichments leave it alone. Edits flow in via:
  - the bot (`update_personal` tool)
  - the Notion sync (manual edits in Notion → pulled back here)

Fields are all optional. The bot must ask before recording; nothing here
ever leaves Avanti's infra except via the Notion sync (which is in the
team's own workspace).
"""

import os
from datetime import datetime, timezone
from pathlib import Path
from threading import RLock

import pandas as pd
import datastore

PATH = datastore.path("contact_personal")

COLUMNS = [
    "contact_id",          # FK to contacts.parquet
    "account_id",          # denormalized for easy joins
    "full_name",           # denormalized for readability
    "birthday",            # YYYY-MM-DD or YYYY (year-only allowed)
    "anniversary",         # YYYY-MM-DD
    "spouse_name",
    "children",            # JSON: [{"name": "X", "year": 2015}, ...]
    "interests",           # comma-separated short tags
    "hobbies",             # free text
    "communication_pref",  # e.g. "WhatsApp, weekday evenings"
    "gift_pref",
    "dietary_pref",
    "private_notes",       # free text catch-all
    "important_dates",     # JSON: [{"label": "Daughter's graduation", "date": "..."}]
    "updated_at",
    "updated_by",
]

_lock = RLock()


def _load() -> pd.DataFrame:
    if not Path(PATH).exists():
        return pd.DataFrame(columns=COLUMNS)
    df = pd.read_parquet(PATH)
    for c in COLUMNS:
        if c not in df.columns:
            df[c] = None
    return df


def _save(df: pd.DataFrame) -> None:
    tmp = f"{PATH}.tmp.{os.getpid()}"
    df[COLUMNS].to_parquet(tmp, index=False)
    os.replace(tmp, PATH)


def get(contact_id: str) -> dict | None:
    df = _load()
    hit = df[df["contact_id"] == contact_id]
    if hit.empty:
        return None
    return hit.iloc[0].to_dict()


def upsert(
    contact_id: str,
    *,
    account_id: str | None = None,
    full_name: str | None = None,
    updated_by: str = "(unknown)",
    **fields,
) -> dict:
    """Set or update personal fields. Only supplied fields are touched.
    Pass None explicitly to clear a field."""
    allowed = set(COLUMNS) - {"contact_id", "updated_at"}
    for k in fields:
        if k not in allowed:
            return {"ok": False, "error": f"unknown field: {k}"}

    with _lock:
        df = _load()
        idx = df.index[df["contact_id"] == contact_id]
        if len(idx) == 0:
            row = {c: None for c in COLUMNS}
            row.update({
                "contact_id": contact_id,
                "account_id": account_id,
                "full_name": full_name,
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "updated_by": updated_by,
                **fields,
            })
            df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
        else:
            i = idx[0]
            for k, v in fields.items():
                df.at[i, k] = v
            if account_id is not None:
                df.at[i, "account_id"] = account_id
            if full_name is not None:
                df.at[i, "full_name"] = full_name
            df.at[i, "updated_at"] = datetime.now(timezone.utc).isoformat()
            df.at[i, "updated_by"] = updated_by

        _save(df)

    return {"ok": True, "contact_id": contact_id, "fields_updated": list(fields.keys())}


def for_account(account_id: str) -> pd.DataFrame:
    df = _load()
    return df[df["account_id"] == account_id]
