"""Google Contacts ↔ CRM sync. PULL (Phase 1): each user's Google address book is pulled into
their private book, and phones for CRM contacts found in any book are offered (dry run) to the
admin-only phone store. PUSH (Phase 2): every CRM contact goes into each user's "Avanti CRM"
group — see the PUSH note below. Plan: the internal PLAN-google-contacts-sync doc, not in this repo.

HOW IT RUNS. `python google_contacts.py sync` (hourly, vm/cron/tasks/google_contacts_sync.sh)
walks every stored Google token (tokens/token_<slug>.json, synced down from GCS) that carries
the contacts scope, and for each one:
  - first run: a FULL pull of `people/me` connections, which replaces that owner's Google rows
    (the hand-exported CSV it supersedes, or an earlier pull) — rows from any other import, such
    as a LinkedIn list, are left alone;
  - later runs: an INCREMENTAL pull with the sync token Google handed back last time — only
    contacts changed since then, deletions included. Google expires a sync token after ~7 days;
    an expired one falls back to a full pull.
The owner is the Google account the token belongs to. That email is one of the user's team
identities, so the CRM's private-book search (which matches any of the caller's identities)
finds it.

WORKED EXAMPLE. Ravi connects Google (the Connect bundle now includes the contacts scope).
At :45 the job finds tokens/token_ravi.json, resolves it to ravi@example.org, pulls
~3,000 contacts and writes them to private_contacts (owner = that email, source = google-api,
each with its Google resource_name). He adds a number to a donor on his phone; at the next :45
the incremental pull returns just that person and the row is updated in place. Separately,
an admin calling bookPhonesPlan sees "Priya R (C-1a2b): add +91 98xxx" because Priya's work
email is in his book with a number the CRM lacks — and applies it only after reading the list.

WHAT THE PULL NEVER DOES: write to Google; read a book for anyone but its owner (the phone
plan is admin-only and reports CRM contacts, never the books' other entries); overwrite a CRM
phone (numbers are only ever added, de-duplicated on their last ten digits).

PUSH (Phase 2, the second half of this file). After its pull, each user gets every CRM contact
in a Google contact group called "Avanti CRM" — LinkedIn name, title and company, work emails,
the LinkedIn URL, goes_by as a Nickname, the profile blurb inside a marked notes block, and
(admins only) phones. A
contact already in their book is LINKED, never duplicated: matched by our clientData key, then
any email, then the last ten digits of a phone. Sync sends only the fields it owns, merges
lists into what is there, never swaps a name for a lesser one (`_less_name`: "Asha Example"
stays, the CRM's "Asha" is not written), moves an overwritten name to Nickname and keeps an old organisation
as a second entry, and backs up the whole person to google_contact_backup before every update
(`restore` puts it back). A contact that leaves the push set only leaves the group. The one
delete: when a merge folds a duplicate into a keeper that is already linked in that book, the
card the push CREATED for the duplicate (clientData crm_created=1, still keyed to the dup) is
deleted on the next live push, after a backup (google_contact_deletes; a card the user made
themselves only leaves the group). Each user has a `live` flag, off by default: until an admin switches it on,
the push is a DRY RUN that writes nothing and records a report (link N · create M · update K ·
possible duplicates, with sample diffs). Outside prod the Google client is read-only — any
write raises — so staging and local runs can dry-run against a real book and never change it.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import traceback

import webdb
import apierrors
import private_contacts
import contact_phones

# Read + write: Phase 2 pushes CRM contacts back, and asking now means one consent, not two.
SCOPE = "https://www.googleapis.com/auth/contacts"
FIELDS = "names,emailAddresses,phoneNumbers,organizations,addresses,biographies,memberships,clientData,metadata"
CRM_KEY = "crm_contact_id"   # clientData on every contact the push links or creates: the link key
CREATED_KEY = "crm_created"  # clientData on contacts the push CREATED: never pulled back into the private book
# live = "1" lets the push write to that user's book (off by default: dry run). push_counts is
# safe for admins to see; push_report carries sample diffs from the owner's own book, so only
# the owner is ever served it. The four push_* columns and group_resource/live arrive on an
# existing table through webdb._COLUMN_MIGRATIONS.
STATE_DDL = ("CREATE TABLE IF NOT EXISTS google_sync_state ("
             "owner TEXT PRIMARY KEY, sync_token TEXT, last_run_at TEXT, last_ok_at TEXT, "
             "status TEXT, error TEXT, contacts TEXT, group_resource TEXT, live TEXT, "
             "last_push_at TEXT, push_mode TEXT, push_counts TEXT, push_report TEXT)")
LINKS_DDL = ("CREATE TABLE IF NOT EXISTS google_contact_links ("
             "owner TEXT, contact_id TEXT, resource_name TEXT, etag TEXT, pushed_hash TEXT, "
             "in_group TEXT, linked_at TEXT, pushed_at TEXT, PRIMARY KEY (owner, contact_id))")
BACKUP_DDL = ("CREATE TABLE IF NOT EXISTS google_contact_backup ("
              "owner TEXT, resource_name TEXT, contact_id TEXT, etag TEXT, person_json TEXT, saved_at TEXT)")
# A merge (contact_merge) queues here the Google person a merged-away duplicate was linked to,
# in each book where the keeper has a link of its own. The next live push for that owner
# consumes the row: deletes the person if the push created it, else takes it out of the group.
DELETES_DDL = ("CREATE TABLE IF NOT EXISTS google_contact_deletes ("
               "owner TEXT, resource_name TEXT, contact_id TEXT, keeper_id TEXT, queued_at TEXT, "
               "PRIMARY KEY (owner, resource_name))")
_MULTI = private_contacts._MULTI

_slugs: set | None = None   # token slugs carrying the contacts scope (cached; bust() on connect)


# ---------- who has granted it ----------

def has_scope(token_path: str) -> bool:
    try:
        scopes = json.load(open(token_path)).get("scopes") or []
    except (OSError, ValueError):
        return False
    return any(str(s).startswith(SCOPE) for s in scopes)   # contacts or contacts.readonly


def tokens() -> list[tuple[str, str]]:
    """[(token_path, slug)] for every stored Google token that carries the contacts scope."""
    import email_common
    return [(p, s) for p, s in email_common.discover_user_tokens("token") if has_scope(p)]


def slugs() -> set:
    global _slugs
    if _slugs is None:
        _slugs = {s for _, s in tokens()}
    return _slugs


def bust() -> None:
    global _slugs
    _slugs = None


def declined(user: str) -> bool:
    return webdb.config_get(f"contacts_declined:{(user or '').lower()}") == "1"


def declineContacts(user):
    """'Not now' on the sync-contacts card: never show it again. The nav Connect stays."""
    webdb.config_set(f"contacts_declined:{(user or '').lower()}", "1", user)
    return {"ok": True}


# ---------- pull ----------

def _people(token_path: str):
    import email_common
    from googleapiclient.discovery import build
    svc = build("people", "v1", credentials=email_common.load_user_credentials(token_path),
                cache_discovery=False)
    return svc if _prod() else ReadOnly(svc)


def _prod() -> bool:
    """Writes to anyone's Google Contacts happen only on the live VM (vm/run.sh sets
    AVANTI_ENV=production). Staging, local runs and tests are never prod."""
    return (os.environ.get("AVANTI_ENV", "").strip().lower() in ("production", "prod")
            and not os.environ.get("PYTEST_CURRENT_TEST"))


class WriteRefused(RuntimeError):
    pass


# Every People API method that changes a book. ReadOnly refuses them by name, so a new call site
# that forgets to check for prod still cannot write.
_WRITES = {"create", "update", "delete", "modify", "createContact", "updateContact", "deleteContact",
           "batchCreateContacts", "batchUpdateContacts", "batchDeleteContacts",
           "updateContactPhoto", "deleteContactPhoto", "copyOtherContactToMyContactsGroup"}


class ReadOnly:
    """A People API client outside prod: reads go through to the real book (so staging can
    dry-run against it), and any write raises WriteRefused before a request is built."""

    def __init__(self, inner):
        self._inner = inner

    def __getattr__(self, name):
        attr = getattr(self._inner, name)
        if not callable(attr):
            return attr
        if name in _WRITES:
            def refuse(*a, **kw):
                raise WriteRefused(f"Google Contacts {name}: writes happen only in prod "
                                   f"(AVANTI_ENV={os.environ.get('AVANTI_ENV', '') or 'unset'})")
            return refuse

        def call(*a, **kw):
            r = attr(*a, **kw)
            return r if name == "execute" else ReadOnly(r)
        return call


def _owner_for(slug: str) -> str:
    """The team email whose token slug this is (primary or any linked identity)."""
    import server   # late: _token_slug owns the slug rule
    for m in webdb.rows("team"):
        for e in [m.get("email") or ""] + str(m.get("other_emails") or "").replace(",", " ").split():
            e = e.strip().lower()
            if e and server._token_slug(e) == slug:
                return e
    raise LookupError(f"token_{slug}.json matches no team member's email")


def _group_names(svc) -> dict:
    out, page = {}, None
    while True:
        r = svc.contactGroups().list(pageSize=1000, pageToken=page).execute()
        for g in r.get("contactGroups", []):
            if g.get("resourceName") not in ("contactGroups/myContacts", "contactGroups/all"):
                out[g["resourceName"]] = g.get("formattedName") or g.get("name") or ""
        page = r.get("nextPageToken")
        if not page:
            return out


def _first(p: dict, key: str) -> dict:
    return (p.get(key) or [{}])[0]


def _join(values) -> str:
    seen, out = set(), []
    for v in values:
        v = (v or "").strip()
        if v and v.lower() not in seen:
            seen.add(v.lower())
            out.append(v)
    return _MULTI.join(out)


def to_row(p: dict, groups: dict) -> dict | None:
    """A People API person → a private_contacts row, or None for one we skip (empty, or a
    contact the CRM itself put there)."""
    if any(d.get("key") == CREATED_KEY for d in p.get("clientData") or []):
        return None   # the push made it; a contact the user had and the push only LINKED stays in their book
    n, o, a = _first(p, "names"), _first(p, "organizations"), _first(p, "addresses")
    first, last = (n.get("givenName") or "").strip(), (n.get("familyName") or "").strip()
    full = (n.get("displayName") or " ".join(x for x in (first, last) if x) or o.get("name") or "").strip()
    emails = _join(e.get("value") for e in p.get("emailAddresses") or [])
    phones = _join(x.get("value") for x in p.get("phoneNumbers") or [])
    if not (full or emails or phones):
        return None
    labels = [groups.get((m.get("contactGroupMembership") or {}).get("contactGroupResourceName"), "")
              for m in p.get("memberships") or []]
    return {"resource_name": p["resourceName"], "first_name": first, "last_name": last,
            "full_name": full, "org": (o.get("name") or "").strip(), "title": (o.get("title") or "").strip(),
            "emails": emails, "phones": phones, "city": (a.get("city") or "").strip(),
            "region": (a.get("region") or "").strip(), "country": (a.get("country") or "").strip(),
            "notes": (_first(p, "biographies").get("value") or "").strip(),
            "labels": ", ".join(x for x in labels if x)}


def _list(svc, sync_token: str | None):
    """Every page of connections → (people, next_sync_token)."""
    people, page = [], None
    while True:
        kw = {"resourceName": "people/me", "personFields": FIELDS, "pageSize": 1000, "pageToken": page}
        kw.update({"syncToken": sync_token} if sync_token else {"requestSyncToken": True})
        r = svc.people().connections().list(**kw).execute()
        people += r.get("connections", [])
        page = r.get("nextPageToken")
        if not page:
            return people, r.get("nextSyncToken") or ""


def _expired(e: Exception) -> bool:
    return "EXPIRED_SYNC_TOKEN" in str(getattr(e, "content", b"") or e) or getattr(
        getattr(e, "resp", None), "status", 0) == 410


def pull(svc, owner: str) -> dict:
    """Pull one owner's book (incremental when we hold a sync token). Returns counts."""
    with webdb._conn() as c:
        c.execute(STATE_DDL)
        r = c.execute("SELECT sync_token FROM google_sync_state WHERE owner=?", (owner,)).fetchone()
    token = (r[0] if r else "") or None
    groups = _group_names(svc)
    if token:
        try:
            people, nxt = _list(svc, token)
        except Exception as e:  # noqa: BLE001 — only an expired token is handled; the rest re-raise
            if not _expired(e):
                raise
            token = None
    if not token:
        people, nxt = _list(svc, None)
        with webdb._conn() as c:   # a full pull means we may have missed changes: the push re-checks everyone
            c.execute(LINKS_DDL)
            c.execute("UPDATE google_contact_links SET pushed_hash='' WHERE owner=?", (owner,))
        rows = [x for x in (to_row(p, groups) for p in people) if x]
        with webdb._conn() as c:   # supersedes the Google rows only — other imports (a LinkedIn list) stay
            c.execute("DELETE FROM private_contacts WHERE lower(owner)=? AND source IN (?,?)",
                      (owner, "google-csv", "google-api"))
            for row in rows:
                private_contacts.insert(c, owner, row, "google-api")
        out = {"mode": "full", "contacts": len(rows), "changed": len(rows), "deleted": 0}
    else:
        changed = deleted = 0
        with webdb._conn() as c:
            c.execute(LINKS_DDL)
            for p in people:
                c.execute("DELETE FROM private_contacts WHERE lower(owner)=? AND resource_name=?",
                          (owner, p["resourceName"]))
                gone = (p.get("metadata") or {}).get("deleted")
                # A linked contact edited on the phone is re-checked by the next push (a CRM-owned
                # field changed there is put back); one deleted there is unlinked.
                c.execute("DELETE FROM google_contact_links WHERE owner=? AND resource_name=?" if gone else
                          "UPDATE google_contact_links SET pushed_hash='' WHERE owner=? AND resource_name=?",
                          (owner, p["resourceName"]))
                row = None if gone else to_row(p, groups)
                if row:
                    private_contacts.insert(c, owner, row, "google-api")
                    changed += 1
                else:
                    deleted += 1
        out = {"mode": "incremental", "contacts": private_contacts.count_for_owner(owner),
               "changed": changed, "deleted": deleted}
    now = webdb.now_iso()
    with webdb._conn() as c:
        c.execute("INSERT INTO google_sync_state(owner, sync_token, last_run_at, last_ok_at, status, error, contacts) "
                  "VALUES(?,?,?,?,'ok','',?) ON CONFLICT(owner) DO UPDATE SET sync_token=excluded.sync_token, "
                  "last_run_at=excluded.last_run_at, last_ok_at=excluded.last_ok_at, status='ok', error='', "
                  "contacts=excluded.contacts", (owner, nxt, now, now, str(out["contacts"])))
    return out


def _fail(owner: str, err: str) -> None:
    with webdb._conn() as c:
        c.execute(STATE_DDL)
        c.execute("INSERT INTO google_sync_state(owner, last_run_at, status, error) VALUES(?,?,'error',?) "
                  "ON CONFLICT(owner) DO UPDATE SET last_run_at=excluded.last_run_at, status='error', "
                  "error=excluded.error", (owner, webdb.now_iso(), err[:500]))


def sync_all() -> int:
    """Pull, then push, every connected user's book. One user's failure is recorded and does not
    stop the rest; the exit code is non-zero if any failed, so the cron status file shows it.
    Users go least-recently-pushed first and share one write budget per run, so a rollout's first
    pushes (~4,900 contacts each) are staggered across hours instead of all landing at once."""
    webdb.ensure_schema()   # private_contacts.resource_name + the push columns arrive through _COLUMN_MIGRATIONS
    if webdb.config_get("google_sync_disabled") == "1":
        print("[google_contacts] disabled (app_config google_sync_disabled=1)")
        return 0
    import server   # late: _is_admin owns the admin rule
    _ensure()
    with webdb._conn() as c:
        last = dict(c.execute("SELECT owner, IFNULL(last_push_at,'') FROM google_sync_state").fetchall())
    jobs = []
    for path, slug in tokens():
        try:
            owner = _owner_for(slug)
        except LookupError as e:
            jobs.append((path, slug, None, e))
            continue
        jobs.append((path, slug, owner, None))
    jobs.sort(key=lambda j: last.get(j[2] or "", ""))
    budget, failed = {"left": PER_RUN}, 0
    for path, slug, owner, err in jobs:
        if err:
            failed += 1
            print(f"[google_contacts] {err}", file=sys.stderr)
            _fail(slug, f"{type(err).__name__}: {err}")
            continue
        step = "pull"
        try:
            svc = _people(path)
            print(f"[google_contacts] {owner}: {pull(svc, owner)}", flush=True)
            step = "push"
            live = is_live(owner)
            age = _hours_since(_state(owner).get("last_push_at") or "")
            if not live and age is not None and age < DRY_RUN_EVERY_HOURS:
                print(f"[google_contacts] {owner}: dry run is {age:.0f}h old; next refresh after "
                      f"{DRY_RUN_EVERY_HOURS}h", flush=True)
                continue
            out = push(svc, owner, admin=server._is_admin(owner), live=live, budget=budget)
            print(f"[google_contacts] {owner}: push {out['mode']} {out['counts']}", flush=True)
            c = out["counts"]
            if live and c.get("throttled") and not (c.get("created") or c.get("updated") or c.get("joined")):
                # Throttled with nothing written: the CRM is not reaching this book. Fail the run so
                # job_runs shows it, instead of the 8 silent "ok" hours of 22-23 Nov 2026.
                raise RuntimeError(f"push throttled (429) with nothing written; "
                                   f"{c.get('update', 0)} update(s) and {c.get('create', 0)} create(s) pending")
        except Exception as e:  # noqa: BLE001 — recorded per user, loudly, then the run goes on
            failed += 1
            traceback.print_exc()
            _fail(owner, f"{step}: {type(e).__name__}: {e}")
    return 1 if failed else 0


# ---------- phones for CRM contacts, from every book ----------

def _last10(p: str) -> str:
    return re.sub(r"\D", "", p)[-10:]


def phone_plan() -> tuple[list[dict], list[dict]]:
    """(plan, ambiguous). `plan`: CRM contacts (not archived) whose work email is in anyone's
    book with a number the CRM lacks, each {contact_id, full_name, have, add, books} (`books` is a
    count, never whose). Matching is by email only: a shared name is not proof of the same person.

    `ambiguous`: book entries whose emails match TWO OR MORE different CRM contacts — a family
    card holding a couple's addresses, or a person entered twice in the CRM. Their numbers are
    not offered to any of them, because a phone on the wrong person is worse than none. Each is
    {contacts: [(contact_id, full_name)...]}; merging the CRM duplicates (or fixing the card) lets
    the next run match it."""
    contact_phones.ensure_table()
    with webdb._conn() as c:
        book = c.execute("SELECT owner, emails, phones FROM private_contacts "
                         "WHERE IFNULL(phones,'') <> '' AND IFNULL(emails,'') <> ''").fetchall()
        crm = c.execute("SELECT contact_id, full_name, primary_email, other_emails FROM contacts "
                        "WHERE IFNULL(archived,'') = ''").fetchall()
        have = dict(c.execute("SELECT contact_id, phone FROM contact_phones").fetchall())
    names, by_email = {}, {}
    for cid, name, primary, other in crm:
        names[cid] = name
        for a in [primary or ""] + re.split(r"[,\s]+", other or ""):
            if a.strip():
                by_email.setdefault(a.strip().lower(), set()).add(cid)
    hits: dict[str, list] = {}
    ambiguous = []
    for owner, emails, phones in book:
        cids = set().union(*[by_email.get(e.strip().lower(), set()) for e in str(emails).split(_MULTI)])
        if len(cids) > 1:
            ambiguous.append({"contacts": sorted((c, names[c]) for c in cids)})
        elif cids:
            hits.setdefault(cids.pop(), []).append((owner, phones))
    plan = []
    for cid, found in hits.items():
        current = have.get(cid) or ""
        known = {_last10(x) for x in contact_phones.normalize(current).split(", ") if x}
        add = [x for x in contact_phones.normalize(", ".join(p for _, p in found)).split(", ")
               if x and _last10(x) not in known]
        if add:
            plan.append({"contact_id": cid, "full_name": names[cid], "have": current,
                         "add": ", ".join(add), "books": len({o for o, _ in found})})
    return sorted(plan, key=lambda p: p["full_name"].lower()), ambiguous


def bookPhonesPlan(user, apply=False):
    """Admin: phones for CRM contacts found in team members' Google books. Dry run unless
    apply=True; applying ADDS numbers (never replaces) through contact_phones.store."""
    contact_phones._require_admin(user)
    plan, ambiguous = phone_plan()
    if apply:
        for p in plan:
            contact_phones.store(p["contact_id"], ", ".join(x for x in (p["have"], p["add"]) if x),
                                 f"google-sync:{user}")
    return {"applied": bool(apply), "contacts": len(plan), "numbers": sum(len(p["add"].split(", ")) for p in plan),
            "plan": plan, "ambiguous": ambiguous}


def contactsSyncStatus(user):
    """Admin: one row per synced Google account — last pull and push, status, error, book size,
    the live flag and the push counts (never the report: that holds the owner's own book).
    `mine` marks the caller's own accounts, whose report they can open."""
    contact_phones._require_admin(user)
    _ensure()
    mine = set(_my_owners(user))
    with webdb._conn() as c:
        rows = [dict(r, mine=r["owner"] in mine) for r in c.execute(
            "SELECT owner, last_run_at, last_ok_at, status, error, contacts, IFNULL(live,'') AS live, "
            "last_push_at, push_mode, push_counts FROM google_sync_state ORDER BY owner")]
    return {"rows": rows, "disabled": webdb.config_get("google_sync_disabled") == "1"}



# ---------- push (Phase 2): every CRM contact into each user's "Avanti CRM" group ----------

GROUP = "Avanti CRM"
BLOCK_START, BLOCK_END = "── Avanti CRM ──", "── end Avanti CRM ──"
PUSH_FIELDS = "names,nicknames,emailAddresses,phoneNumbers,organizations,biographies,urls,clientData,memberships"
OWNED = ("names", "nicknames", "emailAddresses", "phoneNumbers", "organizations", "biographies", "urls", "clientData")
RULES = "1"            # bump when the field rules change, so every linked contact is re-checked once
BATCH = 200            # batchCreateContacts / batchUpdateContacts limit
# Updates start at UPDATE_CHUNK contacts per call and halve on every 429 (down to 1). A full
# 200-contact batchUpdateContacts never fits the per-user write quota: on 22-23 Nov 2026
# One user's book had 198 pending organisation updates in one mask, one batch, refused every
# hour after two backoffs -- 0 written for 8+ runs while each run reported "ok". Google's docs
# do not say how a batch counts against the quota, so the size adapts rather than guesses.
UPDATE_CHUNK = 50
PER_USER = 1000        # contacts written per user per hourly run: a first push (~4,900) takes ~5 runs
PER_RUN = 3000         # across all users per run, so a rollout is staggered
# A dry run reads the whole book again to plan ~4,900 contacts; for an owner who is not live it
# changes nothing, so the hourly job refreshes its report once a day (3.8 min every hour for one
# owner, 22 Nov 2026 job_runs). "Run a dry run now" (contactsPushDryRun) still gives a fresh one.
DRY_RUN_EVERY_HOURS = 24
PAUSE = 2.0            # seconds between write calls; the People API limits writes per user per minute
BACKOFF = 60           # on a 429, wait 60s then 120s before giving the user up until the next run
SAMPLES = 8


def _ensure() -> None:
    with webdb._conn() as c:
        c.execute(STATE_DDL)
        c.execute(LINKS_DDL)
        c.execute(BACKUP_DDL)
        c.execute(DELETES_DDL)


def _state(owner: str) -> dict:
    _ensure()
    with webdb._conn() as c:
        r = c.execute("SELECT * FROM google_sync_state WHERE owner=?", (owner,)).fetchone()
    return dict(r) if r else {}


def _set_state(owner: str, **cols) -> None:
    _ensure()
    names = sorted(cols)
    with webdb._conn() as c:
        c.execute(f"INSERT INTO google_sync_state(owner, {', '.join(names)}) VALUES(?{', ?' * len(names)}) "
                  f"ON CONFLICT(owner) DO UPDATE SET {', '.join(f'{n}=excluded.{n}' for n in names)}",
                  (owner, *[cols[n] for n in names]))


def _hours_since(iso: str) -> float | None:
    from datetime import datetime, timezone
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return (datetime.now(timezone.utc) - t).total_seconds() / 3600


def is_live(owner: str) -> bool:
    return _state(owner).get("live") == "1"


def _norm(v) -> str:
    return " ".join(str(v or "").split()).lower()


def _split_emails(v) -> list[str]:
    return [e.strip() for e in re.split(r"[,;\s]+", str(v or "")) if "@" in e]


def _phones(v) -> list[str]:
    return [x for x in contact_phones.normalize(v).split(", ") if len(_last10(x)) == 10]


def push_set(admin: bool, everyone: bool = False) -> list[dict]:
    """Every CRM contact a user's book should hold, in the shape the push writes. Excluded:
    archived contacts, contacts whose accounts are all binned (IFNULL(archived,'') = ''), and
    rows with neither a name nor an email (`everyone` keeps the archived ones, for restore).
    Merged-away duplicates are deleted rows, so they are never here. Phones only when the book's
    owner is an admin — and so phone MATCHING is admin-only too: matching a non-admin's entry
    by number would tell them which CRM contact holds that admin-only number."""
    contact_phones.ensure_table()
    with webdb._conn() as c:
        binned = {_norm(r[0]) for r in c.execute(
            "SELECT account_name FROM accounts WHERE IFNULL(archived,'') <> ''")}
        rows = c.execute("SELECT contact_id, full_name, primary_email, other_emails, job_title, organisation, "
                         "linkedin, profile_summary, account, goes_by FROM contacts "
                         + ("" if everyone else "WHERE IFNULL(archived,'') = '' ") + "ORDER BY contact_id").fetchall()
        phones = dict(c.execute("SELECT contact_id, phone FROM contact_phones").fetchall())
    out = []
    for cid, name, primary, other, title, org, linkedin, blurb, account, goes_by in rows:
        accts = [a for a in (_norm(x) for x in str(account or "").split(",")) if a]
        if accts and all(a in binned for a in accts) and not everyone:
            continue
        seen, emails = set(), []
        for e in _split_emails(primary) + _split_emails(other):
            if e.lower() not in seen:
                seen.add(e.lower())
                emails.append(e)
        name = " ".join(str(name or "").split())
        if not (name or emails):
            continue
        out.append({"contact_id": cid, "name": name, "title": (title or "").strip(), "org": (org or "").strip(),
                    "emails": emails, "phones": _phones(phones.get(cid)) if admin else [],
                    "blurb": (blurb or "").strip(), "linkedin": (linkedin or "").strip(),
                    "goes_by": " ".join(str(goes_by or "").split())})
    return out


def _hash(d: dict, group: str) -> str:
    import hashlib
    return hashlib.sha1(json.dumps([RULES, group, d], sort_keys=True).encode()).hexdigest()


def _split_name(full: str) -> dict:
    parts = full.split()
    return {"givenName": " ".join(parts[:-1]) or full, "familyName": parts[-1] if len(parts) > 1 else ""}


def _display(p: dict) -> str:
    n = _first(p, "names")
    return " ".join(str(n.get("displayName") or " ".join(
        x for x in (n.get("givenName"), n.get("familyName")) if x) or "").split())


def _core_name(p: dict) -> str:
    """The name without honorifics: given + middle + family, else the display name. What the
    CRM name is compared against, so "Dr. Priya Sharma" does not read as a different name."""
    n = _first(p, "names")
    core = " ".join(x for x in (n.get("givenName"), n.get("middleName"), n.get("familyName")) if x)
    return " ".join(str(core or n.get("displayName") or "").split())


def _name_body(p: dict, full: str) -> dict:
    """The existing name entry with the CRM's given/family name in place. Honorifics stay; the
    parts that would contradict the new name (middle name, phonetics, Google's derived display
    forms) go — the whole old name is kept as a Nickname."""
    n = {k: v for k, v in _first(p, "names").items() if k in ("honorificPrefix", "honorificSuffix")}
    return {**n, **_split_name(full)}


def _tokens(name: str) -> set:
    return {t for t in re.split(r"[^a-z]+", _norm(name)) if len(t) > 1}


def _less_name(crm: str, book: str) -> bool:
    """True when the CRM name says LESS than the name already in the book, so writing it would
    throw information away. In Nov 2026 the push turned 78 names the owner had typed into the
    CRM's worse version — "Asha Example" became "Asha", "Meera Sample" became "Meerasample" (a
    name an old parser jammed out of the email address). Less means: the CRM name is an email
    address, or one word where the book has several, or every CRM word is already in the book's
    name ("Asha Rao" against "Asha Devi Rao"). A different or fuller CRM name
    ("Ada Lovelace" over "Ada L") is still written."""
    crm, book = " ".join(crm.split()), " ".join(book.split())
    if not book or "@" in book:
        return False
    if "@" in crm:
        return True
    words, have = crm.split(), book.split()
    if len(words) == 1 and len(have) > 1:
        return True
    return _tokens(crm) < _tokens(book)   # strict: a bare middle initial is not a word, so "Priya M Sharma" still yields


def _clean(items) -> list[dict]:
    """A list field as read, ready to send back: Google's output-only metadata dropped."""
    return [{k: v for k, v in i.items() if k != "metadata"} for i in items or []]


def with_block(notes: str, blurb: str) -> str:
    """The notes with the CRM block set to `blurb`. Only the text between the markers is ours:
    an existing block is replaced in place, otherwise one is put on top. No blurb: unchanged."""
    if not blurb:
        return notes or ""
    block = f"{BLOCK_START}\n{blurb}\n{BLOCK_END}"
    notes = notes or ""
    i, j = notes.find(BLOCK_START), notes.find(BLOCK_END)
    if i >= 0 and j > i:
        return notes[:i] + block + notes[j + len(BLOCK_END):]
    return block + ("\n" + notes if notes.strip() else "")


def _url_key(u: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", str(u or "").strip().lower()).rstrip("/")


def merge(person: dict, d: dict) -> tuple[dict, list[str], dict]:
    """What to send to bring an existing Google contact in line with CRM contact `d`, keeping
    everything already on it. Returns (body, fields, diffs): body carries ONLY `fields` (the
    updatePersonFields mask) plus the etag, so nothing outside them can change; each list field is
    the whole existing list plus what the CRM adds; an overwritten name moves to Nickname and an
    overwritten organisation stays as a second, non-current entry; the contact's goes_by ("Kiru"
    for Kiran Example) is added as the first Nickname, never removing one already there. Empty
    fields = nothing to do."""
    body, diffs = {"etag": person.get("etag", "")}, {}
    cur = _display(person)
    if (d["name"] and _norm(_core_name(person)) != _norm(d["name"])
            and not _less_name(d["name"], _core_name(person))):
        body["names"] = [_name_body(person, d["name"])]
        diffs["name"] = [cur, d["name"]]
        nick = _clean(person.get("nicknames"))
        if cur and _norm(cur) not in {_norm(n.get("value")) for n in nick}:
            body["nicknames"] = nick + [{"value": cur}]
    goes_by = d.get("goes_by") or ""
    nick = body.get("nicknames") or _clean(person.get("nicknames"))
    if goes_by and _norm(goes_by) not in {_norm(n.get("value")) for n in nick}:
        body["nicknames"] = [{"value": goes_by}] + nick   # first, so the phone shows it
        diffs["nickname"] = ["", goes_by]
    if d["org"] or d["title"]:
        orgs = _clean(person.get("organizations"))
        same = lambda o: _norm(o.get("name")) == _norm(d["org"]) and _norm(o.get("title")) == _norm(d["title"])
        if not (orgs and same(orgs[0])):
            hit = next((o for o in orgs if same(o)), None)   # already there lower down: move it up, extras intact
            body["organizations"] = [{**(hit or {"name": d["org"], "title": d["title"]}), "current": True}] + [
                {**o, "current": False} for o in orgs if o is not hit]
            diffs["organisation"] = [" · ".join(x for x in (orgs[0].get("title"), orgs[0].get("name")) if x) if orgs else "",
                                     " · ".join(x for x in (d["title"], d["org"]) if x)]
    emails = _clean(person.get("emailAddresses"))
    have = {_norm(e.get("value")) for e in emails}
    add = [e for e in d["emails"] if _norm(e) not in have]
    if add:
        body["emailAddresses"] = emails + [{"value": e, "type": "work"} for e in add]
        diffs["emails"] = ["", ", ".join(add)]
    phones = _clean(person.get("phoneNumbers"))
    have = {_last10(x.get("value") or "") for x in phones}
    add = [x for x in d["phones"] if _last10(x) not in have]
    if add:
        body["phoneNumbers"] = phones + [{"value": x, "type": "mobile"} for x in add]
        diffs["phones"] = ["", ", ".join(add)]
    bios = _clean(person.get("biographies"))
    notes = (bios[0].get("value") if bios else "") or ""
    new = with_block(notes, d["blurb"])
    if new != notes:
        body["biographies"] = [{"value": new, "contentType": "TEXT_PLAIN"}]   # a singleton on contacts
        diffs["notes"] = [notes, new]
    urls = _clean(person.get("urls"))
    if d["linkedin"] and _url_key(d["linkedin"]) not in {_url_key(u.get("value")) for u in urls}:
        body["urls"] = urls + [{"value": d["linkedin"], "type": "LinkedIn"}]
        diffs["linkedin"] = ["", d["linkedin"]]
    cd = _clean(person.get("clientData"))
    if not any(x.get("key") == CRM_KEY and x.get("value") == d["contact_id"] for x in cd):
        body["clientData"] = [x for x in cd if x.get("key") != CRM_KEY] + [{"key": CRM_KEY, "value": d["contact_id"]}]
    return body, sorted(k for k in body if k != "etag"), diffs


def new_person(d: dict, group: str | None) -> dict:
    p = {"names": [_split_name(d["name"])] if d["name"] else [],
         "emailAddresses": [{"value": e, "type": "work"} for e in d["emails"]],
         "phoneNumbers": [{"value": x, "type": "mobile"} for x in d["phones"]],
         "organizations": [{"name": d["org"], "title": d["title"], "current": True}] if (d["org"] or d["title"]) else [],
         "biographies": [{"value": with_block("", d["blurb"]), "contentType": "TEXT_PLAIN"}] if d["blurb"] else [],
         "urls": [{"value": d["linkedin"], "type": "LinkedIn"}] if d["linkedin"] else [],
         "nicknames": [{"value": d["goes_by"]}] if d.get("goes_by") else [],
         "clientData": [{"key": CRM_KEY, "value": d["contact_id"]}, {"key": CREATED_KEY, "value": "1"}]}
    if group:
        p["memberships"] = [{"contactGroupMembership": {"contactGroupResourceName": group}}]
    return {k: v for k, v in p.items() if v}


def _book_index(people: list[dict]):
    by_rn, by_key, by_email, by_phone = {}, {}, {}, {}
    for p in people:
        rn = p["resourceName"]
        by_rn[rn] = p
        for x in p.get("clientData") or []:
            if x.get("key") == CRM_KEY:
                by_key.setdefault(x.get("value"), []).append(rn)
        for e in p.get("emailAddresses") or []:
            if e.get("value"):
                by_email.setdefault(_norm(e["value"]), []).append(rn)
        for x in p.get("phoneNumbers") or []:
            if len(_last10(x.get("value") or "")) == 10:
                by_phone.setdefault(_last10(x["value"]), []).append(rn)
    return by_rn, by_key, by_email, by_phone


def _client(p: dict, key: str) -> str:
    return next((x.get("value") or "" for x in p.get("clientData") or [] if x.get("key") == key), "")


def _in_group(p: dict, group: str | None) -> bool:
    return bool(group) and any((m.get("contactGroupMembership") or {}).get("contactGroupResourceName") == group
                               for m in p.get("memberships") or [])


def _status(e: Exception) -> int:
    return getattr(getattr(e, "resp", None), "status", 0) or 0


def _stale_etag(e: Exception) -> bool:
    return _status(e) in (400, 409, 412) and "etag" in str(getattr(e, "content", b"") or e).lower()


def _send(req):
    """Execute a write, backing off twice on a 429 (out of per-minute write quota)."""
    for i in range(3):
        try:
            return req.execute()
        except Exception as e:  # noqa: BLE001 — only a 429 is retried; everything else, and a third 429, raises
            if _status(e) != 429 or i == 2:
                raise
            time.sleep(BACKOFF * (i + 1))


def _book(svc) -> list[dict]:
    people, page = [], None
    while True:
        r = svc.people().connections().list(resourceName="people/me", personFields=PUSH_FIELDS,
                                            pageSize=1000, pageToken=page).execute()
        people += r.get("connections", [])
        page = r.get("nextPageToken")
        if not page:
            return people


def _ensure_group(svc, owner: str, live: bool) -> str | None:
    """The owner's "Avanti CRM" group resource. Adopted if one by that name exists; created only
    on a live run (a dry run reports it as to be created and returns None)."""
    stored = _state(owner).get("group_resource") or ""
    groups = _group_names(svc)
    if stored in groups:
        return stored
    found = next((rn for rn, nm in groups.items() if _norm(nm) == _norm(GROUP)), None)
    if not found and live:
        found = svc.contactGroups().create(body={"contactGroup": {"name": GROUP}}).execute()["resourceName"]
    if found and live:
        _set_state(owner, group_resource=found)
    return found


def plan(svc, owner: str, admin: bool, group: str | None) -> dict:
    """Decide, without writing, what a push to this owner's book would do."""
    want = push_set(admin)
    with webdb._conn() as c:
        links = {r["contact_id"]: dict(r) for r in c.execute(
            "SELECT * FROM google_contact_links WHERE owner=?", (owner,))}
        pending = [dict(r) for r in c.execute("SELECT * FROM google_contact_deletes WHERE owner=?", (owner,))]
    in_set = {d["contact_id"] for d in want}
    hashes = {d["contact_id"]: _hash(d, group or "") for d in want}
    work = [d for d in want if not (group and links.get(d["contact_id"], {}).get("pushed_hash") == hashes[d["contact_id"]]
                                    and links[d["contact_id"]].get("in_group") == "1")]
    leaving = [l for cid, l in links.items() if cid not in in_set and l.get("in_group") == "1"]
    out = {"group": group, "creates": [], "updates": [], "joins": [], "unchanged": [], "conflicts": [], "dupes": [],
           "leaving": leaving, "drop_links": [], "deletes": [], "forget": [], "skipped": len(want) - len(work), "push_set": len(want),
           "hashes": hashes, "linked": 0}
    if not work and not pending:
        return out
    by_rn, by_key, by_email, by_phone = _book_index(_book(svc))
    claimed = {}
    for d in want:   # links that still resolve keep their contact; a vanished one is relinked below
        l = links.get(d["contact_id"])
        if l and l.get("resource_name") in by_rn:
            claimed[l["resource_name"]] = d["contact_id"]
        elif l:
            out["drop_links"].append(d["contact_id"])
    for d in work:
        cid, l = d["contact_id"], links.get(d["contact_id"])
        rn = l["resource_name"] if l and l.get("resource_name") in by_rn else None
        if not rn:   # link before create: our key, then email, then the last ten digits of a phone
            score = {}
            for r in by_key.get(cid, []):
                score[r] = score.get(r, 0) + 100
            for e in d["emails"]:
                for r in by_email.get(_norm(e), []):
                    score[r] = score.get(r, 0) + 10
            for x in d["phones"]:   # admins' books only (push_set)
                for r in by_phone.get(_last10(x), []):
                    score[r] = score.get(r, 0) + 1
            free = sorted((r for r in score if claimed.get(r) in (None, cid)), key=lambda r: (-score[r], r))
            # A number alone is weak (a family landline, a shared office line): link on it only
            # when the names agree, or the entry has none. Otherwise create, and say so.
            weak = [r for r in free if score[r] < 10 and _display(by_rn[r])
                    and not (_tokens(_display(by_rn[r])) & _tokens(d["name"]))]
            if weak:
                out["dupes"].append({"contact_id": cid, "name": d["name"], "linked": "",
                                     "also": [_display(by_rn[r]) for r in weak], "why": "same phone, different name"})
                free = [r for r in free if r not in weak]
            held = sorted({claimed[r] for r in score if claimed.get(r) not in (None, cid)})
            if held and not free:   # every real match belongs to another CRM contact: never duplicate
                out["conflicts"].append({"contact_id": cid, "name": d["name"], "already_linked_to": held})
                continue
            if free:
                rn = free[0]
                claimed[rn] = cid
                out["linked"] += 1
                if len(free) > 1:
                    out["dupes"].append({"contact_id": cid, "name": d["name"], "linked": _display(by_rn[rn]),
                                         "also": [_display(by_rn[r]) or r for r in free[1:]]})
        if not rn:
            out["creates"].append(d)
            continue
        person = by_rn[rn]
        body, fields, diffs = merge(person, d)
        item = {"d": d, "rn": rn, "person": person, "body": body, "fields": fields, "diffs": diffs,
                "join": not _in_group(person, group), "new_link": not (l and l.get("resource_name") == rn)}
        (out["updates"] if fields else out["joins"] if item["join"] else out["unchanged"]).append(item)
    # Merged-away duplicates' people (contact_merge). Deleted only when the push created the card
    # and it is still keyed to the dup; never one a CRM contact holds now (a link, or matched above).
    held = set(claimed) | {l.get("resource_name") for l in links.values()}
    for q in pending:
        p = by_rn.get(q["resource_name"])
        if p and q["resource_name"] not in held and _client(p, CREATED_KEY) == "1" \
                and _client(p, CRM_KEY) == q["contact_id"]:
            out["deletes"].append({**q, "person": p})
        else:   # gone from the book, held, or the user's own card: forget it (out of the group if in it)
            out["forget"].append({**q, "leave": bool(p) and q["resource_name"] not in held and _in_group(p, group)})
    return out


def _counts(pl: dict) -> dict:
    return {"push_set": pl["push_set"], "link": pl["linked"], "create": len(pl["creates"]),
            "update": sum(1 for u in pl["updates"] if not u["new_link"]),
            "update_on_link": sum(1 for u in pl["updates"] if u["new_link"]),
            "join_group": len(pl["joins"]) + sum(1 for u in pl["updates"] if u["join"]),
            "unchanged": len(pl["unchanged"]) + pl["skipped"],
            "leave_group": len(pl["leaving"]) + sum(1 for f in pl["forget"] if f["leave"]),
            "delete_merged": len(pl["deletes"]),
            "possible_duplicates": len(pl["dupes"]), "conflicts": len(pl["conflicts"]),
            "group": "exists" if pl["group"] else "to create"}


def report(pl: dict) -> dict:
    """The dry-run report: counts, plus sample before/after diffs and the duplicate list. It is
    drawn from the owner's own book, so it is only ever shown to that owner."""
    c = _counts(pl)
    writes = c["create"] + len(pl["updates"])
    return {"counts": c, "runs_needed": -(-writes // PER_USER) if writes else 0,
            "sample_updates": [{"contact_id": u["d"]["contact_id"], "name": u["d"]["name"], "linking": u["new_link"],
                                "changes": u["diffs"]} for u in pl["updates"][:SAMPLES]],
            "sample_creates": [{"contact_id": d["contact_id"], "name": d["name"],
                                "title": " · ".join(x for x in (d["title"], d["org"]) if x),
                                "emails": d["emails"], "phones": len(d["phones"])} for d in pl["creates"][:SAMPLES]],
            "possible_duplicates": pl["dupes"][:50], "conflicts": pl["conflicts"][:50],
            "merged_deletes": [{"contact_id": q["contact_id"], "keeper_id": q["keeper_id"],
                                "name": _display(q["person"])} for q in pl["deletes"][:50]]}


def _link(c, owner, cid, rn, etag, h, in_group, now):
    c.execute("INSERT INTO google_contact_links(owner, contact_id, resource_name, etag, pushed_hash, in_group, "
              "linked_at, pushed_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(owner, contact_id) DO UPDATE SET "
              "resource_name=excluded.resource_name, etag=excluded.etag, pushed_hash=excluded.pushed_hash, "
              "in_group=excluded.in_group, pushed_at=excluded.pushed_at, linked_at=CASE WHEN "
              "google_contact_links.resource_name=excluded.resource_name THEN google_contact_links.linked_at "
              "ELSE excluded.linked_at END", (owner, cid, rn, etag, h, in_group, now, now))


def backup(owner: str, person: dict, contact_id: str = "") -> bool:
    """Save the whole person as read, unless this exact version (same etag) is already saved.
    Every version is kept; `restore` puts one back."""
    _ensure()
    with webdb._conn() as c:
        last = c.execute("SELECT etag FROM google_contact_backup WHERE owner=? AND resource_name=? "
                         "ORDER BY saved_at DESC, rowid DESC LIMIT 1", (owner, person["resourceName"])).fetchone()
        if last and last[0] and last[0] == person.get("etag"):
            return False
        c.execute("INSERT INTO google_contact_backup(owner, resource_name, contact_id, etag, person_json, saved_at) "
                  "VALUES(?,?,?,?,?,?)", (owner, person["resourceName"], contact_id, person.get("etag", ""),
                                          json.dumps(person, sort_keys=True), webdb.now_ts()))
    return True


def _chunks(xs, n):
    for i in range(0, len(xs), n):
        yield xs[i:i + n]


def push(svc, owner: str, admin: bool, live: bool, budget: dict | None = None) -> dict:
    """Push the CRM into one owner's book. Dry run unless `live`: then nothing is written to
    Google or to the link table, and the report is saved for the owner to read. A live run
    writes at most PER_USER contacts (and what is left of the shared `budget`); the rest wait
    for the next run. Returns {mode, counts, report?}."""
    _ensure()
    group = _ensure_group(svc, owner, live)
    pl = plan(svc, owner, admin, group)
    now = webdb.now_iso()
    if not live:
        rep = report(pl)
        _set_state(owner, last_push_at=now, push_mode="dry-run", push_counts=json.dumps(rep["counts"]),
                   push_report=json.dumps(rep))
        return {"mode": "dry-run", "counts": rep["counts"], "report": rep}
    if not group:
        raise RuntimeError(f"{owner}: no '{GROUP}' group after ensuring it")
    budget = budget if budget is not None else {"left": PER_RUN}
    allow = max(0, min(PER_USER, budget["left"]))
    done = {"created": 0, "updated": 0, "joined": 0, "left_group": 0, "stale": 0, "failed": 0, "deferred": 0,
            "backed_up": 0, "deleted": 0}
    failures = []
    linked = []   # (cid, rn, etag) whose person writes are done and now need only the group
    hashes = pl["hashes"]
    writes_called = [False]

    def pause():
        if writes_called[0]:
            time.sleep(PAUSE)
        writes_called[0] = True

    with webdb._conn() as c:
        for cid in pl["drop_links"]:
            c.execute("DELETE FROM google_contact_links WHERE owner=? AND contact_id=?", (owner, cid))
    ups = pl["updates"][:allow]
    done["deferred"] += len(pl["updates"]) - len(ups)
    by_mask = {}
    for u in ups:
        by_mask.setdefault(",".join(u["fields"]), []).append(u)
    size, backed = min(UPDATE_CHUNK, BATCH), set()
    try:
        for mask, items in by_mask.items():
            queue = list(items)
            while queue:
                chunk = queue[:size]
                for u in chunk:   # the whole contact is saved before it is changed (undo); once per contact
                    if u["rn"] not in backed:
                        backed.add(u["rn"])
                        done["backed_up"] += backup(owner, u["person"], u["d"]["contact_id"])
                pause()
                try:
                    r = svc.people().batchUpdateContacts(body={
                        "contacts": {u["rn"]: u["body"] for u in chunk}, "updateMask": mask,
                        "readMask": "metadata"}).execute()
                except Exception as e:  # noqa: BLE001 — 429: smaller batch; stale etag: next run; the rest raise
                    if _status(e) == 429:
                        if size == 1:
                            raise          # one contact at a time is still refused: give up until the next run
                        size = max(1, size // 2)
                        print(f"[google_contacts] {owner}: 429 on {len(chunk)} contact(s); "
                              f"retrying {size} at a time after {BACKOFF}s", flush=True)
                        time.sleep(BACKOFF)
                        continue
                    if not _stale_etag(e):
                        raise
                    done["stale"] += len(chunk)
                    queue = queue[len(chunk):]
                    continue
                queue = queue[len(chunk):]
                res = r.get("updateResult") or {}
                for u in chunk:   # each item has its own status: only a confirmed write is linked
                    pr = res.get(u["rn"]) or {}
                    st = pr.get("status") or {}
                    if st.get("code") or not pr.get("person"):
                        msg = str(st.get("message") or "no result")
                        done["stale" if "etag" in msg.lower() else "failed"] += 1
                        failures.append(f"{u['d']['contact_id']}: update {msg[:120]}")
                        continue
                    linked.append((u["d"]["contact_id"], u["rn"], pr["person"].get("etag", ""), u["join"]))
                    done["updated"] += 1
        for u in pl["joins"] + pl["unchanged"]:
            linked.append((u["d"]["contact_id"], u["rn"], u["person"].get("etag", ""), u["join"]))
        creates = pl["creates"][:max(0, allow - len(ups))]
        done["deferred"] += len(pl["creates"]) - len(creates)
        for chunk in _chunks(creates, BATCH):
            pause()
            r = _send(svc.people().batchCreateContacts(body={
                "contacts": [{"contactPerson": new_person(d, group)} for d in chunk],
                "readMask": "clientData,memberships"}))
            for d, item in zip(chunk, r.get("createdPeople") or []):
                p = item.get("person") or {}
                st = item.get("status") or {}
                if st.get("code") or not p.get("resourceName"):   # one bad contact must not stall the rest
                    done["failed"] += 1
                    failures.append(f"{d['contact_id']}: create {str(st.get('message') or 'no result')[:120]}")
                    continue
                cid = next((x.get("value") for x in p.get("clientData") or [] if x.get("key") == CRM_KEY), "")
                with webdb._conn() as c:
                    _link(c, owner, cid, p["resourceName"], p.get("etag", ""), hashes.get(cid, ""), "1", now)
                done["created"] += 1
        join = [rn for _, rn, _, j in linked if j]
        for chunk in _chunks(join, 1000):
            pause()
            _send(svc.contactGroups().members().modify(resourceName=group, body={"resourceNamesToAdd": chunk}))
            done["joined"] += len(chunk)
        with webdb._conn() as c:
            for cid, rn, etag, _ in linked:
                _link(c, owner, cid, rn, etag, hashes.get(cid, ""), "1", now)
        claimed = {rn for _, rn, _, _ in linked}
        with webdb._conn() as c:   # resource names an in-set contact still holds
            claimed |= {rn for cid, rn in c.execute("SELECT contact_id, resource_name FROM google_contact_links "
                                                    "WHERE owner=? AND in_group='1'", (owner,)) if cid in hashes}
        leave = [l for l in pl["leaving"] if l["resource_name"] not in claimed]
        for chunk in _chunks(leave, 1000):   # out of the push set: out of the group, never deleted
            pause()
            _send(svc.contactGroups().members().modify(resourceName=group, body={
                "resourceNamesToRemove": [l["resource_name"] for l in chunk]}))
            with webdb._conn() as c:
                for l in chunk:
                    c.execute("UPDATE google_contact_links SET in_group='', pushed_hash='', pushed_at=? "
                              "WHERE owner=? AND contact_id=?", (now, owner, l["contact_id"]))
            done["left_group"] += len(chunk)
        with webdb._conn() as c:   # a merged-away duplicate's link to a person its keeper now holds
            for l in pl["leaving"]:
                if l["resource_name"] in claimed:
                    c.execute("DELETE FROM google_contact_links WHERE owner=? AND contact_id=?", (owner, l["contact_id"]))
        _merged_away(svc, owner, group, pl, done, pause)
    except Exception as e:  # noqa: BLE001 — still out of write quota after backing off: stop this user until next run
        if _status(e) != 429:
            raise
        done["deferred"] += 1
        done["throttled"] = 1
    budget["left"] -= done["created"] + done["updated"]
    counts = {**_counts(pl), **done}
    for f in failures:
        print(f"[google_contacts] {owner}: {f}", file=sys.stderr)
    _set_state(owner, last_push_at=now, push_mode="live", push_counts=json.dumps(counts),
               **({"status": "error", "error": f"push: {len(failures)} contact(s) refused — {failures[0]}"[:500]}
                  if failures else {}))
    return {"mode": "live", "counts": counts}


def _merged_away(svc, owner, group, pl, done, pause) -> None:
    """Consume google_contact_deletes (queued by contact_merge): back up and delete the cards the
    push created for merged-away duplicates; take a user's own card out of the group; then drop
    the queue rows. A row stays queued only if its write raises (429), for the next run."""
    def dequeue(rows):
        with webdb._conn() as c:
            for q in rows:
                c.execute("DELETE FROM google_contact_deletes WHERE owner=? AND resource_name=?",
                          (owner, q["resource_name"]))
    out = [f for f in pl["forget"] if f["leave"]]
    for chunk in _chunks(out, 1000):
        pause()
        _send(svc.contactGroups().members().modify(resourceName=group, body={
            "resourceNamesToRemove": [f["resource_name"] for f in chunk]}))
        done["left_group"] += len(chunk)
    dequeue(pl["forget"])
    for chunk in _chunks(pl["deletes"], 500):   # batchDeleteContacts takes at most 500
        for q in chunk:   # the whole card is saved first, so `restore`'s table still has it
            done["backed_up"] += backup(owner, q["person"], q["contact_id"])
        pause()
        _send(svc.people().batchDeleteContacts(body={"resourceNames": [q["resource_name"] for q in chunk]}))
        done["deleted"] += len(chunk)
        dequeue(chunk)


def _strip_block(notes: str) -> str:
    i, j = notes.find(BLOCK_START), notes.find(BLOCK_END)
    if i < 0 or j < i:
        return notes
    return (notes[:i] + notes[j + len(BLOCK_END):]).strip("\n")


def unsync(cur: dict, old: dict, d: dict | None) -> dict:
    """The owned fields of `cur` with what sync put there taken back out, and nothing else.
    `old` is the saved version from before sync touched it; `d` is the CRM contact (None if it
    is gone). A value the user added on their phone since — another email, a number, a note —
    stays. Names and organisations, which sync overwrites, go back to `old`'s."""
    crm_emails = {_norm(e) for e in (d or {}).get("emails", [])}
    crm_phones = {_last10(x) for x in (d or {}).get("phones", [])}
    crm_url = _url_key((d or {}).get("linkedin", ""))

    def keep(field, key, added_by_sync):
        before = {key(x) for x in _clean(old.get(field))}
        return [x for x in _clean(cur.get(field)) if key(x) in before or not added_by_sync(key(x))]

    out = {
        "emailAddresses": keep("emailAddresses", lambda x: _norm(x.get("value")),
                               lambda k: d is None or k in crm_emails),
        "phoneNumbers": keep("phoneNumbers", lambda x: _last10(x.get("value") or ""),
                             lambda k: d is None or k in crm_phones),
        "urls": keep("urls", lambda x: _url_key(x.get("value")), lambda k: d is None or k == crm_url),
        "nicknames": keep("nicknames", lambda x: _norm(x.get("value")),
                          lambda k: k == _norm(_display(old))),   # sync's nickname is the old name
        "clientData": [x for x in _clean(cur.get("clientData")) if x.get("key") not in (CRM_KEY, CREATED_KEY)],
        "names": _clean(old.get("names")),
        # sync's org is first; any the user added since (not in old, not the CRM's) stays after the old ones
        "organizations": _clean(old.get("organizations")) + [
            o for o in _clean(cur.get("organizations"))[1:]
            if {**o, "current": False} not in [{**x, "current": False} for x in _clean(old.get("organizations"))]],
    }
    bios = _clean(cur.get("biographies"))
    notes = _strip_block((bios[0].get("value") if bios else "") or "")
    out["biographies"] = [{**(bios[0] if bios else {}), "value": notes, "contentType": "TEXT_PLAIN"}] if notes else []
    return out


def restore(svc, owner: str, contact_id: str | None = None, latest: bool = False, admin: bool = False) -> dict:
    """Take sync's changes back out of `owner`'s backed-up contacts (or just `contact_id`): the
    name and organisation return to the FIRST saved version (before sync first touched it; the
    newest with `latest`), and the emails, numbers, URL, nickname, notes block and link key that
    sync added are removed. Anything the user added on their phone since stays. The contact leaves
    "Avanti CRM" if it was not in it before. The owner's `live` flag is switched off so the next
    run does not redo it; contacts the sync created are left in place (nothing is deleted)."""
    _ensure()
    with webdb._conn() as c:
        q = "SELECT resource_name, contact_id, person_json FROM google_contact_backup WHERE owner=?"
        args = [owner]
        if contact_id:
            q += " AND (contact_id=? OR resource_name IN (SELECT resource_name FROM google_contact_links " \
                 "WHERE owner=? AND contact_id=?))"
            args += [contact_id, owner, contact_id]
        rows = c.execute(q + " ORDER BY saved_at, rowid", args).fetchall()
    pick = {}
    for rn, cid, pj in rows:
        if latest or rn not in pick:
            pick[rn] = (cid, json.loads(pj))
    crm = {d["contact_id"]: d for d in push_set(admin, everyone=True)}
    _set_state(owner, live="")
    group, out = _state(owner).get("group_resource") or "", {"restored": 0, "left_group": 0, "live": "off"}
    for rn, (cid, old) in pick.items():
        cur = svc.people().get(resourceName=rn, personFields=PUSH_FIELDS).execute()
        body = {"etag": cur.get("etag", ""), **unsync(cur, old, crm.get(cid))}
        if not body["names"]:
            body.pop("names")   # a contact needs a name field only when it had one
        _send(svc.people().updateContact(resourceName=rn, updatePersonFields=",".join(f for f in OWNED if f in body),
                                         body=body))
        out["restored"] += 1
        if group and _in_group(cur, group) and not _in_group(old, group):
            _send(svc.contactGroups().members().modify(resourceName=group, body={"resourceNamesToRemove": [rn]}))
            out["left_group"] += 1
        with webdb._conn() as c:
            c.execute("DELETE FROM google_contact_links WHERE owner=? AND resource_name=?", (owner, rn))
        time.sleep(PAUSE)
    return out


def _my_owners(user) -> list[str]:
    import server
    return [e.lower() for e in server._member_emails(user)]


def _token_for(owner: str) -> str:
    import server
    slug = server._token_slug(owner)
    for path, s in tokens():
        if s == slug:
            return path
    raise LookupError(f"{owner} has not connected Google Contacts")


def contactsPushReport(user):
    """The caller's own dry-run reports (one per connected Google account of theirs). Sample
    diffs come from their own book, so no one else — admins included — is served them."""
    out = []
    for owner in _my_owners(user):
        st = _state(owner)
        if st.get("push_report") or st.get("push_counts"):
            out.append({"owner": owner, "live": st.get("live") == "1", "at": st.get("last_push_at") or "",
                        "mode": st.get("push_mode") or "", "counts": json.loads(st.get("push_counts") or "{}"),
                        "report": json.loads(st.get("push_report") or "{}")})
    return {"reports": out}


def contactsPushDryRun(user):
    """Run a dry run now for the caller's own connected Google account(s) and return the report.
    It only reads their book (outside prod the client cannot write at all)."""
    import server
    out = []
    for owner in _my_owners(user):
        try:
            path = _token_for(owner)
        except LookupError:
            continue
        svc = _people(path)
        res = push(svc, owner, admin=server._is_admin(owner), live=False)
        out.append({"owner": owner, "counts": res["counts"], "report": res["report"]})
    if not out:
        raise apierrors.UserError("Connect Google with Contacts first — no contacts token for your account")
    return {"reports": out}


def setContactsSyncLive(user, owner, live):
    """Admin: switch one account's push on or off. On requires a dry run first, so someone has
    seen what it will do."""
    contact_phones._require_admin(user)
    owner = (owner or "").strip().lower()
    st = _state(owner)
    if live and not st.get("push_counts"):
        raise apierrors.UserError(f"{owner} has no dry run yet — run one and read it before going live")
    _set_state(owner, live="1" if live else "")
    webdb.log("google_sync_state", owner, "edit", f"contacts push {'live' if live else 'off'}", user)
    return {"ok": True, "owner": owner, "live": bool(live)}

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("sync", help="pull every connected user's Google Contacts")
    one = sub.add_parser("pull-one", help="pull one token into one owner's book (local testing)")
    one.add_argument("--token", required=True)
    one.add_argument("--owner", required=True)
    sub.add_parser("phone-plan", help="print the phone dry run (counts + plan)")
    dry = sub.add_parser("dry-run", help="print what a push to one owner's book would do (writes nothing)")
    dry.add_argument("--owner", required=True)
    lv = sub.add_parser("set-live", help="switch one owner's push on or off")
    lv.add_argument("--owner", required=True)
    lv.add_argument("--off", action="store_true")
    rs = sub.add_parser("restore", help="put backed-up contacts back as they were before sync (prod only)")
    rs.add_argument("--owner", required=True)
    who = rs.add_mutually_exclusive_group(required=True)
    who.add_argument("--contact", help="one CRM contact id, C-xxxx")
    who.add_argument("--all", action="store_true")
    rs.add_argument("--latest", action="store_true", help="the newest saved version, not the pre-sync original")
    a = ap.parse_args()
    if a.cmd == "sync":
        sys.exit(sync_all())
    if a.cmd == "pull-one":
        print(pull(_people(os.path.expanduser(a.token)), a.owner.lower()))
    elif a.cmd == "dry-run":
        import server
        o = a.owner.lower()
        print(json.dumps(push(_people(_token_for(o)), o, admin=server._is_admin(o), live=False)["report"], indent=1))
    elif a.cmd == "set-live":
        if not a.off and not _state(a.owner.lower()).get("push_counts"):
            sys.exit(f"{a.owner} has no dry run yet — run `dry-run --owner {a.owner}` and read it first")
        _set_state(a.owner.lower(), live="" if a.off else "1")
        print(f"{a.owner}: live {'off' if a.off else 'on'}")
    elif a.cmd == "restore":
        o = a.owner.lower()
        import server
        print(restore(_people(_token_for(o)), o, None if a.all else a.contact, latest=a.latest,
                      admin=server._is_admin(o)))
    else:
        p, amb = phone_plan()
        print(json.dumps({"contacts": len(p), "plan": p, "ambiguous": amb}, indent=1))
