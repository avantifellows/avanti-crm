"""WhatsApp chats with CRM contacts, as account-timeline events (source=whatsapp).

WhatsApp has no server API we can read. The only copy of a team member's chats is the
WhatsApp desktop app's local database on their Mac, so the pull has two halves:

  1. The VM writes `targets.json` (this module, `write_targets`, run nightly by
     account_events): the live contacts on live accounts, by id, name and account. Only
     these people's chats may leave the Mac.
  2. The Mac (`scripts/whatsapp_push.sh` → `scripts/whatsapp_export.py`) copies
     targets.json down, reads its own ChatStorage read-only, keeps only the 1:1 chats and
     small groups that match a target, and copies `messages-<owner>.jsonl` up into the
     same folder. The Mac never writes the database.

  3. `events()` (here, nightly) turns those files into timeline rows, so reconcile can
     raise tasks from what was said on WhatsApp: a visit promised on a call that was then
     arranged in a WhatsApp group was invisible to it before.

The folder is `whatsapp_exports/` beside the live database (/data on the VM), never the
repo: it holds what donors wrote. AVANTI_WHATSAPP_DIR overrides it.

Privacy guard, applied on BOTH sides: a contact listed in org config `whatsapp_exclude`
(contact ids, e.g. family who are also event guests) is never a target and any of their
messages that do arrive are dropped. A contact on no account is never a target either.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pandas as pd

import live_db
import org_config

TARGETS = "targets.json"
MESSAGE_GLOB = "messages-*.jsonl"
MAX_CHARS = 1000          # one message; a pasted document must not crowd out the timeline


def export_dir() -> Path:
    return Path(os.environ.get("AVANTI_WHATSAPP_DIR")
                or os.path.join(os.path.dirname(os.path.abspath(live_db.path())), "whatsapp_exports"))


def excluded() -> set:
    """Contact ids whose chats never leave the Mac or enter the timeline (org config
    `whatsapp_exclude`). Read from the LIVE app_config, not org_config.get(): inside the
    pipeline that reads the throwaway mirror, which holds only the GCS seed, so an exclusion
    added in the live database would be missed (live_db explains the mirror)."""
    if "whatsapp_exclude" in org_config._overrides:          # tests
        v = org_config._overrides["whatsapp_exclude"]
    else:
        key = org_config.PREFIX + "whatsapp_exclude"
        raw = next((r.get("value") for r in live_db.rows("app_config") if r.get("key") == key), None)
        v = json.loads(raw) if raw else []
    return {str(x).strip() for x in (v or []) if str(x).strip()}


def targets(contacts: dict) -> list[dict]:
    """The contacts whose chats may be pulled. `contacts` is account_events.contact_accounts()
    (contact_id -> (account_id, full_name)); goes_by is added for matching a chat saved under
    a nickname."""
    skip = excluded()
    goes_by = {str(c["contact_id"]): str(c.get("goes_by") or "").strip()
               for c in live_db.rows("contacts")}
    return [{"contact_id": cid, "full_name": full, "goes_by": goes_by.get(cid, ""), "account_id": aid}
            for cid, (aid, full) in sorted(contacts.items())
            if cid not in skip and full]


def write_targets(contacts: dict) -> int:
    """Write targets.json for the Macs to pick up. Returns the number of targets."""
    d = export_dir()
    d.mkdir(parents=True, exist_ok=True)
    rows = targets(contacts)
    tmp = d / (TARGETS + ".tmp")
    tmp.write_text(json.dumps({"generated_at": pd.Timestamp.now(tz="UTC").isoformat(),
                               "targets": rows}, ensure_ascii=False))
    tmp.replace(d / TARGETS)
    return len(rows)


def events(contacts: dict) -> pd.DataFrame:
    """Every pushed message from a still-valid target, as account_events rows. The account is
    re-resolved from the contact as it stands tonight, not as it stood on the Mac: a contact
    moved to another account takes their chat history with them."""
    from account_events import EVENT_COLS
    d = export_dir()
    files = sorted(d.glob(MESSAGE_GLOB)) if d.exists() else []
    if not files:
        return pd.DataFrame(columns=EVENT_COLS)
    skip = excluded()
    rows, bad, unknown = [], 0, set()
    for f in files:
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                m = json.loads(line)
            except ValueError:
                bad += 1
                continue
            cid = str(m.get("contact_id") or "")
            if cid in skip:
                continue
            hit = contacts.get(cid)
            if not hit:
                unknown.add(cid)
                continue
            ts = pd.to_datetime(m.get("ts"), utc=True, errors="coerce")
            text = str(m.get("text") or "").strip()
            if pd.isna(ts) or not text:
                continue
            aid, full = hit
            chat = str(m.get("chat") or full)
            rows.append({
                "event_id": f"whatsapp:{aid}:{m.get('msg_id')}",
                "account_id": aid,
                "ts": ts.isoformat(),
                "source": "whatsapp",
                "channel": f"whatsapp: {chat}",
                "author": str(m.get("sender") or ""),
                "content": text[:MAX_CHARS],
                "ref_id": str(m.get("msg_id") or ""),
                "mailbox": str(m.get("owner") or ""),
            })
    if bad:
        # Loud: a half-copied file must not pass for "no WhatsApp activity".
        print(f"[whatsapp_events] {bad} unreadable line(s) in {d} — a push may have been cut off")
    if unknown:
        print(f"[whatsapp_events] {len(unknown)} contact id(s) in the push are no longer live "
              f"contacts on a live account — their messages dropped")
    out = pd.DataFrame(rows, columns=EVENT_COLS)
    return out.drop_duplicates(subset=["event_id"], keep="last")


if __name__ == "__main__":
    import account_events
    import datastore
    acc = pd.read_parquet(datastore.path("accounts"))
    n = write_targets(account_events.contact_accounts(acc))
    print(f"[whatsapp_events] wrote {n} target(s) to {export_dir() / TARGETS}")
