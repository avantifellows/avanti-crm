"""Pull the last N days of Gmail threads to data/gmail_*.json files.

Auth: per-user OAuth tokens (token_<user>.json in tokens/ or project root),
created when each staff member authorises via the sign-in helper. Each person
grants read-only access to their own inbox — no admin-level impersonation.

Privacy filter: drops private one-to-one mail — only keeps messages with 3+
distinct addresses across From/To/Cc (any domain). A 1:1 between two people is
excluded; anything with a third participant (extra recipient or Cc) is kept.

Retention: per-day output files. Pair with cleanup.py to delete > 30 days.

CLI flags:
  --days N              window length if --start not given (default 30)
  --start YYYY-MM-DD    inclusive
  --end   YYYY-MM-DD    exclusive
  --since-last-run      pull only since latest existing data per user
"""

import argparse
import glob
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

from googleapiclient.discovery import build

import contact_hygiene

PAGE_SIZE = 100
DATA_DIR = "data"

# Shared, provider-agnostic helpers (privacy filter, token discovery, watermark).
from email_common import EMAIL_RE, slug, count_distinct_addresses, recipient_names  # noqa: F401,E402
from email_common import discover_user_tokens as _discover_user_tokens
from email_common import load_user_credentials
from email_common import latest_pull_date_for as _latest_pull_date_for
from email_common import write_watermark as _write_watermark


def discover_user_tokens() -> list[tuple[str, str]]:
    """token_<slug>.json under tokens/ and the project root."""
    return _discover_user_tokens("token")


def service_from_user_token(token_path: str):
    return build("gmail", "v1", credentials=load_user_credentials(token_path))


# Uniform entry point for the EmailEngine (each provider exposes connect + pull).
def connect(token_path: str):
    return service_from_user_token(token_path)


def header(headers, name):
    for h in headers:
        if h["name"].lower() == name.lower():
            return h["value"]
    return None


def split_emails(s):
    if not s:
        return []
    out = []
    for chunk in s.split(","):
        c = chunk.strip()
        if "<" in c:
            c = c.split("<")[-1].rstrip(">")
        if c:
            out.append(c.strip())
    return out


# 1:1 mail is normally dropped (< min_people) as personal noise — but a 1:1 with
# an EXTERNAL ORGANISATION is a real donor/partner reply we must never miss
# (e.g. a donor replying directly to one of us: jane.doe@example.com). Our
# own domains and free-mail providers don't count as an organisation.
_FREE_MAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.co.uk",
    "hotmail.com", "outlook.com", "outlook.in", "live.com", "msn.com",
    "icloud.com", "me.com", "mac.com", "aol.com", "protonmail.com", "proton.me",
    "rediffmail.com", "ymail.com", "zoho.com", "gmx.com",
}
_AVANTI_DOMAINS = {"avantifellows.org", "avantifellowsusa.org"}


# Shared team mailboxes. Mail from or to one of these is the organisation writing,
# not a person's private 1:1 - e.g. the co-CEOs' event thank-you and "sorry we
# missed you" notes, which go to one guest at a time from ceos@ and were being
# dropped as personal noise. Keep them even below the min-people floor.
_SHARED_MAILBOXES = {"ceos@avantifellows.org"}


def _shared_mailbox_on_thread(*headers) -> bool:
    """True if any From/To/Cc address is a shared team mailbox (see _SHARED_MAILBOXES)."""
    for s in headers:
        for addr in split_emails(s):
            if addr.lower().strip() in _SHARED_MAILBOXES:
                return True
    return False


def _keep_below_floor(frm, to, cc) -> bool:
    """A message under the min-people floor is still kept when it is a donor/partner
    reply (external organisation) or comes from or goes to a shared team mailbox."""
    return _external_org_on_thread(frm, to, cc) or _shared_mailbox_on_thread(frm, to, cc)


def _external_org_on_thread(*headers) -> bool:
    """True if any From/To/Cc address is an external organisation (not free-mail,
    not one of our domains) — keep such 1:1 mail even below the min-people floor."""
    for s in headers:
        for addr in split_emails(s):
            dom = addr.split("@")[-1].lower().strip()
            if dom and dom not in _FREE_MAIL_DOMAINS and dom not in _AVANTI_DOMAINS:
                return True
    return False


def latest_pull_date_for(label: str) -> datetime | None:
    return _latest_pull_date_for(label, "gmail", DATA_DIR)


def pull(svc, label: str, start: datetime, end: datetime, min_people: int, query: str | None = None):
    window = f"after:{start.strftime('%Y/%m/%d')} before:{end.strftime('%Y/%m/%d')}"
    if query:
        # Enrichment: a caller-supplied Gmail search (e.g. 'from:cisco.com OR
        # to:cisco.com'), still scoped to the date window.
        query = f"{window} ({query})"
    else:
        query = f"{window} (in:inbox OR in:sent) -in:draft -in:spam -in:trash"
    # One batch per pull START DAY, not per month. A month key made every nightly run delete the
    # whole month's dumps and rewrite them with only its ~2-day window, so mail from earlier in
    # the month dropped out of emails.parquet (Oct 2026: 3-11 Oct fell to ~10/day from ~100).
    # Overlapping windows are safe: link_profiles de-duplicates messages by id.
    batch = start.strftime("%Y%m%d")
    print(f"\nUser: {label}  Batch: {batch}  Query: {query}", flush=True)

    for f in glob.glob(os.path.join(DATA_DIR, f"gmail_{label}_{batch}_p*.json")):
        os.remove(f)

    page_token = None
    page = 0
    total_kept = 0
    total_filtered_personal = 0
    while True:
        page += 1
        res = svc.users().threads().list(
            userId="me", q=query, maxResults=PAGE_SIZE, pageToken=page_token,
        ).execute()
        stubs = res.get("threads", [])
        if not stubs:
            break

        threads_out = []
        for stub in stubs:
            t = svc.users().threads().get(
                userId="me", id=stub["id"], format="metadata",
                metadataHeaders=["From", "To", "Cc", "Subject", "Date"],
            ).execute()
            msgs_out = []
            for m in t.get("messages", []):
                h = m.get("payload", {}).get("headers", [])
                frm = header(h, "From")
                to = header(h, "To")
                cc = header(h, "Cc")

                if (count_distinct_addresses(frm, to, cc) < min_people
                        and not _keep_below_floor(frm, to, cc)):
                    total_filtered_personal += 1
                    continue

                date_iso = None
                d_hdr = header(h, "Date")
                if d_hdr:
                    try:
                        from email.utils import parsedate_to_datetime
                        date_iso = parsedate_to_datetime(d_hdr).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                    except Exception:
                        pass
                # parseaddr/getaddresses are comma-safe: a display name like
                # "Doe, Jane" <jane@example.com> has a comma INSIDE the quotes,
                # which split_emails would shred (losing the address → the build
                # then treats the donor reply as non-external and drops it).
                from email.utils import parseaddr, getaddresses
                sender_name, sender_email = parseaddr(frm or "")
                sender_addr = (sender_email or "").strip().lower() or (split_emails(frm) or [""])[0]
                to_pairs = [(n, e.strip().lower()) for n, e in getaddresses([to or ""]) if e]
                cc_pairs = [(n, e.strip().lower()) for n, e in getaddresses([cc or ""]) if e]
                to_addrs = [e for _, e in to_pairs]
                cc_addrs = [e for _, e in cc_pairs]
                msgs_out.append({
                    "id": m["id"],
                    "date": date_iso,
                    "labelIds": m.get("labelIds", []),
                    "sender": sender_addr,
                    "sender_name": contact_hygiene.unquote_name(sender_name),
                    "toRecipients": to_addrs,
                    "ccRecipients": cc_addrs,
                    # The To/Cc display names, which used to be dropped here. Contact
                    # discovery has no other source for a recipient's name, so without
                    # them it guessed one from the email local part — which is where
                    # 'V Kapur' and '92 Harmanpreet' came from.
                    "recipientNames": recipient_names(to_pairs + cc_pairs),
                    "subject": header(h, "Subject") or "",
                    "snippet": m.get("snippet", ""),
                    "viewing_user": label,
                })
            if msgs_out:
                threads_out.append({"id": t["id"], "messages": msgs_out, "viewing_user": label})
                total_kept += len(msgs_out)

        if threads_out:
            out_path = os.path.join(DATA_DIR, f"gmail_{label}_{batch}_p{page:02d}.json")
            with open(out_path, "w") as f:
                json.dump({"threads": threads_out, "nextPageToken": res.get("nextPageToken")}, f)
            print(f"  page {page}: {len(threads_out)} threads, {total_kept} kept msgs → {out_path}", flush=True)

        page_token = res.get("nextPageToken")
        if not page_token:
            break

    print(f"  ✓ {label}: {total_kept} msgs kept, {total_filtered_personal} filtered out (1:1, <{min_people} people)", flush=True)
    return total_kept


def search_messages(svc, query, start, end, min_people=1, cap=200):
    """Ad-hoc Gmail search → up to `cap` message dicts in the window. Mirrors
    pull()'s extraction + privacy filter, but RETURNS the messages and writes
    nothing — so an interactive search can't clobber the nightly dumps in data/.
    Gmail search syntax in `query` (e.g. 'from:cisco.com OR to:cisco.com')."""
    from email.utils import parsedate_to_datetime
    window = f"after:{start.strftime('%Y/%m/%d')} before:{end.strftime('%Y/%m/%d')}"
    q = f"{window} ({query})" if query else f"{window} (in:inbox OR in:sent) -in:draft -in:spam -in:trash"
    out: list[dict] = []
    page_token = None
    while len(out) < cap:
        res = svc.users().threads().list(
            userId="me", q=q, maxResults=min(PAGE_SIZE, cap - len(out)), pageToken=page_token,
        ).execute()
        stubs = res.get("threads", [])
        if not stubs:
            break
        for stub in stubs:
            t = svc.users().threads().get(
                userId="me", id=stub["id"], format="metadata",
                metadataHeaders=["From", "To", "Cc", "Subject", "Date"],
            ).execute()
            for m in t.get("messages", []):
                h = m.get("payload", {}).get("headers", [])
                frm, to, cc = header(h, "From"), header(h, "To"), header(h, "Cc")
                if (count_distinct_addresses(frm, to, cc) < min_people
                        and not _keep_below_floor(frm, to, cc)):
                    continue
                date_iso = None
                d_hdr = header(h, "Date")
                if d_hdr:
                    try:
                        date_iso = parsedate_to_datetime(d_hdr).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
                    except Exception:
                        pass
                from email.utils import parseaddr, getaddresses
                _sn, _se = parseaddr(frm or "")
                out.append({
                    "date": date_iso,
                    "sender": (_se or "").strip().lower() or (split_emails(frm) or [""])[0],
                    "to": [e.strip().lower() for _, e in getaddresses([to or ""]) if e],
                    "cc": [e.strip().lower() for _, e in getaddresses([cc or ""]) if e],
                    "subject": header(h, "Subject") or "", "snippet": m.get("snippet", ""),
                    "is_sent": "SENT" in m.get("labelIds", []),
                })
                if len(out) >= cap:
                    break
            if len(out) >= cap:
                break
        page_token = res.get("nextPageToken")
        if not page_token:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--start")
    ap.add_argument("--end")
    ap.add_argument("--since-last-run", action="store_true")
    ap.add_argument("--min-people", type=int, default=3,
                    help="require at least N distinct addresses in From/To/Cc; drops private 1:1 mail (default 3)")
    args = ap.parse_args()

    os.makedirs(DATA_DIR, exist_ok=True)
    end_dt = (
        datetime.strptime(args.end, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if args.end else datetime.now(timezone.utc)
    )
    start_dt = (
        datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if args.start else end_dt - timedelta(days=args.days)
    )

    user_tokens = discover_user_tokens()
    if not user_tokens:
        sys.exit(
            "\nERROR: no per-user OAuth tokens found.\n"
            "Each staff member must authorise via the sign-in helper to create their token.\n"
            "Tokens are expected at tokens/token_<slug>.json or token_<slug>.json.\n"
        )

    failures: list[tuple[str, str]] = []
    total_kept = 0

    print(f"[gmail_pull] {len(user_tokens)} token(s) found")
    for token_path, label in user_tokens:
        try:
            svc = service_from_user_token(token_path)
            user_start = start_dt
            if args.since_last_run:
                latest = latest_pull_date_for(label)
                if latest is not None:
                    user_start = latest - timedelta(days=2)
            total_kept += pull(svc, label, user_start, end_dt, args.min_people)
            # Advance the watermark to THIS pull's end so the next --since-last-run
            # resumes from here, not from the newest email (which never moves for
            # inactive users → endless full re-pull).
            _write_watermark(label, "gmail", end_dt)
        except Exception as e:
            print(f"  ✗ {token_path}: {type(e).__name__}: {str(e)[:200]}", flush=True)
            failures.append((token_path, str(e)[:200]))

    print(f"\n=== Done: {total_kept} messages kept. ===")
    if failures:
        print(f"\nFailures ({len(failures)}):")
        for u, err in failures:
            print(f"  - {u}: {err}")


if __name__ == "__main__":
    main()
