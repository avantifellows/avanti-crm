"""Mailchimp Marketing API client — the CRM's live link to the mailing audience.

Replaces the manual "Mailchimp Master Sheet" round-trip: read the audience +
per-member tags directly, and (Phase 5) push CRM list changes back as tags.

Auth: Mailchimp Marketing API key. HTTP basic auth = (any-user, api_key).
  The datacenter is the suffix of the key, e.g. "…-us21" -> server "us21".
  Base URL: https://<dc>.api.mailchimp.com/3.0
Loaded from env MAILCHIMP_API_KEY, or Secret Manager secret
`avanti-mailchimp-api-key` (VM SA needs secretAccessor PER-SECRET).

Read:  list_audiences(); iter_members(list_id); member tags come inline.
Write: set_member_tags(list_id, email, add=[], remove=[]) — CRM = master.

Docs: https://mailchimp.com/developer/marketing/api/
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import Iterator

import requests

import email_common

# A real Mailchimp datacenter suffix is letters+digits, e.g. "us21" — never the
# "-usXX" / "-PASTE-KEY" placeholder from a setup command. Guards a bad secret
# from failing as a cryptic DNS error (host 'usxx.api.mailchimp.com' not found).
_DC_RE = re.compile(r"^[a-z]{2,}\d+$")

SECRET_NAME = "avanti-mailchimp-api-key"
_TIMEOUT = 30


def _load_key() -> str:
    """Mailchimp API key from env or Secret Manager. Loud if missing."""
    k = os.environ.get("MAILCHIMP_API_KEY")
    if k:
        return k.strip()
    from google.cloud import secretmanager
    client = secretmanager.SecretManagerServiceClient()
    project = os.environ.get("GCP_PROJECT") or _detect_project()
    name = f"projects/{project}/secrets/{SECRET_NAME}/versions/latest"
    return client.access_secret_version(
        request={"name": name}).payload.data.decode().strip()


def _detect_project() -> str:
    try:
        r = requests.get(
            "http://metadata.google.internal/computeMetadata/v1/project/project-id",
            headers={"Metadata-Flavor": "Google"}, timeout=2)
        if r.ok:
            return r.text.strip()
    except Exception:
        pass
    import subprocess
    return subprocess.check_output(
        ["gcloud", "config", "get-value", "project"]).decode().strip()


def _base(key: str) -> str:
    """https://<dc>.api.mailchimp.com/3.0 — dc = suffix after the last '-'."""
    dc = key.rsplit("-", 1)[1] if "-" in key else ""
    if not _DC_RE.match(dc):
        raise RuntimeError(
            f"MAILCHIMP_API_KEY has no valid datacenter suffix (got {dc!r}). A real "
            f"key ends in e.g. '-us21'; this looks like a placeholder. Fix the "
            f"avanti-mailchimp-api-key secret (or ~/.config/avanti-crm/mailchimp.env).")
    return f"https://{dc}.api.mailchimp.com/3.0"


def subscriber_hash(email: str) -> str:
    """Mailchimp member id = md5 of the lowercased email."""
    return hashlib.md5(email.strip().lower().encode()).hexdigest()


def _req(method: str, path: str, key: str | None = None, **kw) -> dict:
    key = key or _load_key()
    url = f"{_base(key)}{path}"
    r = requests.request(method, url, auth=("anystring", key),
                         timeout=_TIMEOUT, **kw)
    if not r.ok:
        raise RuntimeError(f"Mailchimp {method} {path} -> {r.status_code}: "
                           f"{r.text[:400]}")
    return r.json() if r.content else {}


# ---- read ----------------------------------------------------------------

def list_audiences(key: str | None = None) -> list[dict]:
    """All audiences (lists): [{id, name, stats.member_count}, …]."""
    data = _req("GET", "/lists?count=100&fields=lists.id,lists.name,"
                "lists.stats.member_count", key=key)
    return data.get("lists", [])


_MEMBER_FIELDS = ",".join(
    "members." + f for f in (
        "id", "email_address", "status", "tags", "merge_fields",
        "last_changed", "timestamp_opt")) + ",total_items"


def iter_members(list_id: str, status: str | None = None,
                 page: int = 1000, key: str | None = None,
                 fields: str | None = None) -> Iterator[dict]:
    """Yield every member of an audience (paginated by offset). `status`
    filters to subscribed/unsubscribed/cleaned/… when set; None = all.
    `fields` overrides the default field projection for this call (no global
    mutation). Tags arrive inline as member['tags'] = [{id, name}, …]."""
    key = key or _load_key()
    offset = 0
    while True:
        params = {"count": page, "offset": offset, "fields": fields or _MEMBER_FIELDS}
        if status:
            params["status"] = status
        data = _req("GET", f"/lists/{list_id}/members", key=key, params=params)
        members = data.get("members", [])
        if not members:
            break
        for m in members:
            yield m
        offset += len(members)
        if offset >= data.get("total_items", 0):
            break


# ---- write (Phase 5 — CRM is master) -------------------------------------

def set_member_tags(list_id: str, email: str, add: list[str] | None = None,
                    remove: list[str] | None = None, key: str | None = None) -> dict:
    """Add/remove tags on one member. Mailchimp creates tags on first use.
    POST /lists/{id}/members/{hash}/tags with {tags:[{name,status}]}."""
    tags = ([{"name": t, "status": "active"} for t in (add or [])]
            + [{"name": t, "status": "inactive"} for t in (remove or [])])
    if not tags:
        return {"skipped": True}
    return _req("POST", f"/lists/{list_id}/members/{subscriber_hash(email)}/tags",
                key=key, json={"tags": tags})


# ---- CRM import (P1/P2) --------------------------------------------------
#
# Which Mailchimp audiences we mirror into the CRM, and how each becomes a list.
# The Alumni audience (79ae4907e6, 3369 program students) is deliberately NOT here
# — it's a different population, kept out of the fundraising CRM. See the plan doc.
MASTER_AUDIENCE = "69b81d4bcd"          # "Avanti Fellows Mailchimp Master Sheet"
EVENT_AUDIENCES = {                     # audience_id -> CRM list name (family='Event')
    "760f54db4c": "2026 Annual Event Invites",
    "7993fdda06": "2026 Annual Event Attendees",
    "288840481b": "2026 Annual Event Non Attendees",
}

# Dirty live tags -> canonical CRM list name. None = drop (no list).
_TAG_NORMALISE = {
    "Podcast Guest Season 1": "Podcast Season 1 Guest",
    "US Visit 2024 Attendees": "US Visit October 2024 Attendees",
    "US Visit October 2024": "US Visit October 2024 Attendees",
    "Avanti Fellows Org Wide Email ID": None,
    "Not Tagged": None,                 # informational only, not a list
}
# Master tags that are Comms (everything else Master → FR).
_COMMS_TAGS = {
    "Podcast Season 1 Guest", "Podcast Season 2 Guest", "Avanti Fellows Staff",
    "US Visit October 2024 Attendees", "US Visit October 2025 Attendees",
    "Website Entry", "2025 Year End Update Jan 2026 New Contacts",
}


def _norm_tag(raw: str) -> str | None:
    raw = (raw or "").strip()
    if raw in _TAG_NORMALISE:
        return _TAG_NORMALISE[raw]
    return raw or None


def _member_name(mf: dict) -> str:
    parts = [(mf.get(k) or "").strip() for k in ("FNAME", "MNAME", "LNAME")]
    return " ".join(p for p in parts if p).strip()


def _member_location(mf: dict) -> str:
    parts = [(mf.get("MMERGE10") or "").strip(), (mf.get("MMERGE11") or "").strip()]
    return ", ".join(p for p in parts if p)


def _status_rank(statuses: set[str]) -> str:
    """A contact is 'active' if subscribed in any kept audience; else the worst
    suppressed state observed. Suppressed contacts get no list membership."""
    if "subscribed" in statuses:
        return "subscribed"
    if "unsubscribed" in statuses:
        return "unsubscribed"
    return "cleaned" if statuses else ""


def _pull_all(key: str) -> dict[str, dict]:
    """Pull the kept audiences; return {email_lower: aggregated member record}.
    Each record: {email, mc_id, statuses:set, lists:set(canonical list names), mf:dict}."""
    fields = ("members.id,members.email_address,members.status,members.tags,"
              "members.merge_fields,total_items")
    people: dict[str, dict] = {}
    kept = [MASTER_AUDIENCE, *EVENT_AUDIENCES]
    for lid in kept:
        for m in iter_members(lid, key=key, fields=fields):
            email = (m.get("email_address") or "").strip()
            if not email or "@" not in email:
                continue
            k = email.lower()
            rec = people.setdefault(k, {"email": email, "mc_id": m.get("id"),
                                        "statuses": set(), "lists": set(), "mf": {}})
            rec["statuses"].add(m.get("status"))
            if m.get("merge_fields") and not rec["mf"]:
                rec["mf"] = m["merge_fields"]
            if not rec.get("mc_id"):
                rec["mc_id"] = m.get("id")
            if lid == MASTER_AUDIENCE:
                for t in m.get("tags", []):
                    canon = _norm_tag(t.get("name", ""))
                    if canon:
                        rec["lists"].add(canon)
            else:
                rec["lists"].add(EVENT_AUDIENCES[lid])
    return people


def _seed_catalog(people: dict[str, dict], user: str) -> int:
    """Upsert the mailing_lists catalog from the observed lists. Idempotent —
    keeps existing rows (labels FR may have edited) and only fills new lists."""
    import webdb
    have = {r["list_name"] for r in webdb.rows("mailing_lists")}
    names: set[str] = set()
    for rec in people.values():
        names |= rec["lists"]
    now = webdb.now_iso()
    added = 0
    for i, name in enumerate(sorted(names)):
        if name in have:
            continue
        is_event = name in EVENT_AUDIENCES.values()
        aud = next((a for a, n in EVENT_AUDIENCES.items() if n == name), MASTER_AUDIENCE)
        family = "Event" if is_event else ("Comms" if name in _COMMS_TAGS else "FR")
        webdb.insert("mailing_lists", {
            "list_name": name, "label": name, "family": family,
            "mc_audience_id": aud,
            "mc_tag": "" if is_event else name,
            "membership_kind": "audience" if is_event else "tag",
            "active": "1", "sort_order": i, "created_by": user, "created_at": now,
        })
        added += 1
    return added


def run(dry_run: bool = False, user: str = "mailchimp-import") -> dict:
    """Pull the kept Mailchimp audiences and mirror them into the CRM:
      - upsert the mailing_lists catalog,
      - match each member to an existing contact by email, else create one,
      - set contacts.mail_status + mc_member_id,
      - add contact_lists memberships (source='mailchimp') for ACTIVE contacts only
        (suppressed = unsubscribed/cleaned get no list membership, per the plan).
    Idempotent: never duplicates a contact or a membership; never touches a
    source='manual' membership; never overwrites a non-empty CRM name/org/location."""
    import webdb
    import server   # new contacts are created through server.saveRecord; import it before the run
    key = _load_key()
    people = _pull_all(key)

    # Mailchimp POC (a first name) -> team initials, so a new contact inherits an
    # owner the CRM understands. Ambiguous first names (2+ team members) are skipped.
    from collections import Counter
    first_counts = Counter((t.get("name", "").split() or [""])[0].lower()
                            for t in webdb.rows("team"))
    poc2owner = {(t.get("name", "").split() or [""])[0].lower(): t["initials"]
                 for t in webdb.rows("team")
                 if first_counts[(t.get("name", "").split() or [""])[0].lower()] == 1}

    # email -> existing contact_id (primary + other emails)
    idx: dict[str, str] = {}
    current: dict[str, dict] = {}
    for c in webdb.rows("contacts"):
        current[c["contact_id"]] = c
        for e in [c.get("primary_email", "")] + \
                 (c.get("other_emails", "") or "").replace(";", ",").split(","):
            e = (e or "").strip().lower()
            if e and "@" in e:
                idx.setdefault(e, c["contact_id"])

    stats = {"pulled": len(people), "created": 0, "matched": 0, "suppressed": 0,
             "list_rows_added": 0, "catalog_added": 0}
    if dry_run:
        stats["would_create"] = sum(1 for k in people if k not in idx)
        stats["lists"] = sorted({n for r in people.values() for n in r["lists"]})
        return stats

    stats["catalog_added"] = _seed_catalog(people, user)
    now = webdb.now_iso()
    existing_mem = {(r["contact_id"], r["list_name"])
                    for r in webdb.rows("contact_lists")}

    for k, rec in people.items():
        status = _status_rank(rec["statuses"])
        cid = idx.get(k)
        if cid:
            fields = {"mail_status": status, "mc_member_id": rec.get("mc_id") or ""}
            cur = current.get(cid, {})
            # Write only what changed: rewriting all ~3,900 matched contacts every night
            # bumped every row and hid the real changes.
            fields = {f: v for f, v in fields.items() if str(cur.get(f) or "") != str(v)}
            if fields:
                webdb.update_fields("contacts", "contact_id", cid, fields)
                current[cid] = {**cur, **fields}   # two emails on one contact compare to the latest
                stats["updated"] = stats.get("updated", 0) + 1
            stats["matched"] += 1
        else:
            # A new contact goes through saveRecord, the path the web form uses (SCHEMA
            # defaults, enum checks, the changelog "add" row), not a raw insert -- the repo's
            # hard rule. Mailchimp-only fields the form does not carry are set after it.
            mf = rec["mf"]
            poc = (mf.get("MMERGE12") or "").strip().lower()
            res = server.saveRecord(user, {"table": "Contacts", "values": {
                "full_name": _member_name(mf) or rec["email"].split("@")[0],
                "primary_email": rec["email"],
                "owner": poc2owner.get(poc, ""),
            }})
            cid = res.get("id")
            if not cid:
                raise RuntimeError(f"saveRecord refused Mailchimp contact {rec['email']}: {res}")
            webdb.update_fields("contacts", "contact_id", cid, {
                "organisation": (mf.get("MMERGE9") or "").strip(),
                "location": _member_location(mf),
                "mail_status": status,
                "mc_member_id": rec.get("mc_id") or "",
            })
            idx[k] = cid
            stats["created"] += 1

        if status != "subscribed":
            stats["suppressed"] += 1
            continue                       # suppressed → no list membership
        for name in sorted(rec["lists"]):
            if (cid, name) in existing_mem:
                continue
            webdb.insert("contact_lists", {
                "contact_id": cid, "list_name": name, "source": "mailchimp",
                "added_by": user, "added_at": now})
            existing_mem.add((cid, name))
            stats["list_rows_added"] += 1

    webdb.export_mailing_to_parquet(push=False)
    return stats


# ---- write: upsert a member (CRM → Mailchimp) ----------------------------

def upsert_member(list_id: str, email: str, status_if_new: str = "subscribed",
                  merge_fields: dict | None = None, key: str | None = None) -> dict:
    """PUT a member into an audience. Uses `status_if_new` (NOT `status`), so an
    EXISTING member's subscription state is never changed — an already-unsubscribed
    person is not resurrected. New members are created with `status_if_new`.
    merge_fields are updated (CRM is master). PUT /lists/{id}/members/{hash}."""
    body: dict = {"email_address": email, "status_if_new": status_if_new}
    if merge_fields:
        body["merge_fields"] = {k: v for k, v in merge_fields.items() if v not in (None, "")}
    return _req("PUT", f"/lists/{list_id}/members/{subscriber_hash(email)}",
                key=key, json=body)


def archive_member(email: str, list_id: str = MASTER_AUDIENCE,
                   key: str | None = None) -> bool:
    """Archive a member out of an audience: DELETE /lists/{id}/members/{hash}.

    The counterpart the push never had. Deleting a contact in the CRM does not stop
    Mailchimp mailing them, so a row removed here as "not a fundraising contact" keeps
    receiving donor mail until it is archived. Archive, not permanent-delete — Mailchimp
    keeps the address suppressed, so a later sync cannot silently re-subscribe them, and
    the unsubscribe history survives.

    True if this call archived them; False if they were already suppressed — absent (404),
    or already archived/bounced/pending, which Mailchimp reports as **405 Method Not
    Allowed**, not 404. Treating that 405 as an error made a correct no-op read as
    "FAILED — Method Not Allowed" on every re-run, and left callers unable to tell an
    already-archived member from a real failure. Anything else still raises.
    """
    e = (email or "").strip().lower()
    if not e:
        return False
    try:
        _req("DELETE", f"/lists/{list_id}/members/{subscriber_hash(e)}", key=key)
        return True
    except RuntimeError as ex:
        msg = str(ex)
        if " -> 404" in msg:
            return False
        if " -> 405" in msg and "cannot be removed" in msg:
            return False
        raise


# CRM contact field → Master-audience merge tag (see the import field map).
def _merge_from_contact(c: dict) -> dict:
    fn = (c.get("full_name") or "").strip()
    first, last = (fn.split(" ", 1) + [""])[:2] if fn else ("", "")
    loc = (c.get("location") or "").split(",")
    return {"FNAME": first, "LNAME": last.strip(),
            "MMERGE9": (c.get("organisation") or "").strip(),
            "MMERGE10": (loc[0].strip() if loc else ""),
            "MMERGE11": (loc[1].strip() if len(loc) > 1 else "")}


ALL_CONTACTS_TAG = "All Contacts"
IMPORT_TAG = "CRM Import Jul 2026"   # marks members WE bulk-added — identifiable + reversible

# The CRM → Mailchimp contact push is OFF by default (2026-08-06). The Jul-2026 bulk
# import created 2,784 members with the core fields blank (Organization/City/Country
# and both POC columns were never mapped), so comms could not segment them. Nothing
# goes into an audience again until a contact carries the fields the comms team requires:
# First Name, Last Name, Organization, City, Country, Avanti Fellows POC,
# Organization POC/Individual Donor, Tags. Set AVANTI_MAILCHIMP_PUSH=1 to re-enable
# (the clean re-import). Only the CREATE/enrich push is gated — the Mailchimp → CRM
# pull, tag reconcile on already-present members, and the unsubscribe pull-back all
# keep running, because those only ever read or protect suppression state.
PUSH_ENV = "AVANTI_MAILCHIMP_PUSH"


def push_enabled() -> bool:
    return os.environ.get(PUSH_ENV, "").strip() == "1"


def _pull_master(key: str) -> dict:
    """Master audience as {email_lower: {tags:set, status, merge:dict}}."""
    existing: dict[str, dict] = {}
    for m in iter_members(MASTER_AUDIENCE, key=key,
                          fields="members.email_address,members.status,members.tags,"
                                 "members.merge_fields,total_items"):
        e = (m.get("email_address") or "").strip().lower()
        if e:
            existing[e] = {"tags": {t["name"] for t in m.get("tags", [])},
                           "status": m.get("status"), "merge": m.get("merge_fields", {})}
    return existing


def push_all_contacts(dry_run: bool = True, user: str = "crm-sync",
                      limit: int | None = None, existing: dict | None = None,
                      key: str | None = None) -> dict:
    """Push every REAL CRM contact (webdb.contact_kinds != 'imported', not
    unsub/cleaned) into the Master audience:
      - create as subscribed if new (with name/org/city/country), tag 'All Contacts'
        + 'CRM Import Jul 2026' (so bulk-adds are identifiable/reversible);
      - existing members: tag 'All Contacts', and FILL BLANK merge-fields from the
        CRM (company etc) — never overwrites data Mailchimp already has, never
        changes an existing subscription status.
    `existing` = pre-pulled _pull_master map (sync passes it to pull once).
    dry_run reports the plan and writes NOTHING. Idempotent."""
    import webdb
    if not push_enabled():
        msg = (f"CRM → Mailchimp contact push is DISABLED ({PUSH_ENV} != '1'). No member "
               f"created, tagged or enriched. Re-enable only once contacts carry the "
               f"required core fields — see push_enabled().")
        logging.warning("[mailchimp] %s", msg)
        return {"disabled": True, "reason": msg, "created": 0, "tagged": 0,
                "enriched": 0, "to_create": 0, "to_tag": 0, "errors": 0}
    key = key or _load_key()
    kinds = webdb.contact_kinds()
    _MF = ("FNAME", "LNAME", "MMERGE9", "MMERGE10", "MMERGE11")
    if existing is None:
        existing = _pull_master(key)
    plan = {"real": 0, "skipped_suppressed": 0, "skipped_imported": 0,
            "to_create": 0, "to_tag": 0, "to_enrich": 0, "already_ok": 0, "no_email": 0}
    todo = []
    for c in webdb.rows("contacts"):
        email = (c.get("primary_email") or "").strip()
        # Skip anything unmailable — blank, malformed, or a system sender (no-reply,
        # invitations@, a googlegroups list). Mailchimp 400s on those, so without this
        # gate the push reports the same handful of errors on every single run.
        if not email_common.mailable_email(email):
            plan["no_email"] += 1
            continue
        if kinds.get(c["contact_id"]) == "imported":
            plan["skipped_imported"] += 1
            continue
        if (c.get("mail_status") or "") in ("unsubscribed", "cleaned"):
            plan["skipped_suppressed"] += 1
            continue
        plan["real"] += 1
        cur = existing.get(email.lower())
        needs_create = cur is None
        mc_suppressed = cur is not None and cur["status"] in ("unsubscribed", "cleaned")
        needs_tag = (not mc_suppressed) and (needs_create or ALL_CONTACTS_TAG not in cur["tags"])
        target = _merge_from_contact(c)
        # enrich = fill only fields blank in Mailchimp (never overwrite MC data)
        enrich = {}
        if cur is not None and not mc_suppressed:
            enrich = {k: target[k] for k in _MF
                      if target.get(k) and not (cur["merge"].get(k) or "").strip()}
        if needs_create:
            plan["to_create"] += 1
        if needs_tag:
            plan["to_tag"] += 1
        if enrich:
            plan["to_enrich"] += 1
        if not needs_create and not needs_tag and not enrich:
            plan["already_ok"] += 1
        if needs_create or needs_tag or enrich:
            todo.append((email, target, needs_create, needs_tag, enrich))
    plan["sample"] = [{"email": t[0], "create": t[2], "tag": t[3],
                       "enrich": list(t[4])} for t in todo[:8]]
    if dry_run:
        plan["dry_run"] = True
        return plan
    done = {"created": 0, "tagged": 0, "enriched": 0, "errors": 0}
    for email, target, needs_create, needs_tag, enrich in (todo[:limit] if limit else todo):
        try:
            if needs_create:
                upsert_member(MASTER_AUDIENCE, email, status_if_new="subscribed",
                              merge_fields=target, key=key)
                set_member_tags(MASTER_AUDIENCE, email,
                                add=[ALL_CONTACTS_TAG, IMPORT_TAG], key=key)
                done["created"] += 1
            else:
                if enrich:
                    upsert_member(MASTER_AUDIENCE, email, status_if_new="subscribed",
                                  merge_fields=enrich, key=key)
                    done["enriched"] += 1
                if needs_tag:
                    set_member_tags(MASTER_AUDIENCE, email, add=[ALL_CONTACTS_TAG], key=key)
                    done["tagged"] += 1
        except Exception as e:  # noqa: BLE001
            done["errors"] += 1
            done.setdefault("error_sample", [])
            if len(done["error_sample"]) < 5:
                done["error_sample"].append(f"{email}: {str(e)[:120]}")
    plan.update(done)
    plan["dry_run"] = False
    return plan


# ---- nightly two-way sync -------------------------------------------------

def _sync_list_tags(existing: dict, dry_run: bool, key: str) -> dict:
    """Reconcile CRM tag-list membership → Mailchimp tags on the Master audience.
    CRM is master: a manual/mailchimp membership adds the tag; a 'removed' tombstone
    removes it. Only touches tags in our catalog (membership_kind='tag' on the Master
    audience) — event/audience lists are read-only, and unrelated MC tags are left alone."""
    import webdb
    catalog = {r["list_name"]: (r.get("mc_tag") or r["list_name"])
               for r in webdb.rows("mailing_lists")
               if (r.get("membership_kind") or "tag") == "tag"
               and (r.get("mc_audience_id") or MASTER_AUDIENCE) == MASTER_AUDIENCE}
    managed = set(catalog.values())
    cid2email = {c["contact_id"]: (c.get("primary_email") or "").strip().lower()
                 for c in webdb.rows("contacts")}
    want_add, want_remove = {}, {}   # email -> set(tags)
    for r in webdb.rows("contact_lists"):
        tag = catalog.get(r["list_name"])
        if not tag:
            continue
        email = cid2email.get(r["contact_id"])
        if not email or email not in existing:
            continue
        if existing[email]["status"] in ("unsubscribed", "cleaned"):
            continue
        has = tag in existing[email]["tags"]
        if (r.get("source") or "") == "removed":
            if has:
                want_remove.setdefault(email, set()).add(tag)
        elif not has:
            want_add.setdefault(email, set()).add(tag)
    out = {"tag_adds": sum(len(v) for v in want_add.values()),
           "tag_removes": sum(len(v) for v in want_remove.values()), "errors": 0}
    if dry_run:
        return out
    for email, tags in want_add.items():
        try:
            set_member_tags(MASTER_AUDIENCE, email, add=list(tags), key=key)
        except Exception:  # noqa: BLE001
            out["errors"] += 1
    for email, tags in want_remove.items():
        try:
            set_member_tags(MASTER_AUDIENCE, email, remove=list(tags), key=key)
        except Exception:  # noqa: BLE001
            out["errors"] += 1
    return out


def _pull_statuses(existing: dict, dry_run: bool) -> dict:
    """Pull Mailchimp unsubscribes/cleans back into contacts.mail_status so the CRM
    never re-mails or resurrects them. Matches by email; never flips a CRM contact
    back to subscribed here (that only happens on a real re-subscribe in Mailchimp)."""
    import webdb
    by_email = {}
    for c in webdb.rows("contacts"):
        e = (c.get("primary_email") or "").strip().lower()
        if e:
            by_email.setdefault(e, c)
    changed = 0
    updates = []
    for email, m in existing.items():
        st = m["status"]
        if st not in ("unsubscribed", "cleaned"):
            continue
        c = by_email.get(email)
        if c and (c.get("mail_status") or "") != st:
            updates.append((c["contact_id"], st))
    if not dry_run:
        for cid, st in updates:
            webdb.update_fields("contacts", "contact_id", cid, {"mail_status": st})
    changed = len(updates)
    return {"status_pulled": changed}


def sync(dry_run: bool = True, user: str = "crm-sync") -> dict:
    """Nightly CRM → Mailchimp reconcile (CRM is master). Idempotent. Pulls the
    Master audience once, then:
      A. push new/real contacts → Master + 'All Contacts' (create/tag/enrich),
      B. reconcile tag-list membership → Mailchimp tags (manual add/remove),
      C. pull unsubscribes/cleans back into contacts.mail_status.
    dry_run reports the plan and writes nothing."""
    key = _load_key()
    existing = _pull_master(key)
    a = push_all_contacts(dry_run=dry_run, user=user, existing=existing, key=key)
    b = _sync_list_tags(existing, dry_run=dry_run, key=key)
    c = _pull_statuses(existing, dry_run=dry_run)
    # Carry `disabled`/`reason` through. Without them the caller sees created=0 and
    # cannot tell "nothing to push" from "the push is switched off" — a silent no-op
    # on a button the user just clicked.
    contacts = {k: a.get(k) for k in
                ("created", "tagged", "enriched", "to_create", "to_tag", "errors")}
    for k in ("disabled", "reason"):
        if a.get(k):
            contacts[k] = a[k]
    return {"dry_run": dry_run, "contacts": contacts, "list_tags": b, "status": c}


def nightly(user: str = "crm-sync") -> dict:
    """One nightly reconcile in both directions: pull Mailchimp → CRM (new members,
    tags, list membership) with run(), then push CRM → Mailchimp + status with sync().
    Pull first so the CRM has the latest audience state before it pushes back."""
    pull = run(user=user)
    push = sync(dry_run=False, user=user)
    return {"pull": pull, "push": push}


# ---- diagnostic ----------------------------------------------------------

def _selftest() -> None:
    """Validate creds: list audiences, count members, sample tags."""
    import json
    from collections import Counter
    key = _load_key()
    auds = list_audiences(key)
    print(f"[mailchimp] {len(auds)} audience(s):")
    for a in auds:
        print(f"  {a['id']}  {a['name']}  "
              f"members={a.get('stats', {}).get('member_count')}")
    if not auds:
        return
    lid = auds[0]["id"]
    tagc: Counter = Counter()
    n = by_status = 0
    status = Counter()
    sample = []
    for m in iter_members(lid, key=key):
        n += 1
        status[m.get("status")] += 1
        for t in m.get("tags", []):
            tagc[t["name"]] += 1
        if len(sample) < 3:
            sample.append({"email": m.get("email_address"),
                           "status": m.get("status"),
                           "tags": [t["name"] for t in m.get("tags", [])]})
    print(f"\n[mailchimp] audience {lid}: {n} members  status={dict(status)}")
    print(f"[mailchimp] {len(tagc)} distinct tags:")
    for t, c in tagc.most_common():
        print(f"  {c:5d}  {t}")
    print("\nsample:", json.dumps(sample, indent=2))


if __name__ == "__main__":
    _selftest()
