"""Connector bridge: the Avanti MCP connector calls the CRM's own RPCs as the person signed in to it.

Why it exists. A claude.ai chat or a Claude Code cloud session has the Avanti connector attached
(mcp.avantifellows.org, repo avantifellows/data-assistant) but no signed-in CRM browser, so it could
read the CRM and never change it. On 25 Oct 2026 a cloud session resuming the US trip had to queue
~85 edits (RSVPs, notes, next steps) for someone at a Mac to type in by hand.

The agreed design is data-assistant/mcp-server/WRITE-ACCESS-PLAN.md (reviewed 21 Sep 2026). The
connector never writes SQLite. It runs on the same VM and POSTs to the CRM app:

    POST http://127.0.0.1:8080/api/agent/rpc
    Authorization: Bearer <AVANTI_AGENT_TOKEN>
    X-Acting-User: asha@example.org        <- the connector's OAuth subject
    {"method": "setEventAttendance", "args": ["EV-12", "C-345", "rsvped"]}

which lands in server.run_rpc, the SAME dispatch the website's /api/rpc uses (registry, the
viewer/editor gate, the worker-thread offload, error shape). The acting person is the `user` every
RPC receives, so change-log rows carry their name.

Gates, in order, each fail-closed:
  1. the request comes from this machine and not through Cloudflare (_loopback). cloudflared runs on
     this VM and hands every crm.avantifellows.org request to localhost:8080, so a loopback peer alone
     proved nothing: until 8 Dec 2026 every internet request passed this gate and only the token
     stopped it. A request that carries any header Cloudflare adds is now refused here;
  2. the bearer token (unset in prod -> refused). It is readable by root and the internal connector's
     account `mcp` only (/etc/avanti-mcp/agent-secret.env, root:mcp 0640); the public connector runs as
     `mcp-public` and can read neither that file nor mcp's /proc environ (data-assistant
     harden_service_user.sh, live since Nov 2026);
  3. the acting person has an ACTIVE team row with `agent_write` = "1" ("Can edit from Claude") or
     role "finance", each set by an admin on the Team page. That row gives them a tier (tier_of):
     finance (role finance), admin (role admin + agent_write) or editor (anyone else with
     agent_write). Break-glass admins get no bypass: the risk here is an unintended write, not a
     lockout;
  4. the method is open to that tier (agent_permissions): every RPC is a plain read, in exactly one
     group of the grid, or in NEVER. Admins switch groups on and off per tier on Team > Claude
     permissions, each change logged. NEVER stays closed for everyone: each item there widens what
     Claude may do (team and permission edits), ships code (the Deploy page), needs the person's own
     browser (Stripe's bank-link consent), or puts private numbers into a chat (phones, PANs, a private
     address book). Reads are anything in server._READ_OK except DENY_READS;
  5. the website's own permission gate, applied by run_rpc. A grid tick never beats it: an RPC the
     website keeps to admins stays with admins.

The grid (8 Dec 2026: "make all the RPC functions available through the connector", then
which tier gets what). Defaults: fundraising editors get everyday edits, WhatsApp links, money
tagging, receipts, cleanup and outbound; finance gets money tagging, receipts, grant money and the
imports/adjustments; admins get all of that plus the AI-heavy jobs and admin settings.

The finance role (3 Nov 2026). On the website "finance" is a viewer, so the money RPCs' own editor
checks would refuse it; for the length of one finance-tier call the bridge sets FINANCE_CALL to the
caller's email and server._is_editor honours it for that email.

tests/test_agent_rpc.py fails if an RPC is in no group and not a plain read, so a new RPC forces a
decision instead of quietly becoming callable (or quietly staying shut).

Edits go through agentPatch (field-level, validates only what was sent — a full-record saveRecord
re-submit trips the enum gate on stale values the caller never touched: 143 tasks, 19 accounts on
prod). saveRecord is allowed for CREATES only. Notes go through agentAddNote.

What the token bounds: it proves "a process running as root or `mcp` on this VM". The partner-facing
public connector used to run as `mcp` too, so it could have presented any agent_write person; it has
run as its own account since the Nov 2026 hardening, which closed that. The internal connector
presents whoever signed in to it over OAuth, so it is trusted to name the caller honestly.

Every change the bridge causes is stamped changelog.source='agent' (webdb.CHANGE_SOURCE, a
ContextVar so concurrent website writes stay 'web'). "What did Claude change?" =
    SELECT * FROM changelog WHERE source = 'agent' ORDER BY ts DESC;
"""
from __future__ import annotations

import hashlib
import hmac
import inspect
import json
import os
import sys
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Request   # module scope: FastAPI resolves the string annotations here
from fastapi.responses import JSONResponse

import agent_permissions
import grant_move
import webdb
from apierrors import UserError

# Who may call what is agent_permissions: every RPC sits in one group, each group is on or off per
# tier (editor / finance / admin), and admins change the grid on Team > Claude permissions. ALLOW is
# the everyday-edits group, kept by name because saveRecord and agentPatch are special-cased below.
ALLOW = agent_permissions.GROUPS["edits"][3]
NEVER = agent_permissions.NEVER
# The Team page's connector flag (saveTeamMember writes it, getTeam returns it).
TEAM_FLAGS = ("agent_write",)
# Editor-only methods that only read; harmless, so callable.
ALLOW_READS = {
    "getDuplicateGrants", "getEventGuestProfiles", "getLists", "getProjectionStatus", "listDonorFiles",
    "listGrants", "listStudentStories", "listPostStudents", "searchStudents", "pickContacts",
    "previewDuplicateFiles", "previewReclassifyFiles",
}
# The caller's email while a finance-tier call runs; server._is_editor reads it. A ContextVar, like
# webdb.CHANGE_SOURCE, so it follows run_rpc onto its worker thread and no other request sees it.
FINANCE_CALL: ContextVar[str] = ContextVar("finance_call", default="")


def finance_call_for(user) -> bool:
    """True while a finance-tier call runs for this user through the bridge (server._is_editor)."""
    f = FINANCE_CALL.get()
    return bool(f) and f == (user or "").strip().lower()
# In server._READ_OK (so a website viewer can call them) but not harmless: each writes or spends.
DENY_READS = {
    "getDonorPageUrl",        # mints a donor-portal token if none exists
    "accountForInstitution",  # creates an account
    "assistantChat", "helpChat",  # LLM calls (no CRM UI calls them since the in-app chat was removed)
    "searchPrivateContacts",  # a person's private address book, phone numbers included
}

# agentPatch: table -> fields it may change. "Almost anything a person can edit on the website"
# (12 Nov 2026), each validated the way the website validates it — enums, team refs,
# locations, dates, and links to other records by id or name. Renames cascade: account_name
# through webdb.rename_account (as saveRecord does), grant_name onto the grant's tasks.
#
# Money is open too (12 Nov 2026: "allow the money fields too") — to the people an admin
# gave "Can edit from Claude", the same as every other agentPatch field: a grant's fy*_amount and
# fy*_carry (grant_guards.clean_amount, digits only), entity and currency (enums), grant_code (present,
# human, the only live owner — apply_code, whose archived-duplicate parking runs on confirm only),
# cost_centre (no flexibility conflict), which account a grant sits on, a grant's or account's fc_nfc, an account's type,
# and grant creates through saveRecord. agentPatchGrantMoney stays for the finance role, which has no
# agent_write.
#
# Left out on purpose:
#   identity with its own RPC — a contact's full_name (agentRenameContact), partner_id
#     (agentSetPartner), ea_to_contact_id (ea_links.agentSetEA), archived (setArchived);
#   the synthetic institution combo (creates institution rows; setAccountInstitution is its own RPC);
#   machine-set or derived — comm_status (the nightly overlay rewrites it), champion_override
#     (set from inbox introductions; no website control), kb_status, engagement*, summary, dossier;
#   receipts and mailing — receipt_cc, receipt_role, mail_status (Mailchimp), and giving_vehicle /
#     vehicle_people (who counts as an individual donor, so whose giving is whose).
# saveRecord creates take the same fields plus the identity a new record needs (CREATE_EXTRA).
_GRANT_MONEY = {f"fy{y}_amount" for y in range(21, 33)} | {f"fy{y}_carry" for y in range(26, 33)} | {"utilised_amount"}
_GRANT_TEXT = {"period", "rejection_reason", "proposal_link", "budget_link", "kpi_link", "mou_link",
               "reports_link", "folder_link", "mou_summary", "comms_q1", "comms_q2", "comms_q3", "comms_q4",
               "comms_ask", "mou_status"}
FIELDS = {
    "Accounts": {"account_name", "type", "fc_nfc", "domain", "priority", "geoname_id", "location_note", "discord_channel",
                 "folder_link", "notes", "fr_poc", "board_poc", "next_steps",
                 "reach_notes",   # free-text "who to message and how" (account_people.py); replaces the old text
                 # the donor comms plan (comms_plan.py): core-donor flag, H/M/L/NA/TBD, handle URLs, the
                 # donor-side contact comms routes through
                 "comms_core_donor", "comms_engagement", "sm_handles", "comms_poc"},
    "Contacts": {"account", "organisation", "primary_email", "other_emails", "job_title", "owner", "board_poc",
                 "linkedin", "education", "work_history", "profile_summary", "talking_point", "geoname_id",
                 "location_note", "priority", "notes", "next_steps", "introduced_by", "travels_to", "avanti_alum",
                 "collaborator", "goes_by"},
    "Grants": {"grant_name", "account", "grant_code", "entity", "currency", "fc_nfc", "cost_centre", *_GRANT_MONEY,
               "grant_type", "status", "likelihood", "ops_poc", "comms_cadence",
               "reporting_frequency",   # free-text cadence label, e.g. "Quarterly Report, Annual Report"; dated rows untouched
               "grant_flexibility", "flexibility_description", "line_item_adherence", "utilisation", "surplus_use",
               "start_date", "end_date", "app_deadline", "decision_date", "utilised_as_of", "notes", *_GRANT_TEXT},
    "Tasks": {"title", "assignee", "deadline", "status", "notes", "account", "grant", "contact"},
    "Events": {"name", "host", "geoname_id", "location_note", "entity", "month", "year"},
    "CommsEngagements": {"account", "grant", "quarter", "type", "title", "due_date", "event_date", "date_status",
                         "comms_suggestion", "status", "owner", "link", "notes"},
}
CREATE_EXTRA = {
    "Accounts": set(), "Contacts": {"full_name"}, "Tasks": set(), "Events": set(), "CommsEngagements": set(),
    "Grants": set(),
}
_TEAM_REFS = {"fr_poc", "board_poc", "owner", "ops_poc", "assignee"}

# Money needs a SPECIFIC confirmation (12 Nov 2026: "for money field edits make sure the
# connector asks for a specific confirmation"). A change to any of these is previewed with an exact
# `money_confirmation` phrase spelling out every old → new value, and the write is refused unless the
# confirm call carries that phrase back. The phrase is what the chat must show the person and get a
# yes to — a generic "go ahead" earlier in the conversation is not consent to move money — and,
# being an argument, it is also what the person sees on the tool-approval card.
MONEY = {"Grants": _GRANT_MONEY | {"entity", "currency", "account", "fc_nfc"},   # account: which funder it books to; fc_nfc: FCRA class
         "Accounts": {"type", "fc_nfc"}}                                # receipt template, FCRA class
MONEY_ASK = ("This changes MONEY. Show the person this exact change and ask them to confirm it "
             "specifically (not a general go-ahead), then call again with confirm=True, if_unchanged, "
             "and money_confirmation set to the phrase exactly.")
_DATES = {"deadline", "due_date", "start_date", "end_date", "app_deadline", "decision_date",
          "utilised_as_of"}
_FLAGS = {"comms_core_donor"}   # TEXT flags the SCHEMA does not declare: "1" or "" only
_DEDUPE_HOURS = 24


def _fp(values: dict) -> str:
    """Fingerprint of the current values of the fields a patch touches (not the whole row: nightly
    jobs rewrite derived columns on accounts hourly, which would make every preview go stale)."""
    return hashlib.sha256(json.dumps(values, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _clean_all(server, table, values: dict, row_id: str = "", create: bool = False) -> dict:
    """Validate every field sent and return {column: stored value}. One field may set two columns:
    an unmatched place name is parked in location_note (as saveRecord does), and a comms
    engagement's account / grant land on account + account_id / grant_id."""
    out = {}
    for f, v in values.items():
        if f == "geoname_id":
            c = server.location_resolve.coerce(v)
            out["geoname_id"] = c["geoname_id"]
            if c.get("note") and "location_note" in FIELDS[table]:
                out["location_note"] = c["note"]
        elif table == "CommsEngagements" and f in ("account", "grant"):
            out.update(_comms_link(server, f, v, create))
        elif f not in out:
            out[f] = _clean(server, table, f, v, row_id)
    return out


def _clean(server, table, field, value, row_id: str = ""):
    """Validate one field the way setInlineField / saveRecord would, and return the stored value."""
    value = "" if value is None else str(value).strip()
    tbl = server._TBL[table]
    if not value and any(f["name"] == field and f.get("required") for f in server.SCHEMA[table]["fields"]):
        raise UserError(f"{field} is required and cannot be blank")
    enum = server._inline_enum_key(tbl, field) or ("yes" if field in _FLAGS else None)
    if enum and value and value not in server._allowed_values(enum):
        raise UserError(f"invalid {field} {value!r} (allowed: {', '.join(server._allowed_values(enum))})")
    if table == "Grants":
        value = server._gg.clean_amount(field, value)   # money stores as plain digits; non-money untouched
    if not value:
        return value
    if field == "board_poc":
        return _board_poc_value(server, value)
    if field in _TEAM_REFS:
        return _team_id(server, field, value)
    if field in _DATES:
        try:
            return datetime.strptime(value[:10], "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise UserError(f"{field}: {value!r} is not a date — send YYYY-MM-DD") from None
    if table == "Accounts" and field == "account_name":
        return _new_account_name(server, value, row_id)
    if table == "Accounts" and field == "comms_poc":
        return _live_contact(value, field)["contact_id"]
    if table == "Contacts" and field == "account":   # a comma-separated list of account names
        return ", ".join(dict.fromkeys(_live_account(v, field)["account_name"]
                                       for v in value.split(",") if v.strip()))
    if table == "Grants" and field == "account":
        return _live_account(value, field)["account_name"]
    if table == "Grants" and field == "grant_code":   # checks only; apply_code (it parks dups) runs on confirm
        code = server._gg.require_code(value)
        server._gg.assert_unique(server._rows("grants"), code, row_id)
        return code
    if table == "Tasks" and field == "account":
        return _live_account(value, field)["account_name"]
    if table == "Tasks" and field == "grant":
        return _live_grant(value, field)["grant_name"]
    if table == "Tasks" and field == "contact":
        return _live_contact(value, field)["full_name"]
    return value


def _team_id(server, field, value) -> str:
    """A team ref as a team_id. Takes what a chat naturally has: the team_id, initials, the full
    name (server._token_for), an email (primary or other), or a first name that only one active
    member has. Inactive members are refused, as the website's pickers only offer active ones."""
    team = webdb.rows("team")
    tid = server._token_for(value)
    row = next((t for t in team if (t.get("team_id") or "") == tid), None)
    v = value.lower()
    if row is None and "@" in v:
        row = next((t for t in team if v == (t.get("email") or "").strip().lower()
                    or v in (t.get("other_emails") or "").lower().replace(",", " ").split()), None)
    if row is None and len(v.split()) == 1:
        firsts = [t for t in team if (t.get("name") or "").lower().split()[:1] == [v]
                  and t.get("active") in (None, "1")]
        if len(firsts) > 1:
            raise UserError(f"{field}: {value!r} matches {', '.join(t.get('name') or '' for t in firsts)} "
                            "— give the full name or initials")
        row = firsts[0] if firsts else None
    if row is None:
        raise UserError(f"{field}: no team member {value!r} (give a name, initials, email or team_id from getTeam)")
    if row.get("active") not in (None, "1"):
        raise UserError(f"{field}: {row.get('name') or value} is not an active team member")
    return row["team_id"]


def _match(table, idcol, namecol, value, what, field):
    """One live row of `table` by its id or (case-insensitively) its name; the live one wins
    when an archived predecessor shares the name."""
    v = value.strip()
    rows = webdb.rows(table, f'"{idcol}" = ? OR LOWER("{namecol}") = LOWER(?)', (v, v))
    rows = [r for r in rows if not str(r.get("archived") or "").strip()]
    if not rows:
        raise UserError(f"{field}: no live {what} {v!r} (give its id or exact name)")
    exact = [r for r in rows if r.get(idcol) == v]
    if not exact and len(rows) > 1:
        raise UserError(f"{field}: {len(rows)} live {what}s are named {v!r} — give the id "
                        f"({', '.join(r[idcol] for r in rows)})")
    return (exact or rows)[0]


def _live_account(v, field):
    return _match("accounts", "account_id", "account_name", v, "account", field)


def _live_grant(v, field):
    return _match("grants", "grant_id", "grant_name", v, "grant", field)


def _live_contact(v, field):
    return _match("contacts", "contact_id", "full_name", v, "contact", field)


def _comms_link(server, field, value, create) -> dict:
    """A comms engagement names its account and keeps account_id beside it; its grant is a
    grant_id (saveRecord takes the grant's NAME on a create and resolves it itself)."""
    value = "" if value is None else str(value).strip()
    if field == "account":
        if not value:
            raise UserError("account is required and cannot be blank")
        a = _live_account(value, field)
        return {"account": a["account_name"]} if create else \
            {"account": a["account_name"], "account_id": a["account_id"]}
    if not value:
        return {"grant": ""} if create else {"grant_id": ""}
    g = _live_grant(value, field)
    return {"grant": g["grant_name"]} if create else {"grant_id": g["grant_id"]}


def _new_account_name(server, value, row_id) -> str:
    """An account's new name: no comma (contacts link by a comma list) and no other account
    already using it, archived ones included (a rename onto one would merge their links)."""
    import account_names
    try:
        return account_names.check_unique(value, row_id)
    except UserError as e:
        raise UserError(f"account_name: {e} (merging accounts stays on the website)") from None


def _board_poc_value(server, value: str) -> str:
    """board_poc holds one or more (comma-separated) values from the Lists page's Board POC
    list — a team_id for staff board members, a name for everyone else. Each token may be
    given as the stored value, the label, or (for staff) a handle/initials."""
    import list_admin
    opts = list_admin.options("board_poc")
    out = []
    for tok in [t.strip() for t in value.split(",") if t.strip()]:
        hit = next((o["value"] for o in opts
                    if tok == o["value"] or tok.lower() == (o["label"] or "").lower()), None)
        if hit is None:
            tid = server._token_for(tok)
            hit = next((o["value"] for o in opts if o["value"] == tid), None)
        if hit is None:
            raise UserError(f"board_poc: {tok!r} is not on the Board POC list "
                            f"(allowed: {', '.join(o['label'] for o in opts)})")
        out.append(hit)
    return ",".join(out)


def agentPatch(user, table, row_id, patch, confirm=False, if_unchanged="", money_confirmation=""):
    """Change some fields on one record. Only the fields sent are validated, written and logged.

    Call with confirm=False first: nothing is written; you get the record's name, the diff and an
    `if_unchanged` fingerprint. Then call again with confirm=True and that fingerprint. If someone
    changed those fields in between, the write is refused and you preview again.
    Tables: Accounts, Contacts, Grants, Tasks, Events, CommsEngagements; fields per table in
    agent_rpc.FIELDS. next_steps (Accounts, Contacts) replaces the old text. People (fr_poc, owner,
    ops_poc, assignee) take a name, first name, initials or email; links to other records
    (a contact's or task's account, a task's grant / contact, comms_poc) take an id or exact name;
    dates are YYYY-MM-DD. Renaming an account or grant carries its links along.
    A grant's account carries its tasks, reports, meetings and linked gifts (the preview's `move`
    lists them), or is refused with the reason.
    A task's status is Open, Doing, Done or Cancelled: Cancelled undoes a wrong task without
    counting it as done (task_states.py); there is no delete. A reporting row is cancelled with
    setReportingStatus(id, "cancelled", "", "", reason).
    MONEY (a grant's fyNN_amount / fyNN_carry / entity / currency / account, an account's type /
    fc_nfc) needs a specific confirmation: the preview returns a `money_confirmation` phrase listing
    every old → new value; show the person that exact change, get their explicit yes to it, then
    confirm with money_confirmation set to the phrase. Without it the write is refused."""
    if table not in FIELDS:
        raise UserError(f"table must be one of {', '.join(FIELDS)}")
    return _patch(user, table, row_id, patch, confirm, if_unchanged, FIELDS[table], money_confirmation)


def _grant_money_fields(server) -> set:
    return {f["name"] for f in server.SCHEMA["Grants"]["fields"]
            if server._gg.is_money_field(f["name"])} | {"entity", "currency"}


def agentPatchGrantMoney(user, grant_id, patch, confirm=False, if_unchanged="", money_confirmation=""):
    """Finance role only. Change a grant's money: fyNN_amount, fyNN_carry, entity (which books)
    and currency. Amounts may be typed with commas or ₹; they store as plain digits. Preview first
    (confirm=False shows the diff and a `money_confirmation` phrase), then — after the person has
    confirmed that exact change — confirm=True with the returned if_unchanged and the phrase."""
    import server
    return _patch(user, "Grants", grant_id, patch, confirm, if_unchanged, _grant_money_fields(server),
                  money_confirmation)


def _money_phrase(table, record, row: dict, changes: list) -> str:
    """The exact words a money change is confirmed with: every money field's old → new, with the
    grant's currency so '1500000' can't be read in the wrong unit. '' when no money moves."""
    money = [d for d in changes if d["field"] in MONEY.get(table, ())]
    if not money:
        return ""
    cur = (row.get("currency") or "").strip()
    def v(x, f):
        x = x if str(x).strip() else "(blank)"
        return f"{x} {cur}" if cur and x != "(blank)" and f.endswith(("_amount", "_carry")) else x
    parts = "; ".join(f"{d['field']} {v(d['old'], d['field'])} -> {v(d['new'], d['field'])}" for d in money)
    return f"CONFIRM MONEY on {table[:-1].lower()} {record}: {parts}"


def _patch(user, table, row_id, patch, confirm, if_unchanged, allowed: set, money_confirmation=""):
    """agentPatch's body: validate, preview / confirm, write and log only the fields in `allowed`."""
    import server
    if not isinstance(patch, dict) or not patch:
        raise UserError("patch must be a non-empty {field: value} object")
    bad = sorted(set(patch) - allowed)
    if bad:
        raise UserError(f"not editable through the connector on {table}: {', '.join(bad)} "
                         f"(allowed: {', '.join(sorted(allowed))})")
    tbl, key = server._TBL[table], server.SCHEMA[table]["key"]
    clean = _clean_all(server, table, patch, row_id=str(row_id))
    carried = []
    with webdb._conn() as c:
        if confirm:
            c.execute("BEGIN IMMEDIATE")       # re-read and write under one lock: the fingerprint holds
        row = c.execute(f'SELECT * FROM "{tbl}" WHERE "{key}" = ?', (row_id,)).fetchone()
        if row is None:
            raise UserError(f"no {table[:-1].lower()} {row_id}")
        row = dict(row)
        cur = {f: "" if row.get(f) is None else str(row.get(f)) for f in clean}
        diff = [{"field": f, "old": cur[f], "new": v} for f, v in clean.items() if cur[f] != v]
        fp = _fp({"cur": cur, "new": clean})   # binds the values previewed: confirm can't swap them
        name = row.get("account_name") or row.get("full_name") or row.get("grant_name") or \
            row.get("title") or row.get("name") or row_id
        renamed = next((d for d in diff if (table, d["field"]) == ("Grants", "grant_name")), None)
        if renamed:
            carried = _grant_tasks(c, row, renamed["old"])
        # A grant's account carries what hangs off it, or refuses (grant_move.py, as on the website).
        to = next((d["new"] for d in diff if (table, d["field"]) == ("Grants", "account")), "")
        move = grant_move.plan(row, grant_move._account_named(to), clean.get("grant_name", "")) if to else None
        if move:
            grant_move.refuse(move)
            fp = _fp({"cur": cur, "new": clean, "move": grant_move.fingerprint(move)})
        phrase = _money_phrase(table, f"{name} ({row_id})", dict(row, **{k: v for k, v in clean.items()
                                                                          if k == "currency"}), diff)
        if not confirm:
            extra = {"tasks_carried": len(carried)} if renamed else {}
            if move:
                extra["move"] = {k: v for k, v in grant_move.describe(move).items() if k in ("moves", "stays", "after")}
            if phrase:
                extra.update(money=True, money_confirmation=phrase, ask=MONEY_ASK)
            return {"preview": True, "record": name, "diff": diff, **extra, "if_unchanged": fp}
        if if_unchanged != fp:
            raise UserError("those fields, or the values sent, changed since the preview — preview again")
        if phrase and str(money_confirmation or "").strip() != phrase:
            raise UserError("this changes money and needs the person's specific confirmation: show them "
                            f"'{phrase}', and once they confirm that exact change, call again with "
                            "money_confirmation set to it")
        if table == "Grants" and {"grant_flexibility", "cost_centre", "grant_code", "entity", "currency"} & set(clean):
            server._gg.assert_grant_rules(dict(row, **clean))
        if diff:
            sets = ", ".join(f'"{d["field"]}" = ?' for d in diff)
            c.execute(f'UPDATE "{tbl}" SET {sets} WHERE "{key}" = ?', [d["new"] for d in diff] + [row_id])
        for tid in carried:   # tasks name their grant: carry them to the new name in the same write
            c.execute('UPDATE tasks SET "grant" = ? WHERE task_id = ?', (renamed["new"], tid))
        if move:
            grant_move.apply(c, move, user)
    edits = [d for d in diff if not (move and d["field"] == "account")]   # grant_move.log writes that one
    if edits:
        webdb.log_change(tbl, str(row_id), "edit", user, edits)
    if move:
        grant_move.log(move, user)
    for tid in carried:
        webdb.log_change("tasks", tid, "rename-cascade", user,
                         [{"field": "grant", "old": renamed["old"], "new": renamed["new"]}])
    if table == "Grants" and any(d["field"] == "grant_code" for d in diff):
        server._gg.apply_code(server._rows("grants"), str(row_id), clean["grant_code"], user)   # parks dead dups
    out = {"ok": True, "record": name, "written": diff}
    acc_rename = next((d for d in diff if (table, d["field"]) == ("Accounts", "account_name")), None)
    if acc_rename and acc_rename["old"]:   # grants / tasks / contacts link by name: same cascade as saveRecord
        n = webdb.rename_account(acc_rename["old"], acc_rename["new"])
        webdb.log_change("accounts", str(row_id), "rename-cascade", user,
                         [{"field": "refs", "old": acc_rename["old"], "new": f"{acc_rename['new']} ({n} rows)"}])
        out["links_carried"] = n
    if renamed:
        out["tasks_carried"] = len(carried)
    if move:
        out["moved_with_it"] = grant_move.carried(move)
    return out


def _grant_tasks(c, grant: dict, old_name: str) -> list:
    """Task ids that name this grant: same grant name on the grant's account, plus account-less
    tasks with that name when no other grant shares it (else they are not provably this one's)."""
    if not old_name:
        return []
    shared = c.execute('SELECT 1 FROM grants WHERE grant_name = ? AND grant_id <> ?',
                       (old_name, grant.get("grant_id"))).fetchone()
    q = 'SELECT task_id FROM tasks WHERE "grant" = ? AND (account = ?' + \
        ("" if shared else " OR IFNULL(account, '') = ''") + ")"
    return [r[0] for r in c.execute(q, (old_name, grant.get("account") or "")).fetchall()]


def _note_target(tid: str) -> tuple:
    """The notes table and key for a record id, found by looking the id up — never by its prefix.
    Accounts are not all ACC-…: AF USA's come in as USA-…, and a prefix test
    sent those to the contacts table, where they were refused as "no contact"."""
    if tid and webdb.one("accounts", "account_id", tid):
        return "donor_notes", "account_id"
    if tid and webdb.one("contacts", "contact_id", tid):
        return "contact_notes", "contact_id"
    raise UserError(f"no account or contact {tid}")


def agentAddNote(user, target_id, note):
    """Append a note to an account (ACC-…, USA-…) or contact (C-…), as the website's Notes box does.
    An identical note by the same person on the same record is not added
    twice within a day (a retried call), and says so."""
    note = str(note or "").strip()
    if not note:
        raise UserError("empty note")
    tid = str(target_id or "").strip()
    table, key = _note_target(tid)
    since = (datetime.now(timezone.utc) - timedelta(hours=_DEDUPE_HOURS)).isoformat()   # same shape as now_ts()
    with webdb._conn() as c:   # same person, record and text within a day = a retried call
        if c.execute(f'SELECT 1 FROM {table} WHERE "{key}"=? AND "user"=? AND note=? AND ts >= ?',
                     (tid, user, note, since)).fetchone():
            return {"ok": True, "duplicate": True}
    webdb.insert(table, {key: tid, "ts": webdb.now_ts(), "user": user, "note": note})
    webdb.log(table, tid, "note", note[:80], user)
    try:   # the nightly recompute reads notes from the GCS mirror; same best-effort as addNote
        import webdata
        webdata.export_notes_for_bridge()
    except Exception as e:  # noqa: BLE001
        print(f"[agentAddNote] notes mirror skipped: {e}", file=sys.stderr)
    return {"ok": True}


def _confirmable(fp_values, confirm, if_unchanged, preview: dict):
    """The preview / confirm handshake agentPatch uses, for the methods below: None when the
    caller may write, else the preview to return."""
    fp = _fp(fp_values)
    if not confirm:
        return {"preview": True, **preview, "if_unchanged": fp}
    if if_unchanged != fp:
        raise UserError("the record changed since the preview — preview again")
    return None


def _contact(cid: str) -> dict:
    c = webdb.one("contacts", "contact_id", str(cid or "").strip())
    if not c or str(c.get("archived") or "").strip():
        raise UserError(f"no live contact {cid}")
    return c


def agentSetPartner(user, contact_id, partner_id, confirm=False, if_unchanged=""):
    """Link two contacts as partners (spouses), both ways, by contact_id; "" clears the link.
    Any earlier partner on either side is unlinked, exactly as the website's Partner field does.
    Preview first (confirm=False), then confirm=True with the returned if_unchanged."""
    import partner_links
    me = _contact(contact_id)
    new = str(partner_id or "").strip()
    if new == me["contact_id"]:
        raise UserError("a contact cannot be their own partner")
    other = _contact(new) if new else {}
    old = (me.get("partner_id") or "").strip()
    held = (other.get("partner_id") or "").strip()
    preview = {"record": me.get("full_name"), "partner": other.get("full_name", ""),
               "was": me.get("partner") or "", "partner_was_linked_to": held if held != me["contact_id"] else ""}
    gate = _confirmable({"me": old, "new": new, "held": held}, confirm, if_unchanged, preview)
    if gate:
        return gate
    moved = partner_links.sync(me["contact_id"], new, old, user)
    return {"ok": True, "record": me.get("full_name"), "partner": other.get("full_name", ""), **moved}


def agentRenameContact(user, contact_id, full_name, confirm=False, if_unchanged=""):
    """Rename a contact (e.g. "Kiran" -> "Kiran Example"). Tasks name their contact by full_name, so
    the contact's open and closed tasks on the same account are carried to the new name, and a
    partner's copy of the name is refreshed. Preview first, then confirm=True with if_unchanged."""
    import partner_links
    me = _contact(contact_id)
    new = " ".join(str(full_name or "").split())
    old = (me.get("full_name") or "").strip()
    if not new:
        raise UserError("full_name is empty")
    accounts = [a.strip() for a in str(me.get("account") or "").split(",") if a.strip()]
    with webdb._conn() as c:
        q = "SELECT task_id FROM tasks WHERE contact = ?" + (
            f" AND account IN ({','.join('?' * len(accounts))})" if accounts else "")
        tasks = [r[0] for r in c.execute(q, [old, *accounts]).fetchall()]
    gate = _confirmable({"old": old, "new": new, "tasks": tasks}, confirm, if_unchanged,
                        {"record": old, "new_name": new, "tasks_carried": len(tasks)})
    if gate:
        return gate
    if new == old:
        return {"ok": True, "record": old, "written": []}
    webdb.update_fields("contacts", "contact_id", me["contact_id"], {"full_name": new})
    webdb.log_change("contacts", me["contact_id"], "edit", user, [{"field": "full_name", "old": old, "new": new}])
    for tid in tasks:
        webdb.update_fields("tasks", "task_id", tid, {"contact": new})
        webdb.log_change("tasks", tid, "rename-cascade", user, [{"field": "contact", "old": old, "new": new}])
    pid = (me.get("partner_id") or "").strip()
    if pid:
        partner_links.sync(me["contact_id"], pid, pid, user)   # refreshes the partner's copy of the name
    return {"ok": True, "record": new, "was": old, "tasks_carried": len(tasks)}


def agentDeleteNote(user, target_id, ts, confirm=False):
    """Delete a note on an account (ACC-…, USA-…) or contact (C-…), identified by its timestamp. Only a
    note the acting person wrote themselves — a wrong note logged from Claude, say — never a
    teammate's. Preview first (confirm=False shows the note), then confirm=True."""
    tid = str(target_id or "").strip()
    table, key = _note_target(tid)
    with webdb._conn() as c:
        row = c.execute(f'SELECT "user", note FROM {table} WHERE "{key}"=? AND ts=?', (tid, str(ts))).fetchone()
    if not row:
        raise UserError(f"no note on {tid} at {ts} (getContactFull / the account page list notes with their ts)")
    if str(row[0] or "").strip().lower() != str(user or "").strip().lower():
        raise UserError(f"that note was written by {row[0]}; only its author can delete it from here — "
                         "anyone else uses the website")
    if not confirm:
        return {"preview": True, "note": row[1]}
    with webdb._conn() as c:
        c.execute(f'DELETE FROM {table} WHERE "{key}"=? AND ts=?', (tid, str(ts)))
    webdb.log(table, tid, "note-delete", str(ts), user)
    return {"ok": True, "deleted": row[1][:80]}


def agentSetAccountPeople(user, account_id, people, confirm=False, if_unchanged=""):
    """Record who to talk to at an account: tag contacts with a role there, or remove a tag.
    people = [{"contact_id": "C-…", "role": "decision_maker", "note": "optional one line"}, …];
    add "remove": true to untag. Roles: decision_maker, executive_sponsor, champion (deal team),
    programme_csr, ea, finance_compliance; markers: lead (one per account; setting it
    moves it) and to_cultivate. One entry per tag, so a lead who decides is two entries. A note
    replaces that tag's old note. Thank-you lists = decision_maker / executive_sponsor /
    champion / programme_csr (account_people.THANK_YOU_ROLES).
    Preview first (confirm=False lists each change, the account's current tags, and warns about a
    contact not linked to the account), then confirm=True with the returned if_unchanged.
    Free text that is not a role goes in accounts.reach_notes through agentPatch."""
    import account_people
    acc = webdb.one("accounts", "account_id", str(account_id or "").strip())
    if not acc:
        raise UserError(f"no account {account_id}")
    aid = acc["account_id"]
    if not isinstance(people, list) or not people:
        raise UserError('people must be a non-empty list of {"contact_id", "role", "note"?, "remove"?}')
    want, warnings = [], []
    for p in people:
        if not isinstance(p, dict):
            raise UserError("each entry must be an object with contact_id and role")
        ct = _contact(p.get("contact_id"))
        try:
            role = account_people.role_key(p.get("role"))
        except ValueError as e:
            raise UserError(str(e)) from e
        want.append({"contact_id": ct["contact_id"], "name": ct.get("full_name") or "", "role": role,
                     "note": str(p.get("note") or "").strip(), "on": not p.get("remove")})
        linked = {n.strip().lower() for n in str(ct.get("account") or "").split(",") if n.strip()}
        if (acc.get("account_name") or "").strip().lower() not in linked:
            warnings.append(f"{ct.get('full_name')} ({ct['contact_id']}) is not linked to {acc.get('account_name')} "
                            f"(their account: {ct.get('account') or 'none'}) — the tag still shows on the account page")
    if sum(1 for w in want if w["on"] and w["role"] == "lead") > 1:
        raise UserError("an account has at most one lead; send one")
    webdb.ensure_schema()
    with webdb._conn() as c:
        if confirm:
            c.execute("BEGIN IMMEDIATE")       # re-read and write under one lock: the fingerprint holds
        cur = {(r[0], r[1]): r[2] or "" for r in c.execute(
            "SELECT contact_id, role, note FROM account_people WHERE account_id=?", (aid,)).fetchall()}
        changes = []
        for w in want:
            k = (w["contact_id"], w["role"])
            act = ("add" if k not in cur else "update" if cur[k] != w["note"] else "unchanged") if w["on"] \
                else ("remove" if k in cur else "unchanged")
            ch = {**{x: w[x] for x in ("contact_id", "name", "role", "note")}, "action": act}
            if w["on"] and w["role"] == "lead" and act == "add":
                ch["replaces_lead"] = [cid for (cid, r) in cur if r == "lead" and cid != w["contact_id"]]
            changes.append(ch)
        fp = _fp({"cur": sorted([*k, v] for k, v in cur.items()), "want": want})
        if not confirm:
            return {"preview": True, "record": acc.get("account_name"), "changes": changes, "warnings": warnings,
                    "current": account_people.for_account(aid), "if_unchanged": fp}
        if if_unchanged != fp:
            raise UserError("that account's tags, or the changes sent, moved since the preview — preview again")
        logged = [ch for w in want
                  for ch in account_people.apply(c, user, aid, w["contact_id"], w["role"], w["on"], w["note"])]
    if logged:
        webdb.log_change("accounts", aid, "edit", user, logged)
    return {"ok": True, "record": acc.get("account_name"), "written": [x for x in changes if x["action"] != "unchanged"],
            "people": account_people.for_account(aid)}


def method_ok(server, method, can: dict, current: dict | None = None) -> bool:
    """`can` is actor()'s {"tier", "edit", "finance"} for the caller; current an already-read grid."""
    plain_read = method in ALLOW_READS or (method in server._READ_OK and method not in DENY_READS)
    return method in server.RPC and agent_permissions.allowed(method, can.get("tier", ""), plain_read, current)


def token_ok(auth_header: str | None, is_prod: bool) -> bool:
    """With a token set, the header must match. Unset is allowed only on a laptop or in tests — not
    in prod and not on staging, whose DB is a prod copy carrying the real agent_write flags. An
    UNSET AVANTI_ENV counts as a laptop only under pytest: a fork started bare is not a laptop."""
    import web_security
    tok = os.environ.get("AVANTI_AGENT_TOKEN")
    if tok:
        return hmac.compare_digest(auth_header or "", f"Bearer {tok}")
    env = web_security.env()
    return not is_prod and (env in ("local", "test") or (env == "" and web_security._under_test()))


def tier_of(row: dict | None) -> str:
    """The grid column a team row sits in: "finance" (role finance), "admin" (role admin with
    "Can edit from Claude"), "editor" (anyone else with it), or "" (reads only, or nothing)."""
    row = row or {}
    role = (row.get("role") or "").strip().lower()
    if role == "finance":
        return "finance"
    if str(row.get("agent_write") or "") != "1":
        return ""
    return "admin" if role == "admin" else "editor" if role in ("", "editor") else ""


def actor(server, header: str) -> tuple[str, dict, str]:
    """(email, {"tier", "edit", "finance"}, "") for a person allowed to act through the connector,
    else ("", {}, why). tier is tier_of(their row); edit = agent_write; finance = role finance."""
    who = (header or "").strip().lower()
    if not who or who == "unknown":    # mcp's _caller() degrades to "unknown" when auth is lost
        return "", {}, "no signed-in person on the connector call"
    row = server._is_active_member(who)
    if not row:
        return "", {}, f"{who} is not an active CRM team member"
    can = {"tier": tier_of(row), "edit": str(row.get("agent_write") or "") == "1",
           "finance": (row.get("role") or "") == "finance"}
    if not (can["tier"] or can["edit"]):
        return "", {}, f"{who} does not have 'Can edit from Claude' — an admin can turn it on on the Team page"
    return who, can, ""


# cloudflared adds these to every request it carries from the internet to localhost (gate 1).
_PROXY_HEADERS = ("cf-connecting-ip", "cf-ray", "cf-ipcountry", "cf-visitor", "cf-access-jwt-assertion",
                  "x-forwarded-for", "x-forwarded-proto", "x-real-ip", "forwarded")


def _loopback(req) -> bool:
    """A process on this VM, not the internet arriving through the Cloudflare tunnel."""
    if not (req.client and req.client.host in ("127.0.0.1", "::1")):
        return False
    return not any(h in req.headers for h in _PROXY_HEADERS)


def refusal(method: str, can: dict) -> str:
    """Why this caller may not call this method, in words the chat can repeat."""
    if method in NEVER:
        return "is closed to the connector for everyone, admins included — use the website"
    g = agent_permissions.GROUP_OF.get(method)
    if g:
        label = agent_permissions.GROUPS[g][0]
        tier = can.get("tier") or ""
        if not tier:
            return ("needs 'Can edit from Claude' on the Team page" if not can.get("edit") else
                    "needs an editor, finance or admin role on the Team page")
        return (f"is in '{label}', which is off for {agent_permissions.TIER_LABELS[tier]} — an admin can "
                "change that on Team › Claude permissions")
    return "is not available through the connector — use the website (see /api/agent/methods)"


def methods(server, can: dict):
    out, current = [], agent_permissions.grid()
    for name, fn in sorted(server.RPC.items()):
        if method_ok(server, name, can, current):
            doc = (inspect.getdoc(fn) or "").split("\n\n")[0]
            if name == "agentPatch":   # the chat cannot read FIELDS: list them where it looks
                doc += (" People (fr_poc, owner, ops_poc, assignee) take a name, first name, initials or email;"
                        " record links take an id or exact name; dates YYYY-MM-DD. Fields — "
                        + "; ".join(f"{t}: {', '.join(sorted(f))}" for t, f in FIELDS.items()) + "."
                        " Tasks.status Cancelled undoes a wrong task without counting it as done (there is no"
                        " delete); an account task is cancelled with setAccountTaskStatus(id, 'cancelled'), a"
                        " reporting row with setReportingStatus(id, 'cancelled', '', '', reason).")
            if name in ("agentPatch", "agentPatchGrantMoney", "saveRecord"):   # where the chat looks
                doc += (" MONEY (Grants: fyNN_amount, fyNN_carry, entity, currency, account; Accounts: type, fc_nfc)"
                        + " needs a specific confirmation: the preview (or, for saveRecord, a 409) returns a "
                          "money_confirmation phrase listing every old -> new value. Show the person that exact "
                          "change, get their explicit yes to it, then send money_confirmation set to the phrase "
                          "(saveRecord: as a top-level key of the payload). Without it nothing is written.")
            out.append({"method": name, "read": name in server._READ_OK or name in ALLOW_READS,
                        "args": list(inspect.signature(fn).parameters)[1:], "doc": doc})
    return out


def _router():
    r = APIRouter()

    def _gate(req):
        import server
        if not _loopback(req) or not token_ok(req.headers.get("Authorization"), server._is_prod()):
            return "", {}, JSONResponse({"error": "forbidden"}, status_code=403)
        who, can, why = actor(server, req.headers.get("X-Acting-User"))
        return who, can, (JSONResponse({"error": why}, status_code=403) if why else None)

    @r.get("/api/agent/methods")
    def agent_methods(req: Request):
        import server
        who, can, refused = _gate(req)
        return refused or JSONResponse({"you": who, "editor": server._is_editor(who) and can["edit"],
                                        "finance": can["finance"], "methods": methods(server, can)})

    @r.post("/api/agent/rpc")
    async def agent_rpc(req: Request):
        import server
        who, can, refused = _gate(req)
        if refused:
            return refused
        body = await req.json()
        method, args = body.get("method"), body.get("args", [])
        if not isinstance(args, list):
            return JSONResponse({"error": "args must be a JSON list, in the order the method takes them"},
                                status_code=400)
        if not method_ok(server, method, can):
            why = refusal(method, can)
            return JSONResponse({"error": f"{method} {why}"}, status_code=403)
        if method == "saveRecord":
            p = args[0] if args and isinstance(args[0], dict) else {}
            if p.get("rowNum") or p.get("id"):
                return JSONResponse({"error": "saveRecord is for creating a record; change one with agentPatch"},
                                    status_code=400)
            table, values = p.get("table"), p.get("values") or {}
            if table not in CREATE_EXTRA or not isinstance(values, dict):
                return JSONResponse({"error": f"the connector can create: {', '.join(CREATE_EXTRA)}"}, status_code=400)
            ok = FIELDS[table] | CREATE_EXTRA[table]
            bad = sorted(set(values) - ok)
            if bad:
                return JSONResponse({"error": f"not settable through the connector on {table}: {', '.join(bad)} "
                                              f"(allowed: {', '.join(sorted(ok))})"}, status_code=400)
            try:
                checked = _clean_all(server, table, {k: v for k, v in values.items() if k in FIELDS[table]},
                                     create=True)
            except UserError as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            phrase = _money_phrase(table, f"(new) {values.get('grant_name') or values.get('account_name') or ''}".strip(),
                                   {"currency": checked.get("currency") or values.get("currency") or ""},
                                   [{"field": k, "old": "", "new": str(v)} for k, v in checked.items()
                                    if table == "Grants" and str(v).strip() and str(v).strip() != "0"])
            if phrase and str(p.get("money_confirmation") or "").strip() != phrase:
                return JSONResponse({"error": "this creates a record with money on it and needs the person's "
                                              "specific confirmation first",
                                     "money": True, "money_confirmation": phrase, "ask": MONEY_ASK.replace(
                                         "call again with confirm=True, if_unchanged, and",
                                         "send the same saveRecord again with")}, status_code=409)
            p = {k: v for k, v in p.items() if k != "money_confirmation"}
            args = [{**p, "values": {**values, **checked}}] + args[1:]
        token = webdb.CHANGE_SOURCE.set("agent")
        fin = FINANCE_CALL.set(who if can.get("tier") == "finance" and method in agent_permissions.GROUP_OF else "")
        try:
            return await server.run_rpc(method, args, who)
        finally:
            FINANCE_CALL.reset(fin)
            webdb.CHANGE_SOURCE.reset(token)

    return r


router = _router()
