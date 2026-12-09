"""Persistent ignore-list of non-donor senders.

Travel agents, job-seekers, vendors, internal noise — senders we never want
surfaced as "unmatched email" tasks again. detect_questions skips them;
choosing "ignore" on a tagging task in the web app (server.resolveTagging)
appends to it.

Stores both full emails and bare domains. GCS-aware.
"""

from __future__ import annotations

import json
from pathlib import Path

import gcs_sync

PATH = "ignore_list.json"


def _load() -> dict:
    if not Path(PATH).exists():
        return {"emails": [], "domains": []}
    try:
        d = json.loads(Path(PATH).read_text())
        d.setdefault("emails", [])
        d.setdefault("domains", [])
        return d
    except Exception:
        return {"emails": [], "domains": []}


def _save(d: dict) -> None:
    Path(PATH).write_text(json.dumps(d, indent=2, sort_keys=True))
    gcs_sync.push_file(PATH)


def pull_from_gcs_if_configured() -> None:
    gcs_sync.pull_file(PATH)


def add_email(email: str) -> None:
    e = (email or "").lower().strip()
    if not e or "@" not in e:
        return
    d = _load()
    if e not in d["emails"]:
        d["emails"].append(e)
        _save(d)


def add_domain(domain: str) -> None:
    dom = (domain or "").lower().strip().lstrip("@")
    if not dom or "." not in dom:
        return
    d = _load()
    if dom not in d["domains"]:
        d["domains"].append(dom)
        _save(d)


def is_ignored(email: str) -> bool:
    e = (email or "").lower().strip()
    if not e:
        return False
    d = _load()
    if e in d["emails"]:
        return True
    domain = e.split("@", 1)[1] if "@" in e else ""
    return domain in d["domains"]
