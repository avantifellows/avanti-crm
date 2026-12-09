"""Shared helpers for the per-provider email pullers (gmail_pull, calendar_pull).

These were duplicated verbatim (or near-verbatim, differing only by file prefix)
in both modules. Centralised here so the two pullers stay in lock-step — and so
the pure logic (privacy filter, token discovery, incremental watermark) is
unit-testable without touching the provider APIs. This is the foundation for a
unified pull engine; the provider-specific auth/fetch stays in each module.
"""
from __future__ import annotations

import glob
import json
import os
import re
import traceback
from datetime import datetime

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
DATA_DIR = "data"

# Addresses that are syntactically fine but must never be mailed: bounce/relay
# paths, no-reply mailboxes, and the transactional senders of SaaS products that
# get scraped into contacts from email threads. Mailchimp rejects these outright
# (400 invalid), so an unfiltered push errors on every one of them, every night.
# Deliberately narrow — matched on the system MAILBOX, not the domain, because a
# real person can work at a vendor (a LinkedIn employee's @linkedin.com address is
# a legitimate contact; its invitations@ system mailbox is not). googlegroups.com is the
# one whole-domain exclusion: it addresses a list, never a person.
# Grow this list when a push surfaces a new system sender.
JUNK_EMAIL_RE = re.compile(
    r"(\.bounces\.|bounces\.google|(?<![a-z])no[-._]?reply|(?<![a-z])do[-._]?not[-._]?reply|mailer-daemon|postmaster|"
    r"notifications?@|@doclist|@docos|"
    r"\binvitations?@|\bconfirm@|\baccount-?services@|"
    r"@googlegroups\.)", re.I)


# Shared/functional mailboxes: an address the organisation owns, not a person. Mailing
# one as "Dear Hr" is the giveaway.
ROLE_LOCALS = frozenset({
    "info", "admin", "support", "hr", "accounts", "accounting", "contact", "contactus",
    "careers", "sales", "office", "team", "enquiry", "enquiries", "help", "service",
    "billing", "finance", "marketing", "media", "press", "hello", "mail", "general",
    "reception", "donate", "donations", "communications", "partnerships", "recruitment",
    "jobs", "feedback", "query", "queries", "webmaster", "postmaster", "automated",
    "community", "notifications", "updates", "newsletter", "subscribe", "unsubscribe",
    "alerts", "news", "offers", "promo", "care", "customercare", "helpdesk", "grants",
    "hello-there", "everyone", "all", "staff", "members", "volunteers",
})

FREE_MAIL_DOMAINS = frozenset({
    "gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "yahoo.co.uk",
    "yahoo.in", "hotmail.com", "hotmail.co.uk", "outlook.com", "icloud.com", "me.com",
    "mac.com", "aol.com", "live.com", "msn.com", "rediffmail.com", "protonmail.com",
    "proton.me", "ymail.com", "mail.com", "gmx.com", "zoho.com", "yandex.com",
})

# A token that makes a local part functional no matter what surrounds it, so
# 'team-duediligence@' and 'bounce-mnnn….110058@' are caught alongside plain 'hr@'.
FUNCTIONAL_TOKENS = frozenset({
    "duediligence", "automated", "noreply", "donotreply", "mailerdaemon", "mailer",
    "bounce", "bounces", "notification", "notifications", "newsletter", "unsubscribe",
    "webmaster", "postmaster", "autoreply", "robot", "daemon", "listserv",
})

# Email service providers and bulk-send infrastructure. An address on one of these is
# a campaign sender, never a donor: an address @<digits>.brevosend.com is Brevo's plumbing.
ESP_DOMAINS = frozenset({
    "brevosend.com", "sendgrid.net", "mailgun.org", "mailgun.net", "mcsv.net",
    "mailchimpapp.net", "rsgsv.net", "sparkpostmail.com", "amazonses.com",
    "mandrillapp.com", "createsend.com", "ccsend.com", "constantcontact.com",
    "icontact.com", "aweber.com", "activehosted.com", "hubspotemail.net",
    "klaviyomail.com", "sendinblue.com", "mailjet.com", "postmarkapp.com",
    "mailerlite.com", "customeriomail.com", "exct.net", "cust-sender.com",
    "bnc3.mailjet.com", "sailthru.com", "responsys.net", "eloqua.com",
})

# Subdomain labels that mark bulk/transactional infrastructure. Only consulted when the
# domain actually HAS a subdomain (3+ labels), so 'mail.com' the provider is untouched
# while 'mail.adobe.com' and 'em9974.updates.rapido.bike' are caught.
BULK_SUBDOMAIN_LABELS = frozenset({
    "bounce", "bounces", "bounced", "click", "clicks", "link", "links",
    "updates", "pages", "engage", "engagement", "reply", "replies", "notify",
    "notification", "notifications", "alerts", "mktg", "campaign", "campaigns",
    "sender", "mailer", "tx", "txn", "transactional", "ibt", "mgt", "mcmap",
    "envfrom", "bnc", "noreply", "no-reply", "broadcast",
})
# Deliberately NOT here: 'mail', 'email', 'e', 'info', 'news', 'marketing', 'send',
# 'smtp', 'list(s)', 'auto'. Those are ordinary mail hosts for real organisations —
# 'student2020@email.college.example.in' is a student, not a campaign. The bulk senders that
# use them ('mail@mail.example.com', 'marketing@engage.example.com') are already caught by
# their role local part, so dropping these labels costs nothing and stops false hits.

# Only a '.com/.org/.net' tail counts as a domain stuffed into the local part. '.co' and
# '.in' are too common inside real names — 'asha.example.co@example.com' and
# 'ravi.test.in@example.com' are people, not list plumbing.
_TLD_TAIL_RE = re.compile(r"\.(com|org|net)$", re.I)


def non_person_email(email: str) -> str:
    """Classify an address that is not a human being. Returns a short flag, or '' when
    the address looks like a real person's mailbox.

    Flags: 'role' (shared/functional mailbox), 'esp' (bulk-send infrastructure),
    'bulk-subdomain' (campaign/transactional sending domain), 'domain-as-local'
    (the local part IS a domain, e.g. 'avantifellows.org@' at a vendor's list host — list plumbing),
    'machine' (a message id or hash used as a local part).

    One definition, shared by the CRM, the Mailchimp push and the import tooling, so a
    sender excluded in one place is excluded everywhere. Grow the sets above rather
    than starting a private list at the call site.
    """
    e = (email or "").strip().lower()
    if not e or "@" not in e:
        return ""
    local, _, domain = e.rpartition("@")
    labels = domain.split(".")

    if domain in ESP_DOMAINS or any(domain.endswith("." + d) for d in ESP_DOMAINS):
        return "esp"
    if len(labels) >= 3:
        sub = labels[0]
        # 'em9974', '10929179' — a numbered sending host
        if (sub in BULK_SUBDOMAIN_LABELS or sub.isdigit()
                or re.fullmatch(r"(em|e|mail|smtp|bnc)\d+", sub)):
            return "bulk-subdomain"
    # 'avantifellows.org@<vendor list host>' — a domain stuffed into the local part is how
    # vendors key a per-customer list address. Never applied on a consumer provider,
    # where such a local part is just someone's name.
    if _TLD_TAIL_RE.search(local) and domain not in FREE_MAIL_DOMAINS:
        return "domain-as-local"

    tokens = {t for t in re.split(r"[-._+]+", local) if t}
    # 'no.reply.alerts' splits into {no, reply, alerts}, so 'noreply' is never a token —
    # that is how Chase's alert mailbox became a contact. Match the spelled-out words as a
    # token SEQUENCE, so 'bruno.reply' (a name) is not caught the way a substring would.
    spelled = " ".join(t for t in re.split(r"[-._+]+", local) if t)
    if local in ROLE_LOCALS or tokens & FUNCTIONAL_TOKENS or \
            re.search(r"\b(no reply|do not reply)\b", spelled):
        return "role"
    if len(tokens) > 1 and tokens <= ROLE_LOCALS:
        return "role"        # 'help-desk@', 'info.team@'
    # A hex/uuid local part is a message id, not a name:
    # 0109019e880feb49-b03e6b1f-4fd0-422f-9eb4-…@support.amaha.health
    if len(local) >= 16 and re.fullmatch(r"[0-9a-f][0-9a-f-]*", local):
        return "machine"
    if local.count("-") >= 3 and len(local) >= 20:
        return "machine"
    return ""


def mailable_email(email: str) -> bool:
    """True when `email` is a real, mailable address — non-empty, has an '@', and
    isn't a bounce/no-reply/system sender (JUNK_EMAIL_RE) or a non-person mailbox
    (`non_person_email`). Every path that pushes contacts outward (Mailchimp) or
    proposes them for a list must gate on this."""
    e = (email or "").strip().lower()
    if not e or "@" not in e or JUNK_EMAIL_RE.search(e):
        return False
    return not non_person_email(e)


def slug(s: str) -> str:
    """Filesystem-safe label from a user identifier (lowercase, alnum, ≤30)."""
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")[:30]


def count_distinct_addresses(*fields: str) -> int:
    """Distinct email addresses (any domain) across the given header fields.
    A private one-to-one has 2; anything with a third participant has 3+. This is
    the privacy filter both pullers apply to drop 1:1 mail."""
    found = set()
    for field in fields:
        if not field:
            continue
        for m in EMAIL_RE.findall(field):
            found.add(m.lower())
    return len(found)


def recipient_names(pairs: list[tuple[str, str]]) -> dict[str, str]:
    """{address: display name} from parsed (name, address) header pairs, skipping the
    addresses that carried no name. The pullers keep this so that contact discovery has
    a real name for a To/Cc participant; without it the only fallback is guessing a name
    from the email local part, which is what produced 'V Kapur' and '92 Harmanpreet'."""
    out: dict[str, str] = {}
    for name, addr in pairs:
        a = (addr or "").strip().lower()
        n = (name or "").strip().strip('"').strip()
        if a and n and "@" not in n and a not in out:
            out[a] = n
    return out


def with_display_names(addrs: list[str], names: dict[str, str] | None) -> str:
    """Join header addresses for the emails table, re-attaching each display name the
    pull captured: 'Asha Example <asha@example.org>, bare@example.net'. Parse it
    back with `email.utils.getaddresses` — never a plain split on ',', because a display
    name legitimately contains one ('"Doe, Jane" <jane@example.com>')."""
    names = names or {}
    out = []
    for a in addrs:
        n = names.get((a or "").strip().lower(), "")
        out.append(f'"{n}" <{a}>' if n else a)
    return ", ".join(out)


def sync_tokens_from_gcs(prefix: str) -> int:
    """Best-effort: pull `tokens/<prefix>_*.json` from the GCS bucket into the
    local `tokens/` dir, so a fresh session / git worktree / other machine sees a
    token authorised through the WEB sign-in (server.py writes those only to GCS,
    never to local disk). No-op without AVANTI_GCS_BUCKET; never raises.

    Downloads a blob when the local copy is missing or older than the GCS object,
    so a token refreshed locally (newer mtime) is not clobbered by a stale remote.
    Returns the number of files fetched."""
    bucket = os.environ.get("AVANTI_GCS_BUCKET")
    if not bucket:
        return 0
    fetched = 0
    try:
        from google.cloud import storage
        os.makedirs("tokens", exist_ok=True)
        for blob in storage.Client().list_blobs(bucket, prefix=f"tokens/{prefix}_"):
            if not blob.name.endswith(".json"):
                continue
            local = blob.name  # 'tokens/<prefix>_<slug>.json' → lands in local tokens/
            if (os.path.exists(local) and blob.updated
                    and blob.updated.timestamp() <= os.path.getmtime(local)):
                continue  # local is same-or-newer (e.g. a local token refresh) — keep it
            blob.download_to_filename(local)
            fetched += 1
    except Exception as e:  # noqa: BLE001 — token sync is best-effort
        print(f"[email_common] GCS token sync skipped ({type(e).__name__}: {e})", flush=True)
    return fetched


def discover_user_tokens(prefix: str) -> list[tuple[str, str]]:
    """[(token_path, label)] for every <prefix>_<slug>.json under tokens/ and the
    project root (where the auth web service writes). `prefix` is 'token' for
    Gmail and Calendar. Pulls web-authorised tokens down from GCS first
    (no-op without AVANTI_GCS_BUCKET) so the pull works in any session."""
    sync_tokens_from_gcs(prefix)
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    candidates = sorted(glob.glob(f"tokens/{prefix}_*.json") + glob.glob(f"{prefix}_*.json"))
    rx = re.compile(rf"{re.escape(prefix)}_(.+)\.json$")
    for path in candidates:
        m = rx.match(os.path.basename(path))
        if not m:
            continue
        label = m.group(1)
        if label in seen:
            continue
        seen.add(label)
        out.append((path, label))
    return out


def _web_client() -> tuple[str, str] | None:
    """(client_id, client_secret) of the CRM's OAuth web client, from WEB_OAUTH_CLIENT_JSON
    (the Secret Manager value the web app signs people in with), or None if unset."""
    raw = os.environ.get("WEB_OAUTH_CLIENT_JSON")
    if not raw:
        return None
    cfg = json.loads(raw)
    w = cfg.get("web") or cfg.get("installed") or {}
    return (w["client_id"], w["client_secret"]) if w.get("client_id") and w.get("client_secret") else None


def load_user_credentials(token_path: str):
    """A refreshed Google credential for one stored token_<slug>.json. Every reader of a
    user token goes through here (Gmail/Calendar pull, Contacts sync, health check, send).

    Two things it does that a bare `Credentials.from_authorized_user_file` does not:

    1. Authenticates with the web client's CURRENT secret. A token file carries the
       client_secret it was minted with. On 2026-10-17 the client secret was rotated and the
       old one deleted, so every token minted before then failed to refresh with
       `invalid_client` and 16 mailboxes stopped syncing for two weeks. The refresh token
       itself was still valid: it is bound to the client id, not the secret.
    2. Refreshes for the user's WHOLE grant and rewrites the `scopes` record from what Google
       says the new access token carries. A refresh that names scopes gets an access token cut
       down to those, and the record is only ever what the file says. gmail_pull used to load
       with gmail.readonly and write that back, so on 2026-10-31 one user's record shrank to
       gmail.readonly; the Contacts sync (has_scope) then skipped them silently for days, and
       even if it hadn't, every refresh would have asked Google for a Gmail-only token. Asking
       for no scope returns everything granted, and tokeninfo tells us what that is, so a
       record narrowed by any past bug heals on the next refresh.

    Writes the file back only when it refreshed or healed the secret."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    with open(token_path) as f:
        info = json.load(f)
    changed = False
    cur = _web_client()
    if cur and info.get("client_id") == cur[0] and info.get("client_secret") != cur[1]:
        info["client_secret"] = cur[1]
        changed = True
    scopes = info.get("scopes")
    creds = Credentials.from_authorized_user_info({k: v for k, v in info.items() if k != "scopes"})
    if not creds.valid:
        if not (creds.expired and creds.refresh_token):
            raise RuntimeError(f"{token_path}: token invalid and not refreshable")
        creds.refresh(Request())
        changed = True
        try:
            scopes = granted_scopes(creds.token)
        except Exception:  # noqa: BLE001 — the token still works; only the record stays as it was
            print(f"[email_common] {token_path}: could not read granted scopes, record unchanged",
                  flush=True)
            traceback.print_exc()
    if changed:
        out = json.loads(creds.to_json())
        if scopes:
            out["scopes"] = scopes
        with open(token_path, "w") as f:
            json.dump(out, f)
    return creds


def granted_scopes(access_token: str) -> list[str]:
    """The scopes an access token carries, from Google's tokeninfo endpoint (POST, so the token
    never sits in a URL)."""
    import requests
    r = requests.post("https://oauth2.googleapis.com/tokeninfo",
                      data={"access_token": access_token}, timeout=15)
    r.raise_for_status()
    scopes = r.json().get("scope", "").split()
    if not scopes:
        raise ValueError("tokeninfo returned no scopes")
    return scopes


GMAIL_SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"


def send_gmail(sender_email: str, to: str, subject: str, html_body: str,
               attachments: list | None = None, cc: str | None = None,
               reply_to: str | None = None, token_slug: str | None = None,
               from_name: str = "Avanti Fellows USA") -> dict:
    """Send an email AS `sender_email` via the Gmail API, using that mailbox's OAuth
    token (synced from GCS). The token must carry the gmail.send scope — the mailbox
    owner grants it by (re)authorising at /auth after gmail.send is added to
    GMAIL_SCOPES. `attachments` = list of (filename, bytes, mime_type).

    `token_slug` MUST be the same slug the web /auth flow writes the token under
    (server._token_slug — primary-domain-aware). email_common.slug differs for
    non-primary domains, so callers pass the canonical slug explicitly.

    No-ops (returns {'skipped': ...}) under tests / staging so a receipt is never
    emailed from a test DB — mirrors the Discord no-post guard."""
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("AVANTI_ENV") in ("staging", "test"):
        return {"skipped": "test/staging env", "to": to}
    import base64
    from email.mime.multipart import MIMEMultipart
    from email.mime.text import MIMEText
    from email.mime.application import MIMEApplication
    from googleapiclient.discovery import build

    sync_tokens_from_gcs("token")
    token_path = f"tokens/token_{token_slug or slug(sender_email)}.json"
    if not os.path.exists(token_path):
        raise RuntimeError(
            f"No Gmail token for {sender_email} — sign in as that mailbox at /auth first "
            f"(expected {token_path}).")
    creds = load_user_credentials(token_path)

    msg = MIMEMultipart()
    msg["From"] = f"{from_name} <{sender_email}>"
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    if reply_to:
        msg["Reply-To"] = reply_to
    msg["Subject"] = subject
    msg.attach(MIMEText(html_body, "html"))
    for fn, data, mime in (attachments or []):
        sub = mime.split("/", 1)[-1] if "/" in mime else "octet-stream"
        part = MIMEApplication(data, _subtype=sub)
        part.add_header("Content-Disposition", "attachment", filename=fn)
        msg.attach(part)

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
    sent = svc.users().messages().send(userId="me", body={"raw": raw}).execute()
    return {"id": sent.get("id"), "to": to, "cc": cc or "", "from": sender_email}


def _watermark_path(label: str, file_prefix: str, data_dir: str = DATA_DIR) -> str:
    return os.path.join(data_dir, f"{file_prefix}_{label}.watermark")


def write_watermark(label: str, file_prefix: str, dt: datetime, data_dir: str = DATA_DIR) -> None:
    """Record the incremental watermark for a user AFTER a successful pull — the
    pull's END time (not the newest email date), so it advances every run even for
    INACTIVE users. Otherwise --since-last-run keeps re-pulling the whole window from
    the newest email forever (one staff mailbox's 2019 full re-pull)."""
    try:
        with open(_watermark_path(label, file_prefix, data_dir), "w") as f:
            f.write(dt.isoformat())
    except Exception as e:  # noqa: BLE001
        print(f"[watermark] write failed for {label} ({file_prefix}): {type(e).__name__}: {e}")


def latest_pull_date_for(label: str, file_prefix: str, data_dir: str = DATA_DIR) -> datetime | None:
    """The incremental watermark for --since-last-run. Prefers the explicit
    `<prefix>_<label>.watermark` (last successful pull's END time — advances even for
    inactive users). Falls back, only until the first watermark is written, to the max
    message timestamp across ALL of the user's dumps. `file_prefix` is 'gmail'/'calendar'."""
    wp = _watermark_path(label, file_prefix, data_dir)
    if os.path.exists(wp):
        try:
            return datetime.fromisoformat(open(wp).read().strip())
        except Exception:  # noqa: BLE001
            pass   # corrupt watermark → fall through to the scan
    # Fallback scan. Scan ALL dumps, not the last 3 by filename — the old `paths[-3:]`
    # + lexical filename sort mis-resolved the watermark to an old batch (a huge single-
    # month backlog sorts ahead of recent months) → the observed full re-pull.
    paths = glob.glob(os.path.join(data_dir, f"{file_prefix}_{label}_*_p*.json"))
    if not paths:
        return None
    latest = None
    for p in paths:
        try:
            with open(p) as f:
                d = json.load(f)
        except Exception:
            continue
        for t in d.get("threads", []):
            for m in t.get("messages", []):
                ts = m.get("date")
                if not ts:
                    continue
                try:
                    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except Exception:
                    continue
                if latest is None or dt > latest:
                    latest = dt
    return latest
