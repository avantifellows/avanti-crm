"""Backfill last-contact for individual contacts that have none, by searching
the configured staff Gmail mailboxes (org config `sweep_mailboxes`) over the last 12 months. Found → set last_contact_on +
comm_status=Active + log a note; nothing → comm_status=Inactive.

"Nothing" must mean every mailbox was searched and came back empty. A search that raised, or
a mailbox whose token could not be used, is not evidence of no contact: before Nov 2026 a
Gmail outage marked real contacts Inactive. Such contacts are now left alone and counted in
`errors`, and the run exits 1 so job_runs shows it. Weekly (vm/cron/chains/nightly.sh).

Run on the VM (pulls the per-user tokens from GCS):
  python find_last_contact.py [--limit N] [--dry-run]
"""
from __future__ import annotations

import datetime
import os
import sys

import gcs_sync
import gmail_pull
import webdb

def _sweep_mailboxes() -> list:
    """Whose Gmail tokens this reads (token slugs). They name staff, so the list is private org
    config (`sweep_mailboxes`, org_config.py); empty → nothing is read."""
    import org_config
    return list(org_config.get("sweep_mailboxes", []) or [])

MAILBOXES = _sweep_mailboxes()
LOOKBACK = "12m"


def _services():
    out = []
    for slug in MAILBOXES:
        p = f"tokens/token_{slug}.json"
        try:
            gcs_sync.pull_file(p)
        except Exception as e:  # noqa: BLE001
            print(f"[gmail] pull {p}: {e}")
        if os.path.exists(p):
            try:
                out.append((slug, gmail_pull.service_from_user_token(p)))
            except Exception as e:  # noqa: BLE001
                print(f"[gmail] token {slug} unusable: {e}")
    return out


def _last_date(svc, email: str):
    q = f"(from:{email} OR to:{email}) newer_than:{LOOKBACK}"
    r = svc.users().messages().list(userId="me", q=q, maxResults=1).execute()
    msgs = r.get("messages", [])
    if not msgs:
        return None
    m = svc.users().messages().get(userId="me", id=msgs[0]["id"], format="metadata",
                                   metadataHeaders=["Date"]).execute()
    ts = int(m.get("internalDate", "0")) // 1000
    return datetime.date.fromtimestamp(ts).isoformat() if ts else None


def run(limit: int | None = None, dry_run: bool = False) -> dict:
    webdb.ensure_schema()
    svcs = _services()
    if not svcs:
        return {"error": "no usable mailboxes — re-auth tokens"}
    ind_names = {a["account_name"] for a in webdb.rows("accounts") if a.get("type") == "Individual"}
    todo = [c for c in webdb.rows("contacts")
            if (c.get("primary_email") or "").strip()
            and not (c.get("last_contact_on") or "").strip()
            and ((c.get("account") in ind_names) or str(c.get("contact_id", "")).startswith("C-IND-"))]
    stats = {"checked": 0, "found": 0, "inactive": 0, "unsure": 0, "errors": 0,
             "mailboxes": [s for s, _ in svcs],
             "missing_mailboxes": [m for m in MAILBOXES if m not in {s for s, _ in svcs}]}
    # Inactive is only safe to write when every mailbox we meant to search was searched.
    all_boxes = len(svcs) == len(MAILBOXES)
    for c in todo:
        if limit and stats["checked"] >= limit:
            break
        email = c["primary_email"].strip()
        best, failed = None, False
        for slug, svc in svcs:
            try:
                d = _last_date(svc, email)
            except Exception as e:  # noqa: BLE001 — counted and reported; never read as "no mail"
                print(f"[gmail] search FAILED in {slug} for {email}: {type(e).__name__}: {e}", file=sys.stderr)
                failed, d = True, None
                stats["errors"] += 1
            if d and (best is None or d > best):
                best = d
        stats["checked"] += 1
        if best:
            if not dry_run:
                webdb.update_fields("contacts", "contact_id", c["contact_id"],
                                    {"last_contact_on": best, "comm_status": "Active"})
                webdb.insert("contact_notes", {"contact_id": c["contact_id"], "ts": webdb.now_iso(),
                                               "user": "email-scan", "note": f"Last email {best} (staff inbox)"})
            stats["found"] += 1
        elif failed or not all_boxes:
            stats["unsure"] += 1          # left as it was: we could not look everywhere
        else:
            if not dry_run:
                webdb.update_fields("contacts", "contact_id", c["contact_id"], {"comm_status": "Inactive"})
            stats["inactive"] += 1
    return stats


if __name__ == "__main__":
    dry = "--dry-run" in sys.argv
    lim = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else None
    res = run(limit=lim, dry_run=dry)
    print(("[dry-run] " if dry else "") + "result:", res)
    sys.exit(1 if res.get("error") or res.get("errors") or res.get("missing_mailboxes") else 0)
