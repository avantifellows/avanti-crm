"""Durable sender-email → donor-account links, set by human replies.

When someone answers "this email belongs to <donor>", we record the
sender's email (or domain) → account_id here. process_emails consumes this
as an extra matching signal, so future mail from that sender attributes to
the right donor automatically. Survives parquet rebuilds (it's the source
of the link, not a derived row). GCS-aware.
"""

from __future__ import annotations

import json
from pathlib import Path

import gcs_sync

PATH = "donor_links.json"


def _load() -> dict:
    if not Path(PATH).exists():
        return {"emails": {}, "domains": {}}
    try:
        d = json.loads(Path(PATH).read_text())
        d.setdefault("emails", {})
        d.setdefault("domains", {})
        return d
    except Exception:
        return {"emails": {}, "domains": {}}


def _save(d: dict) -> None:
    Path(PATH).write_text(json.dumps(d, indent=2, sort_keys=True))
    gcs_sync.push_file(PATH)


def pull_from_gcs_if_configured() -> None:
    gcs_sync.pull_file(PATH)


def link_email(email: str, account_id: str) -> None:
    e = (email or "").lower().strip()
    if not e or "@" not in e or not account_id:
        return
    d = _load()
    d["emails"][e] = account_id
    _save(d)


def link_domain(domain: str, account_id: str) -> None:
    dom = (domain or "").lower().strip().lstrip("@")
    if not dom or "." not in dom or not account_id:
        return
    d = _load()
    d["domains"][dom] = account_id
    _save(d)


def account_for(email: str) -> str | None:
    e = (email or "").lower().strip()
    if not e:
        return None
    d = _load()
    if e in d["emails"]:
        return d["emails"][e]
    domain = e.split("@", 1)[1] if "@" in e else ""
    return d["domains"].get(domain)


def all_links() -> dict:
    return _load()
