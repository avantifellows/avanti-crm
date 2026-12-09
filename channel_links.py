"""Durable Discord-channel → donor-account links + ignored channels.

account_brief fuzzy-matches channels to accounts by name; when that fails a
channel surfaces as a tagging task in the web app. The team's choice ("link to
Acme Corp" / "ignore") is recorded here so:
  - linked channels attribute to the right account in the brief, and
  - ignored / general channels are never surfaced as a task again.

GCS-aware. Keyed by channel_name (channel ids drift across recreations).
"""

from __future__ import annotations

import json
from pathlib import Path

import gcs_sync

PATH = "channel_links.json"


def _norm(name: str) -> str:
    return (name or "").lower().lstrip("#").strip()


def _load() -> dict:
    if not Path(PATH).exists():
        return {"links": {}, "ignored": []}
    try:
        d = json.loads(Path(PATH).read_text())
        d.setdefault("links", {})
        d.setdefault("ignored", [])
        return d
    except Exception:
        return {"links": {}, "ignored": []}


def _save(d: dict) -> None:
    Path(PATH).write_text(json.dumps(d, indent=2, sort_keys=True))
    gcs_sync.push_file(PATH)


def pull_from_gcs_if_configured() -> None:
    gcs_sync.pull_file(PATH)


def link_channel(channel_name: str, account_id: str) -> None:
    n = _norm(channel_name)
    if not n or not account_id:
        return
    d = _load()
    d["links"][n] = account_id
    _save(d)


def ignore_channel(channel_name: str) -> None:
    n = _norm(channel_name)
    if not n:
        return
    d = _load()
    if n not in d["ignored"]:
        d["ignored"].append(n)
        _save(d)


def account_for(channel_name: str) -> str | None:
    return _load()["links"].get(_norm(channel_name))


def is_ignored(channel_name: str) -> bool:
    return _norm(channel_name) in _load()["ignored"]


def all_links() -> dict:
    """Return {normalized_channel_name: account_id}."""
    return dict(_load()["links"])
