"""Builds the extra tables the web app shows, each pipeline run.

These derived helpers turn raw activity into things the team sees in the web
CRM — short relationship summaries, a triage queue of newly-spotted
donors/contacts, and the open questions the team needs to answer.

  run_summaries         write each active donor a 2-3 sentence relationship
                        summary + suggested actions (via Gemini), shown on the
                        account page.
  run_build_discoveries surface brand-new accounts/contacts the pipeline added
                        from activity, as a triage queue to keep or dismiss.
  run_detect_questions  file anything unresolved (an email we couldn't place, a
                        new Discord channel) as an open question — it shows up
                        as a tagging task in the web app.

RETIRED, September 2026: `run_todos` and the `todos` table it wrote. It built an
"awaiting reply" item per unanswered inbound thread, but `server.getTodos` — the
one list the Tasks page and every account page render — stopped reading that
table when `account_tasks` superseded it, so for months the pipeline wrote 1,481
rows a night that no view could show and only the ⚠ needs badge counted. Its
dismissal sidecar (todo_dismissals.json, load_dismissed, merge_dismissals) went
with it. The task lanes that remain are all in `server.getTodos`.

Pure builders (account_active, build_grant_summary, build_contact_summary) keep
their names and are unit-tested.
"""

from __future__ import annotations

import json
from collections import Counter
import os
import re
import sys

import pandas as pd
from dotenv import load_dotenv

# override=False: the environment wins (Secret Manager's current values on the VM). This module
# loads inside the web app; with override=True a stale .env put a pre-rotation
# WEB_OAUTH_CLIENT_JSON back, and every Gmail token refresh there failed (Nov 2026).
load_dotenv(override=False)

import channel_links
import datastore
import ignore_list
import llm_utils
import open_questions
import search

# ---- shared config ----
_EMAIL = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")


def _s(v) -> str:
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v).strip()


# ===========================================================================
# summaries  (was build_summaries.py)
# ===========================================================================
def _money(v) -> str:
    try:
        n = float(v)
    except (TypeError, ValueError):
        return ""
    if not n:
        return ""
    return f"₹{n/1e7:.2f}Cr" if abs(n) >= 1e7 else f"₹{n/1e5:.1f}L"


def account_active(brief_row) -> bool:
    try:
        n = float(brief_row.get("n_emails_30d") or 0)
    except (TypeError, ValueError):
        n = 0
    return n > 0 or bool(_s(brief_row.get("discord_next_steps")))


def build_grant_summary(grant, acct_nextstep: str) -> str:
    bits = []
    st = _s(grant.get("committed_status")) or _s(grant.get("status"))
    if st:
        bits.append(st)
    amt = _money(grant.get("amount_approved_fy27") or grant.get("fy27_amount"))
    if amt:
        bits.append("FY27 " + amt)
    head = " · ".join(bits)
    ns = acct_nextstep.replace("\n", " ").strip()[:160]
    return (head + (". " if head and ns else "") + ns).strip()


def build_contact_summary(last_date: str, last_subject: str) -> str:
    if not last_date:
        return ""
    return f"Last contact {last_date}" + (f" — {last_subject[:80]}" if last_subject else "")


def parse_account_summary(raw: str) -> dict:
    """LLM JSON → {summary, actions[]}. Falls back to treating the whole text as the summary."""
    txt = llm_utils.strip_fences(raw or "")
    try:
        d = json.loads(txt)
        acts = d.get("actions") or []
        acts = [_s(x) for x in acts if _s(x)] if isinstance(acts, list) else [_s(acts)]
        return {"summary": _s(d.get("summary")) or _s(txt), "actions": acts}
    except Exception:
        m = re.search(r"\{.*\}", txt, re.S)
        if m:
            try:
                return parse_account_summary(m.group(0))
            except Exception:
                pass
        return {"summary": _s(txt)[:400], "actions": []}


def _write_col(name, key, col, id2val):
    df = datastore.read(name)
    df[col] = df[key].map(lambda k: id2val.get(k, "")).fillna("")
    datastore.write(df, name)


def run_summaries():
    accounts = datastore.read("accounts")
    grants = datastore.read("grants")
    contacts = datastore.read("contacts")
    brief = datastore.read("account_brief") if datastore.exists("account_brief") else pd.DataFrame()
    emails = datastore.read("emails") if datastore.exists("emails") else pd.DataFrame()

    brief_by_id = {r["account_id"]: r for _, r in brief.iterrows()} if not brief.empty else {}
    nextstep_by_acct = {aid: _s(r.get("discord_next_steps")) for aid, r in brief_by_id.items()}

    acct_subjects: dict[str, list] = {}
    contact_last: dict[str, tuple] = {}
    if not emails.empty:
        em = emails.copy()
        em["ts_dt"] = pd.to_datetime(em["ts"], utc=True, errors="coerce")
        em = em.sort_values("ts_dt", ascending=False)
        addr2cid = {}
        for _, c in contacts.iterrows():
            for fld in ("primary_email", "other_emails"):
                for a in _EMAIL.findall(_s(c.get(fld)).lower()):
                    addr2cid.setdefault(a, c["contact_id"])
        for _, e in em.iterrows():
            subj = _s(e.get("subject"))
            for aid in _s(e.get("matched_account_ids")).split(","):
                if aid:
                    acct_subjects.setdefault(aid, [])
                    if subj and len(acct_subjects[aid]) < 8:
                        acct_subjects[aid].append(subj)
            parties = _EMAIL.findall((_s(e.get("sender")) + " " + _s(e.get("to_recipients")) + " " + _s(e.get("cc_recipients"))).lower())
            for a in parties:
                cid = addr2cid.get(a)
                if cid and cid not in contact_last:
                    d = e["ts_dt"]
                    contact_last[cid] = (d.strftime("%Y-%m-%d") if pd.notna(d) else "", subj)

    name_by_id = dict(zip(accounts["account_id"], accounts["account_name"]))
    acct_id_by_name = {v: k for k, v in name_by_id.items()}

    grant_summary = {}
    for _, g in grants.iterrows():
        aid = g.get("account_id") or acct_id_by_name.get(_s(g.get("donor_name")))
        grant_summary[g["grant_id"]] = build_grant_summary(g, nextstep_by_acct.get(aid, ""))

    contact_summary = {cid: build_contact_summary(d, subj) for cid, (d, subj) in contact_last.items()}

    _write_col("grants", "grant_id", "summary", grant_summary)
    _write_col("contacts", "contact_id", "summary", contact_summary)
    print(f"[build_summaries] grants {len(grant_summary)} · contacts {len(contact_summary)}")


# ---- real-time enrichment (web app: add a note → re-summarise that account) ----
def _web_account_notes(aid: str) -> str:
    """Recent team notes for an account from the live web DB (sqlite): its own
    donor_notes + the contact_notes of contacts under it, newest first."""
    import webdb
    rows = [(_s(r.get("ts")), _s(r.get("note"))) for r in webdb.rows("donor_notes")
            if _s(r.get("account_id")) == _s(aid) and _s(r.get("note"))]
    cids = {r.get("contact_id") for r in webdb.rows("contacts") if _s(r.get("account_id")) == _s(aid)}
    if cids:
        rows += [(_s(r.get("ts")), _s(r.get("note"))) for r in webdb.rows("contact_notes")
                 if r.get("contact_id") in cids and _s(r.get("note"))]
    rows.sort(reverse=True)
    return "\n".join("- " + n for _, n in rows[:12])


def _patch_overlay(aid: str, cols: dict) -> None:
    """Write derived columns into the local accounts.parquet overlay — the file
    the web reads `summary` from (server._overlay_map). Survives until the
    nightly recompute (which now also reads notes) overwrites it."""
    p = datastore.TABLES_DIR / "accounts.parquet"
    if not p.exists():
        return
    df = pd.read_parquet(p)
    if "account_id" not in df.columns:
        return
    mask = df["account_id"] == aid
    if not mask.any():
        return
    for col, val in cols.items():
        if col not in df.columns:
            df[col] = ""
        df.loc[mask, col] = val
    df.to_parquet(p, index=False)


def export_notes_for_bridge() -> None:
    """Mirror the live note tables to data/tables parquet + GCS so the nightly
    pipeline (which can't see the web sqlite) reads them in run_summaries."""
    import gcs_sync
    import webdb
    for tbl in ("donor_notes", "contact_notes"):
        try:
            pd.DataFrame(webdb.rows(tbl)).to_parquet(datastore.path(tbl), index=False)
            gcs_sync.push_file(datastore.path(tbl))
        except Exception as e:
            print(f"[export_notes_for_bridge] {tbl}: {e}", file=sys.stderr)


# ===========================================================================
# discoveries — triage queue for newly-surfaced accounts + contacts
# ===========================================================================
# The pulls auto-add new entities: contacts from email senders (notes carry an
# "email enrichment (first seen YYYY-MM-DD)" marker, account_id still blank) and
# prospect accounts from contact orgs (source=*prospect). This surfaces them as
# a triage queue so they can be reviewed/dismissed/promoted — with the decision
# preserved across nightly rebuilds (a dismissed/promoted item never resurfaces).
DISCOVERY_COLS = ["discovery_id", "kind", "entity_id", "name", "detail", "why",
                  "suggested_owner", "status", "first_seen", "created_at",
                  "updated_at", "decided_by"]
DISCOVERY_DAYS = 30                      # contacts: only surface those first seen recently
PROSPECT_SOURCES = {"contacts_prospect", "crm_prospect"}
_FIRST_SEEN_RE = re.compile(r"first seen (\d{4}-\d{2}-\d{2})")
_DECIDED = {"dismissed", "promoted"}     # terminal states — never resurface


def _domain_owner_map(accounts: pd.DataFrame) -> dict[str, str]:
    out: dict[str, str] = {}
    if "domain" not in accounts.columns:
        return out
    for _, a in accounts.iterrows():
        d = _s(a.get("domain")).lower().strip()
        poc = _s(a.get("fr_poc_initials")).strip()
        if d and poc and d not in out:
            out[d] = poc
    return out


def build_discoveries(contacts: pd.DataFrame, accounts: pd.DataFrame,
                      prior: pd.DataFrame, now=None) -> pd.DataFrame:
    now = now or pd.Timestamp.now(tz="UTC")
    now_iso = now.isoformat()
    cutoff = (now - pd.Timedelta(days=DISCOVERY_DAYS)).strftime("%Y-%m-%d")
    prior_by_id = {r["discovery_id"]: r for _, r in prior.iterrows()} if not prior.empty else {}
    dom_owner = _domain_owner_map(accounts)

    cands: list[dict] = []

    # --- new contacts: auto-added from email this run, seen recently ---
    # Linked or not. The pipeline's own domain-linking step (apply_contact_links) attaches a
    # new sender whose domain an account already has BEFORE this runs; skipping linked rows
    # meant anyone at a known-domain organisation never became a discovery, so never a live
    # contact (Oct 2026: senders from two known donor domains). The "first seen" marker is
    # written only on contacts the pipeline just created, never on live ones, and
    # promoteDiscoveries skips an email that is already a contact.
    if not contacts.empty:
        for _, c in contacts.iterrows():
            note = _s(c.get("notes"))
            m = _FIRST_SEEN_RE.search(note)
            if not m:
                continue  # not an email-enrichment discovery
            first_seen = m.group(1)
            if first_seen < cutoff:
                continue  # older than the rolling window — no longer "new"
            email = _s(c.get("primary_email")).lower().strip()
            if not email:
                continue
            domain = email.split("@", 1)[1] if "@" in email else ""
            cands.append({
                "discovery_id": f"contact:{email}", "kind": "contact",
                "entity_id": _s(c.get("contact_id")),
                "name": _s(c.get("full_name")) or email,
                "detail": email + (f" · {domain}" if domain else ""),
                "why": f"New email contact · {domain}" if domain else "New email contact",
                "suggested_owner": dom_owner.get(domain, ""),
                "first_seen": first_seen,
            })

    # --- new prospect accounts (auto-added from contact orgs) ---
    if not accounts.empty and "source" in accounts.columns:
        for _, a in accounts[accounts["source"].isin(PROSPECT_SOURCES)].iterrows():
            aid = _s(a.get("account_id"))
            if not aid:
                continue
            cands.append({
                "discovery_id": f"account:{aid}", "kind": "account", "entity_id": aid,
                "name": _s(a.get("account_name")) or aid,
                "detail": _s(a.get("domain")),
                "why": "Auto-added prospect account",
                "suggested_owner": _s(a.get("fr_poc_initials")),
                "first_seen": "",
            })

    rows, seen = [], set()
    for c in cands:
        did = c["discovery_id"]
        seen.add(did)
        p = prior_by_id.get(did)
        rows.append({
            **c,
            "status": _s(p["status"]) if p is not None else "new",
            "created_at": (p["created_at"] if p is not None else now_iso),
            "first_seen": (_s(p.get("first_seen")) or c["first_seen"]) if p is not None else c["first_seen"],
            "updated_at": now_iso,
            "decided_by": _s(p.get("decided_by")) if p is not None else "",
        })
    # Keep terminal decisions (dismissed/promoted) even if the entity dropped out
    # of the candidate set — so they never resurface as "new".
    for did, p in prior_by_id.items():
        if did not in seen and _s(p.get("status")) in _DECIDED:
            rows.append({c: p.get(c) for c in DISCOVERY_COLS})
    return pd.DataFrame(rows, columns=DISCOVERY_COLS)


def run_build_discoveries():
    if not datastore.exists("contacts") or not datastore.exists("accounts"):
        print("[discoveries] contacts/accounts missing — skipping", file=sys.stderr)
        return
    contacts = datastore.read("contacts")
    accounts = datastore.read("accounts")
    prior = datastore.read("discoveries") if datastore.exists("discoveries") \
        else pd.DataFrame(columns=DISCOVERY_COLS)
    disc = build_discoveries(contacts, accounts, prior)
    datastore.write(disc, "discoveries")
    n_new = int((disc["status"] == "new").sum()) if not disc.empty else 0
    by_kind = dict(disc["kind"].value_counts()) if not disc.empty else {}
    print(f"[discoveries] {len(disc)} total ({n_new} new) — {by_kind}")


# ===========================================================================
# open questions  (was detect_questions.py)
# ===========================================================================
SUGGESTED_OWNER = "MD"  # fallback only: detect_unmatched_emails prefers the receiving mailbox
NEW_CHANNEL_OWNER = "MD,RK"  # untagged channels → two named teammates to tag (a third until Nov 2026)
RECENT_DAYS = 30
MIN_MSGS_FOR_UNMATCHED = 2
MAX_EMAIL_QUESTIONS = 12
MAX_CHANNEL_QUESTIONS = 8

INTERNAL_DOMAINS = ("avantifellows.org",)
NOISE_LOCALS = {
    "no-reply", "noreply", "donotreply", "notifications", "notification",
    "alerts", "alert", "support", "info", "team", "hello", "mailer-daemon",
    "bounce", "bounces", "news", "newsletter", "updates", "billing",
    "calendar-notification", "google-calendar", "drive-shares-dm-noreply",
}
ADDR_RE = re.compile(r"[\w.+-]+@[\w.-]+\.\w+")


def _is_noise(email: str) -> bool:
    local, _, domain = email.lower().partition("@")
    if local in NOISE_LOCALS:
        return True
    if any(domain.endswith(d) for d in INTERNAL_DOMAINS):
        return True
    if "noreply" in local or "no-reply" in local:
        return True
    return False


def detect_unmatched_emails(open_keys: set[str]) -> int:
    try:
        emails = pd.read_parquet(datastore.path("emails"))
    except FileNotFoundError:
        return 0
    if emails.empty or "matched_account_ids" not in emails.columns:
        return 0

    df = emails.copy()
    df["ts_dt"] = pd.to_datetime(df["ts"], utc=True, errors="coerce")
    cutoff = pd.Timestamp.now(tz="UTC") - pd.Timedelta(days=RECENT_DAYS)
    df = df[df["ts_dt"] >= cutoff]
    unmatched = df[df["matched_account_ids"].fillna("").str.len() == 0]
    if unmatched.empty:
        return 0

    counts: dict[str, dict] = {}
    for _, r in unmatched.iterrows():
        sender = str(r.get("sender") or "")
        m = ADDR_RE.search(sender)
        if not m:
            continue
        addr = m.group(0).lower()
        if _is_noise(addr) or ignore_list.is_ignored(addr):
            continue
        c = counts.setdefault(addr, {"n": 0, "last": None, "subject": (r.get("subject") or "")[:120], "name": "",
                                     "mailboxes": Counter()})
        c["n"] += 1
        c["mailboxes"][str(r.get("viewing_user") or "").strip().lower()] += 1
        nm = str(r.get("sender_name") or "").strip()
        if nm and not c["name"]:
            c["name"] = nm
        ts = str(r.get("ts") or "")
        if not c["last"] or ts > c["last"]:
            c["last"] = ts[:10]

    ranked = sorted(
        ((a, c) for a, c in counts.items() if c["n"] >= MIN_MSGS_FOR_UNMATCHED),
        key=lambda kv: -kv[1]["n"],
    )

    import webdb
    import discovery_owner
    slugmap = discovery_owner.mailbox_map(webdb.rows("team"))
    created = 0
    for addr, c in ranked:
        if created >= MAX_EMAIL_QUESTIONS:
            break
        ctx = {"sender": addr, "sender_name": c.get("name", ""), "n_messages": c["n"], "last_seen": c["last"], "sample_subject": c["subject"]}
        if open_questions.dedup_key("unmatched_email", ctx) in open_keys:
            continue
        domain = addr.split("@", 1)[1]
        who = f"**{c['name']}** (`{addr}`)" if c.get("name") else f"**{addr}**"
        qtext = (
            f"Email from {who} ({c['n']} msgs, last {c['last']}) isn't linked to any donor. "
            f"Subject e.g. _{c['subject']}_. Which donor does this belong to — or is it a new one? "
            f"(reply: a donor name, 'new', or 'skip')"
        )
        # Whoever's inbox the mail landed in knows the sender; MD only when it is nobody's.
        owner = next((slugmap[mb] for mb, _ in c["mailboxes"].most_common() if mb in slugmap),
                     SUGGESTED_OWNER)
        open_questions.append("unmatched_email", qtext, context=ctx,
                              candidates=[domain], suggested_owner=owner)
        created += 1
    return created


def detect_new_channels(open_keys: set[str]) -> int:
    try:
        channels = pd.read_parquet(datastore.path("channel_summaries"))
        brief = pd.read_parquet(datastore.path("account_brief"))
    except FileNotFoundError:
        return 0
    if channels.empty:
        return 0

    linked = set(brief["discord_channel"].dropna().tolist()) if not brief.empty and "discord_channel" in brief.columns else set()

    created = 0
    for _, ch in channels.iterrows():
        if created >= MAX_CHANNEL_QUESTIONS:
            break
        name = ch.get("channel_name")
        if not name or name in linked:
            continue
        if channel_links.account_for(name) or channel_links.is_ignored(name):
            continue
        if int(ch.get("msg_count") or 0) < 1:
            continue
        ctx = {"channel_id": str(ch.get("channel_id")), "channel_name": name}
        if open_questions.dedup_key("new_channel", ctx) in open_keys:
            continue
        qtext = (
            f"Channel **#{name}** has activity but no matching donor account. "
            f"Create an account for it? (reply: 'create', a donor name to link to, or 'skip')"
        )
        open_questions.append("new_channel", qtext, context=ctx,
                              candidates=[name], suggested_owner=NEW_CHANNEL_OWNER)
        created += 1
    return created


def run_detect_questions():
    open_questions.pull_from_gcs_if_configured()
    ignore_list.pull_from_gcs_if_configured()
    channel_links.pull_from_gcs_if_configured()
    open_keys = open_questions.existing_open_keys()
    n_email = detect_unmatched_emails(open_keys)
    open_keys = open_questions.existing_open_keys()
    n_chan = detect_new_channels(open_keys)
    stale = open_questions.mark_stale(older_than_days=7)
    print(f"[detect_questions] filed {n_email} email + {n_chan} channel question(s); marked {stale} stale", file=sys.stderr)


# ===========================================================================
# free-form LLM instructions  (from the web app "+ LLM Instruction" button)
# ===========================================================================
# Instructions are applied natively by the web app in SQLite
# (server.addInstruction → server._apply_instruction_sqlite, reusing
# _parse_instruction + match_instruction_entity below). The legacy Instructions
# Google-Sheet tab + sheet-backed processor are retired; pull the tab on demand
# with ondemand.read_sheet --tab Instructions if ever needed.
_INSTR_SYSTEM = """You convert a fundraiser's free-form CRM instruction into a structured action.
Output ONLY JSON, no prose:
{
  "action": "note" | "dismiss" | "reminder" | "skip",
  "entity_type": "account" | "contact" | null,
  "entity_name": "<the donor/account or person the instruction is about>" | null,
  "text": "<concise note / reminder / dismissal reason>",
  "summary": "<one short line>"
}
Rules:
- "add note to X: ...", general status/update about a donor -> note, entity_name=X
- "dismiss/clear/remove the X reminder", "handled X", "stop chasing X", "X is done/dead" -> dismiss, entity_name=X
- "remind me to ...", "follow up with X ..." -> reminder, entity_name=X
- no clear donor/person -> entity_type null
"""


def classify_instruction_heuristic(text: str) -> str:
    t = (text or "").lower()
    if re.search(r"\b(dismiss|clear|remove|handled|resolved|stop chasing|is dead|are done)\b", t):
        return "dismiss"
    if re.search(r"\bremind|follow[\s-]?up\b", t):
        return "reminder"
    return "note"


def _parse_instruction(text: str) -> dict:
    fallback = {"action": classify_instruction_heuristic(text), "entity_type": None,
                "entity_name": None, "text": text, "summary": text[:80]}
    if not llm_utils.gemini_available():
        return fallback
    try:
        raw = (llm_utils.gemini_complete(_INSTR_SYSTEM, text, max_tokens=220) or "").strip()
        if raw.startswith("```"):
            raw = raw.strip("`").strip()
            if raw.startswith("json"):
                raw = raw[4:].strip()
        d = json.loads(raw)
        d.setdefault("text", text)
        d.setdefault("action", "note")
        return d
    except Exception:
        return fallback


def match_instruction_entity(name, accounts, contacts):
    """(entity_type, id, display) for a donor/account or contact name; (None,None,name) if unmatched."""
    name = (name or "").strip()
    if not name:
        return (None, None, "")
    try:
        m = search.search_accounts(name, accounts, limit=1) if accounts is not None and not accounts.empty else []
    except Exception:
        m = []
    if m:
        return ("account", m[0]["account_id"], m[0]["account_name"])
    if contacts is not None and not contacts.empty:
        nl = name.lower()
        for _, c in contacts.iterrows():
            if nl and nl in str(c.get("full_name", "")).lower():
                return ("contact", c["contact_id"], c.get("full_name", ""))
    return (None, None, name)
