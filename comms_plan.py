"""Donor comms plan — the comms team's FY26-27 sheet, landed in the CRM.

The comms lead keeps one tab ("Donor Comms Requirements FY 26-27") with, per grant:
who the donor's person is, whether the donor is a core donor, how much comms work the
relationship carries, the donor's official LinkedIn/Instagram handles, the quarterly
deliverables we owe, and the donor's ask in their own words (including hard restrictions
like "no social media mentions per the MoU"). None of that was in the CRM, so an FR
looking at a grant could not see what comms had promised the donor.

Where each field lands (the owner's split):
  account  — comms_core_donor, comms_engagement, sm_handles, comms_poc (a contact_id)
  grant    — comms_q1..comms_q4 (deliverables), comms_ask

The sheet stays the comms team's working surface; this is a re-runnable pull, not a
two-way sync. Every write is an absolute SET of the columns above on rows that already
exist, so a second run is a no-op — it never creates or deletes an account or grant
(see the loader rule in CLAUDE.md).

Run it:
    python -m comms_plan            # dry run: print every write it would make
    python -m comms_plan --apply    # write
"""
from __future__ import annotations

import os
import re
import sys

import drive_config
import grant_funnel
import webdb

SHEET_ID = os.environ.get("AVANTI_COMMS_SHEET_ID", drive_config.SHEETS["comms"])
TAB = os.environ.get("AVANTI_COMMS_TAB", "Donor Comms Requirements FY 26-27")

# Header prefixes — the sheet's headers are multi-line ("Official SM Handles\n- Instagram
# \n- LinkedIn"), so match on a prefix instead of the exact string.
COL = {
    "donor": "Name of the Donor",
    "grant_name": "Grant Name",
    "donor_poc": "Donor POC",
    "engagement": "Comms Engagement",
    "handles": "Official SM Handles",
    "core": "Core Donor",
    "grant_code": "Grant Code",
    "ask": "Comms Collaboration",
    "notes": "Notes",
}
QUARTER_COL = {q: f"Q{q[1]} Deliverables" for q in ("Q1", "Q2", "Q3", "Q4")}

# Sheet cells that mean "nothing here". "TBD"/"NA" are decisions not yet made, and
# writing them would look like real data in the CRM.
NULLISH = {"", "na", "n/a", "none", "nil", "tbd", "not required", "not requried", "-",
           "not applicable"}

# --- Reconciliation with the sheet's quirks -------------------------------------------
# The sheet and the CRM disagree in small, specific ways, each fixed by a lookup in
# Avanti's private config (org_config.py, key `comms_plan`), because every entry names a
# real donor, contact or grant:
#   code_alias          sheet grant code → the CRM grant that carries the plan
#                       (a sheet that reuses a code; a mirror grant archived on prod)
#   code_by_grant_name  lowercased grant name → grant code, for rows with a blank code
#   account_by_donor    sheet donor name (normalised) → account_id where names differ —
#                       mostly AF USA re-grants, whose comms fields belong on the upstream
#                       funder's own account, not on AF USA
#   poc_by_name         sheet POC text (lowercased) → contact_id, for spelling variants and
#                       first-name-only cells; "" = one of OUR people, leave comms_poc blank
#   contacts_to_create  [{full_name, primary_email, account, linkedin?}] the one-off
#                       fix_contacts repair creates or adopts (never a duplicate email)
#   contact_account_fix contact_id → account_name, contacts never attached to their account
#   notes_as_ask_donors donors whose requirements live in a Notes cell on a grant-less row;
#                       attached to the newest grant on the account instead
# Example: {"code_alias": {"EXF-COE": "EXF-NGL"}, "poc_by_name": {"asha": "C-TEST01"}}
def _cfg(name: str, default):
    import org_config
    return (org_config.get("comms_plan", {}) or {}).get(name, default)


ENGAGEMENT_RANK = {"H": 3, "M": 2, "L": 1}

# A restriction, not a deliverable. Donors who forbid or gate comms get that typed into
# whatever cell was to hand — one funder's "no social media mentions are allowed" is repeated
# in all four quarter columns, which would otherwise read as four planned posts. Such text
# is routed to the ask (where the UI flags it in amber) and dropped from the quarters.
# Deliberately narrow: "budget approved by <donor>" is not a restriction.
RESTRICTION_RE = re.compile(
    r"no social media|not allowed|no comms|comms not required|don'?t do comms|"
    r"written approval|approval from|approval on content|send them a draft|logo usage|no logo",
    re.I)


def restrictive(text: str) -> bool:
    return bool(RESTRICTION_RE.search(_s(text)))


# A quarter cell often holds several deliverables ("1. Orientation post … 2. Toppers
# story"). Each is its own commitment with its own date, so they become separate rows.
_ITEM_SPLIT = re.compile(r"\n+|(?<=[.\)])\s+(?=\d+[.\)]\s)")


def split_items(cell: str) -> list[str]:
    out = []
    for part in _ITEM_SPLIT.split(_s(cell)):
        part = re.sub(r"^\s*\d+[.\)]\s*", "", part).strip(" -–\t")
        if len(part) > 3 and not nullish(part):
            out.append(part)
    return out


def fy_start_year() -> int:
    """The financial year the sheet plans — 2026 for 'FY 26-27'. Drives quarter dates."""
    m = re.search(r"FY\s*(\d{2})", TAB)
    return 2000 + int(m.group(1)) if m else 2026


# AF India books Apr–Mar, so Q1 = Apr-Jun of the FY's first year and Q4 = Jan-Mar of the
# next. A deliverable with no date of its own is due at the end of its quarter — a real
# deadline someone can move, rather than a blank that never surfaces in a list.
QUARTER_END = {"Q1": (0, "06-30"), "Q2": (0, "09-30"), "Q3": (0, "12-31"), "Q4": (1, "03-31")}


def quarter_due(quarter: str, fy_start: int | None = None) -> str:
    off, md = QUARTER_END.get(quarter, (0, "03-31"))
    return f"{(fy_start or fy_start_year()) + off}-{md}"


def plan_key(grant_id: str, quarter: str, text: str) -> str:
    """Idempotency key for an imported deliverable. Includes a hash of the sheet text, so a
    re-pull updates its own row; if the team REWRITES a deliverable the key changes and it
    arrives as a new row rather than overwriting whatever a human has since scheduled."""
    import hashlib
    h = hashlib.sha1(_norm(text).encode("utf-8")).hexdigest()[:10]
    return f"{grant_id}:{quarter}:{h}"


def _s(v) -> str:
    return str(v or "").strip()


def nullish(v: str) -> bool:
    return _s(v).lower() in NULLISH


def _col(row: dict, prefix: str) -> str:
    """A cell by header PREFIX (headers are multi-line in this sheet)."""
    for k, v in row.items():
        if str(k).strip().startswith(prefix):
            return _s(v)
    return ""


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", _s(s).lower())).strip()


def pull() -> list[dict]:
    """The comms tab as raw rows (donor-named rows only). None → no creds configured."""
    import sheets_pull
    rows = sheets_pull.fetch_tab(SHEET_ID, TAB)
    if rows is None:
        return []
    return [r for r in rows if _col(r, COL["donor"])]


def _index_crm():
    grants = webdb.rows("grants")
    accounts = webdb.rows("accounts")
    contacts = webdb.rows("contacts")
    # A code can appear twice — an archived original and its live successor share a
    # grant_code. Index the LIVE rows first so the sheet's code always
    # resolves to the grant the team is actually working, not the binned one.
    by_code = {}
    for g in sorted(grants, key=lambda x: bool(_s(x.get("archived")))):
        for k in (_s(g.get("grant_id")), _s(g.get("grant_code"))):
            if k:
                by_code.setdefault(k, g)
    acct_by_id = {_s(a.get("account_id")): a for a in accounts}
    acct_by_name = {_norm(a.get("account_name")): a for a in accounts}
    return grants, acct_by_id, acct_by_name, contacts, by_code


def _resolve_grant(row: dict, by_code: dict) -> dict | None:
    code = _s(_col(row, COL["grant_code"])).replace(" ", "")
    code = _cfg("code_alias", {}).get(code, code)
    if not code:
        code = _cfg("code_by_grant_name", {}).get(_norm(_col(row, COL["grant_name"])), "")
    return by_code.get(code)


def _resolve_account(row: dict, grant: dict | None, acct_by_id: dict, acct_by_name: dict) -> dict | None:
    donor = _norm(_col(row, COL["donor"]))
    override = {_norm(k): v for k, v in _cfg("account_by_donor", {}).items()}
    if donor in override:                       # AF USA re-grant → the real funder
        return acct_by_id.get(override[donor])
    if grant and _s(grant.get("account")):
        hit = acct_by_name.get(_norm(grant["account"]))
        if hit:
            return hit
    return acct_by_name.get(donor)


def _resolve_poc(row: dict, account: dict | None, contacts: list[dict], team: set[str]) -> str:
    """contact_id of the donor-side person, or "" (sheet naming one of our own people,
    or a name we can't place). First cell name only — the plan needs one route-through."""
    cell = _col(row, COL["donor_poc"])
    names = [p.strip() for p in re.split(r",|\band\b|/|\n|;", cell) if p.strip() and not nullish(p)]
    if not names:
        return ""
    name = names[0]
    key = _norm(name)
    poc_by_name = _cfg("poc_by_name", {})
    if key in poc_by_name:
        return poc_by_name[key]
    if key in team:                             # our FR owner, not a donor contact
        return ""
    aname = _norm(account.get("account_name")) if account else ""
    same_acct = [c for c in contacts if _norm(c.get("account")) == aname] if aname else []
    exact = [c for c in same_acct if _norm(c.get("full_name")) == key]
    if exact:
        return _s(exact[0]["contact_id"])
    if len(key.split()) == 1:                   # first name only, e.g. "Moira"
        first = [c for c in same_acct if _norm(c.get("full_name")).split(" ")[:1] == [key]]
        if len(first) == 1:
            return _s(first[0]["contact_id"])
    return ""


def _handles(row: dict) -> str:
    """The donor's official handles: the URLs in the SM cell, newline-separated. Prose in
    that cell ("no social media mentions are allowed") is a restriction, not a
    handle — it is picked up as part of the ask instead."""
    urls = re.findall(r"https?://[^\s,;]+", _col(row, COL["handles"]))
    seen, out = set(), []
    for u in urls:
        u = u.rstrip("/,;.")
        if u.lower() not in seen:
            seen.add(u.lower())
            out.append(u)
    return "\n".join(out)


def _ask(row: dict) -> str:
    """The donor's own comms ask: the Comms Collaboration cell, plus any restriction the
    team typed into the handles, notes or quarter cells (those carry the hard rules, and a
    rule must never be lost just because it was written in the wrong column)."""
    parts = []
    sources = [COL["ask"], COL["handles"], COL["notes"]] + list(QUARTER_COL.values())
    for prefix in sources:
        v = _col(row, prefix)
        if nullish(v) or (prefix != COL["ask"] and re.search(r"https?://", v)):
            continue
        if prefix != COL["ask"] and not restrictive(v):
            continue                        # only the ask column carries plain prose
        if v and v not in parts:
            parts.append(v)
    return "\n\n".join(parts).strip()


def build_plan() -> dict:
    """What the import would write, as {account_writes, grant_writes, contact_creates,
    contact_links, skipped}. Pure — reads the sheet + CRM, writes nothing."""
    rows = pull()
    grants, acct_by_id, acct_by_name, contacts, by_code = _index_crm()
    team = {_norm(t.get("name")) for t in webdb.rows("team")}

    acct_acc: dict[str, dict] = {}
    grant_writes: dict[str, dict] = {}
    deliverables: list[dict] = []
    skipped: list[dict] = []
    notes_only: list[dict] = []

    for row in rows:
        donor = _col(row, COL["donor"])
        grant = _resolve_grant(row, by_code)
        account = _resolve_account(row, grant, acct_by_id, acct_by_name)

        # --- grant side: quarterly deliverables + the ask ---
        # The two levels are independent: a donor whose grant is missing or binned still
        # has handles, an engagement level and a comms POC, so only the grant half is
        # skipped here. Every skip is reported — never silently dropped.
        if not grant:
            if _norm(donor) in set(_cfg("notes_as_ask_donors", [])) and account:
                notes_only.append({"account": account, "row": row})
            else:
                skipped.append({"donor": donor, "grant_name": _col(row, COL["grant_name"]),
                                "code": _col(row, COL["grant_code"]), "reason": "no CRM grant"})
        elif _s(grant.get("archived")):
            # Never write a plan onto a binned grant — the board and the account rollup
            # both filter archived rows, so it would vanish without a word.
            skipped.append({"donor": donor, "grant_name": _col(row, COL["grant_name"]),
                            "code": _col(row, COL["grant_code"]),
                            "reason": f"CRM grant {_s(grant.get('grant_id'))} is archived"})
        else:
            gw = {}
            for q, prefix in QUARTER_COL.items():
                v = _col(row, prefix)
                gw[f"comms_{q.lower()}"] = "" if (nullish(v) or restrictive(v)) else v
            gw["comms_ask"] = _ask(row)
            gid = _s(grant["grant_id"])
            if gid in grant_writes:     # two sheet rows on one grant: keep the fuller one
                prev = grant_writes[gid]
                gw = {k: (v or prev.get(k, "")) for k, v in gw.items()}
            grant_writes[gid] = gw

            # Each deliverable also becomes a dated, ownable ROW — that is the working
            # surface (the comms grid); the comms_qN text above is kept as the raw sheet
            # mirror for provenance. Existing keys are left completely alone: once a row
            # exists, the CRM owns its date, owner and status.
            for q in QUARTER_COL:
                for item in split_items(gw[f"comms_{q.lower()}"]):
                    deliverables.append({
                        "plan_key": plan_key(gid, q, item),
                        "grant_id": gid, "quarter": q, "title": item,
                        "account": _s(grant.get("account")),
                        "account_id": _s(account.get("account_id")) if account else "",
                        "due_date": quarter_due(q),
                        "owner": _s(grant.get("fr_poc")),
                    })

        # --- account side: aggregate across the donor's grant rows ---
        if not account:
            skipped.append({"donor": donor, "grant_name": _col(row, COL["grant_name"]),
                            "code": _col(row, COL["grant_code"]), "reason": "no CRM account"})
            continue
        aid = _s(account["account_id"])
        acc = acct_acc.setdefault(aid, {"account": account, "core": "", "engagement": "",
                                        "handles": [], "poc": ""})
        if _s(_col(row, COL["core"])).lower().startswith("y"):
            acc["core"] = "1"
        eng = _s(_col(row, COL["engagement"])).upper()
        if eng in ENGAGEMENT_RANK and ENGAGEMENT_RANK[eng] > ENGAGEMENT_RANK.get(acc["engagement"], 0):
            acc["engagement"] = eng      # strongest wins (a donor H on 3 grants and M on 1 is H)
        elif eng and not acc["engagement"] and eng in ("NA", "TBD"):
            acc["engagement"] = eng
        for h in _handles(row).split("\n"):
            if h and h not in acc["handles"]:
                acc["handles"].append(h)
        if not acc["poc"]:
            acc["poc"] = _resolve_poc(row, account, contacts, team)

    # Account-level rows (no grant): their requirements go on the account's newest grant.
    for item in notes_only:
        aname = _s(item["account"].get("account_name"))
        mine = [g for g in grants if _norm(g.get("account")) == _norm(aname)
                and not _s(g.get("archived"))]
        mine.sort(key=lambda g: (_s(g.get("end_date")), _s(g.get("start_date")),
                                 _s(g.get("grant_id"))), reverse=True)
        if not mine:
            skipped.append({"donor": aname, "grant_name": "", "code": "",
                            "reason": "notes row, no grant on the account"})
            continue
        gid = _s(mine[0]["grant_id"])
        gw = grant_writes.setdefault(gid, {f"comms_{q.lower()}": "" for q in QUARTER_COL})
        gw["comms_ask"] = "\n\n".join(x for x in (gw.get("comms_ask", ""), _ask(item["row"])) if x)

    account_writes = {}
    for aid, acc in acct_acc.items():
        account_writes[aid] = {
            "comms_core_donor": acc["core"],
            "comms_engagement": acc["engagement"],
            "sm_handles": "\n".join(acc["handles"]),
            "comms_poc": acc["poc"],
        }

    # Contact fixes: adopt an existing stub where the email already exists, else create;
    # and attach the contacts that were never linked to their account.
    by_email = {_s(c.get("primary_email")).lower(): c for c in contacts if _s(c.get("primary_email"))}
    by_name_acct = {(_norm(c.get("full_name")), _norm(c.get("account"))): c for c in contacts}
    contact_creates, contact_adopts = [], []
    for want in _cfg("contacts_to_create", []):
        stub = by_email.get(_s(want["primary_email"]).lower()) if _s(want["primary_email"]) else None
        if stub is None and (_norm(want["full_name"]), _norm(want["account"])) in by_name_acct:
            continue                            # already there under the right account
        if stub is None:
            contact_creates.append(want)
            continue
        delta = {}
        if _norm(stub.get("full_name")) != _norm(want["full_name"]):
            delta["full_name"] = want["full_name"]    # stub name was the email local-part
        if not _s(stub.get("account")):
            delta["account"] = want["account"]
        if want.get("linkedin") and not _s(stub.get("linkedin")):
            delta["linkedin"] = want["linkedin"]
        if delta:
            contact_adopts.append({"contact_id": _s(stub["contact_id"]),
                                   "was": _s(stub.get("full_name")), "fields": delta})
    by_id = {_s(c.get("contact_id")): c for c in contacts}
    contact_links = {cid: aname for cid, aname in _cfg("contact_account_fix", {}).items()
                     if cid in by_id and not _s(by_id[cid].get("account"))}

    # Only deliverables whose key the CRM has never seen are new rows; the rest already
    # exist and belong to whoever has been scheduling them since.
    have_keys = {_s(e.get("plan_key")) for e in webdb.rows("comms_engagements") if _s(e.get("plan_key"))}
    new_deliverables = [d for d in deliverables if d["plan_key"] not in have_keys]

    return {"account_writes": account_writes, "grant_writes": grant_writes,
            "contact_creates": contact_creates, "contact_adopts": contact_adopts,
            "contact_links": contact_links, "skipped": skipped, "rows": len(rows),
            "deliverables": new_deliverables, "deliverables_seen": len(deliverables)}


def apply_plan(plan: dict | None = None, user: str = "comms_plan",
               fix_contacts: bool = False) -> dict:
    """Write the plan. Idempotent: absolute SETs of the comms columns on rows that already
    exist. Returns per-table counts of rows actually changed.

    `fix_contacts` is the ONE-OFF repair of the people the sheet names (config
    contacts_to_create / contact_account_fix) — off by default because it is a data fix agreed once with the
    FR team, not part of the recurring pull. When it does run it goes FIRST and the plan is
    recomputed after, because a comms_poc can only point at a contact that exists on the
    right account: the pass that creates a funder's contact is the pass that wants to
    name them that funder's comms POC."""
    webdb.ensure_schema()
    plan = plan or build_plan()
    counts = {"accounts": 0, "grants": 0, "contacts_created": 0, "contacts_adopted": 0,
              "contacts_linked": 0}

    if fix_contacts:
        touched = False
        for cid, aname in plan["contact_links"].items():
            counts["contacts_linked"] += webdb.update_fields("contacts", "contact_id", cid,
                                                            {"account": aname})
            touched = True
        for a in plan["contact_adopts"]:
            counts["contacts_adopted"] += webdb.update_fields("contacts", "contact_id",
                                                              a["contact_id"], a["fields"])
            touched = True
        for c in plan["contact_creates"]:
            webdb.insert("contacts", {"contact_id": webdb.new_id("C"), "full_name": c["full_name"],
                                      "primary_email": c.get("primary_email", ""),
                                      "account": c["account"], "linkedin": c.get("linkedin", ""),
                                      "created_by": user, "created_at": webdb.now_iso()})
            counts["contacts_created"] += 1
            touched = True
        if touched:
            plan = build_plan()

    for aid, fields in plan["account_writes"].items():
        cur = webdb.one("accounts", "account_id", aid) or {}
        delta = {k: v for k, v in fields.items() if _s(cur.get(k)) != _s(v)}
        if delta:
            counts["accounts"] += webdb.update_fields("accounts", "account_id", aid, delta)
    for gid, fields in plan["grant_writes"].items():
        cur = webdb.one("grants", "grant_id", gid) or {}
        delta = {k: v for k, v in fields.items() if _s(cur.get(k)) != _s(v)}
        if delta:
            counts["grants"] += webdb.update_fields("grants", "grant_id", gid, delta)

    now = webdb.now_iso()
    for d in plan["deliverables"]:
        webdb.insert("comms_engagements", {
            "engagement_id": webdb.new_id("CE"), "plan_key": d["plan_key"],
            "account": d["account"], "account_id": d["account_id"], "grant_id": d["grant_id"],
            "quarter": d["quarter"], "title": d["title"], "due_date": d["due_date"],
            "owner": d["owner"], "type": "Post",
            # A sheet deliverable is a commitment we made, not a guess to triage — it lands
            # Confirmed, unlike the AI's Suggested rows.
            "status": "Confirmed", "date_status": "Tentative", "is_opportunity": "1",
            "source": "plan", "event_date": "", "comms_suggestion": "", "link": "", "notes": "",
            "created_by": user, "created_at": now, "updated_at": now})
        counts["deliverables"] = counts.get("deliverables", 0) + 1
    counts.setdefault("deliverables", 0)
    return counts


def account_plan(account_id: str) -> dict:
    """The comms plan for one account, for the account page: the account's own fields plus
    every non-archived grant's deliverables/ask rolled up. Deliverables live on grants, so
    the account view is an aggregation — quarters list which grant each item came from."""
    acct = webdb.one("accounts", "account_id", account_id)
    if not acct:
        return {}
    poc = webdb.one("contacts", "contact_id", _s(acct.get("comms_poc"))) if _s(acct.get("comms_poc")) else None
    quarters: dict[str, list[dict]] = {q: [] for q in QUARTER_COL}
    asks, n = [], 0
    for g in webdb.rows("grants", '"account"=?', (_s(acct.get("account_name")),)):
        if _s(g.get("archived")):
            continue
        has = False
        for q in QUARTER_COL:
            v = _s(g.get(f"comms_{q.lower()}"))
            if v:
                quarters[q].append({"grant_id": _s(g.get("grant_id")),
                                    "grant_name": _s(g.get("grant_name")), "text": v})
                has = True
        ask = _s(g.get("comms_ask"))
        if ask:
            asks.append({"grant_id": _s(g.get("grant_id")),
                         "grant_name": _s(g.get("grant_name")), "text": ask})
            has = True
        n += 1 if has else 0
    return {
        "account_id": account_id,
        "core_donor": _s(acct.get("comms_core_donor")),
        "engagement": _s(acct.get("comms_engagement")),
        "handles": [h for h in _s(acct.get("sm_handles")).split("\n") if h],
        "poc": {"contact_id": _s(poc.get("contact_id")), "full_name": _s(poc.get("full_name")),
                "primary_email": _s(poc.get("primary_email")), "linkedin": _s(poc.get("linkedin"))} if poc else None,
        "quarters": quarters,
        "asks": asks,
        "grants_with_plan": n,
    }


# Grants worth planning comms against. Committed by default: 55 of the 253 live grants on
# prod. Pipeline adds the pipeline bucket (Sent, Renewal due, Final stages) and the worked
# cultivation rungs; the 67 Qualified leads are cold and would drown the grid, so they are
# reachable only by asking for them. Buckets come from grant_funnel, so a status added in the
# Lists admin lands in the right scope without a code change.
_COLD_STATUS = {"qualified lead"}


def _in_scope(status, scope: str, f: dict) -> bool:
    b = grant_funnel.bucket(status, f)
    if b == "committed" or scope == "all":
        return True
    return scope == "pipeline" and (b == "pipeline" or (b == "cultivation" and _s(status).lower() not in _COLD_STATUS))


def getCommsGrid(user, scope: str = "committed") -> dict:
    """The consolidated comms grid: one row per deliverable, PLUS an empty placeholder row for
    every in-scope grant that has none — a blank row is the prompt to plan something, so the
    gap is visible instead of absent. Placeholders aren't stored; the UI turns one into a real
    row on first edit. AI-detected engagements come along too (they carry no grant), tagged by
    source so the grid can park them behind a review tab."""
    _f = grant_funnel.funnel()
    accounts = {_s(a.get("account_name")): a for a in webdb.rows("accounts")}
    acct_by_id = {_s(a.get("account_id")): a for a in webdb.rows("accounts")}
    contacts = {_s(c.get("contact_id")): c for c in webdb.rows("contacts")}
    grants = [g for g in webdb.rows("grants")
              if not _s(g.get("archived")) and _in_scope(g.get("status"), scope, _f)]
    grant_by_id = {_s(g.get("grant_id")): g for g in grants}

    def _acct_bits(a):
        poc = contacts.get(_s((a or {}).get("comms_poc"))) or {}
        return {"core_donor": _s((a or {}).get("comms_core_donor")),
                "engagement": _s((a or {}).get("comms_engagement")),
                "poc_name": _s(poc.get("full_name")),
                "handles": [h for h in _s((a or {}).get("sm_handles")).split("\n") if h]}

    rows, covered = [], set()
    for e in webdb.rows("comms_engagements"):
        if _s(e.get("status")) == "Dismissed":
            continue
        gid = _s(e.get("grant_id"))
        g = grant_by_id.get(gid)
        if gid and not g:
            continue                    # its grant is out of scope (archived / cold)
        a = accounts.get(_s(e.get("account"))) or acct_by_id.get(_s(e.get("account_id")))
        if gid:
            covered.add(gid)
        rows.append({
            "kind": "row", "engagement_id": _s(e.get("engagement_id")),
            "account": _s(e.get("account")) or _s((g or {}).get("account")),
            "account_id": _s(e.get("account_id")) or _s((a or {}).get("account_id")),
            "grant_id": gid, "grant_name": _s((g or {}).get("grant_name")),
            "quarter": _s(e.get("quarter")), "title": _s(e.get("title")),
            "due_date": _s(e.get("due_date")), "event_date": _s(e.get("event_date")),
            "date_status": _s(e.get("date_status")), "type": _s(e.get("type")),
            "status": _s(e.get("status")), "owner": _s(e.get("owner")),
            "link": _s(e.get("link")), "comms_suggestion": _s(e.get("comms_suggestion")),
            "source": _s(e.get("source")), "ask": _s((g or {}).get("comms_ask")),
            "fr_poc": _s((g or {}).get("fr_poc")),
            **_acct_bits(a)})

    for g in grants:
        gid = _s(g.get("grant_id"))
        if gid in covered:
            continue
        a = accounts.get(_s(g.get("account")))
        rows.append({
            "kind": "blank", "engagement_id": "", "account": _s(g.get("account")),
            "account_id": _s((a or {}).get("account_id")), "grant_id": gid,
            "grant_name": _s(g.get("grant_name")), "quarter": "", "title": "",
            "due_date": "", "event_date": "", "date_status": "", "type": "",
            "status": "", "owner": _s(g.get("fr_poc")), "link": "", "comms_suggestion": "",
            "source": "", "ask": _s(g.get("comms_ask")), "fr_poc": _s(g.get("fr_poc")),
            **_acct_bits(a)})

    rows.sort(key=lambda r: (r["account"].lower(), r["grant_name"].lower(),
                             r["quarter"] or "Z", r["due_date"] or "Z"))
    # The owner picker's options ship with the rows: the grid is a list view, so there is no
    # per-record payload to hang them off, and a dropdown built from nothing silently CLEARS
    # the field it was meant to set.
    owners = [{"value": _s(t.get("initials")), "label": _s(t.get("name")) or _s(t.get("initials"))}
              for t in webdb.rows("team")
              if _s(t.get("initials")) and _s(t.get("active")) != "0"]
    owners.sort(key=lambda o: o["label"].lower())
    return {"rows": rows, "owners": owners, "scope": scope,
            "grants": len({r["grant_id"] for r in rows if r["grant_id"]}),
            "planned": len([r for r in rows if r["kind"] == "row" and r["grant_id"]]),
            "blanks": len([r for r in rows if r["kind"] == "blank"])}


def getCommsPlan(user, accountId: str = "") -> dict:
    """RPC. With accountId: that account's rolled-up plan (the account Comms tab). Without:
    the board — one row per grant that carries a comms plan, plus the donors that have
    comms settings but no grant-level deliverables (so a core donor with nothing planned
    this year is visible rather than absent)."""
    if accountId:
        return account_plan(accountId)
    accounts = {_s(a.get("account_name")): a for a in webdb.rows("accounts")}
    contacts = {_s(c.get("contact_id")): c for c in webdb.rows("contacts")}
    rows = []
    seen_accounts = set()
    for g in webdb.rows("grants"):
        if _s(g.get("archived")):
            continue
        a = accounts.get(_s(g.get("account"))) or {}
        qs = {q.lower(): _s(g.get(f"comms_{q.lower()}")) for q in QUARTER_COL}
        ask = _s(g.get("comms_ask"))
        core, eng = _s(a.get("comms_core_donor")), _s(a.get("comms_engagement"))
        if not any(qs.values()) and not ask and not (core or eng):
            continue
        poc = contacts.get(_s(a.get("comms_poc"))) or {}
        seen_accounts.add(_s(a.get("account_id")))
        rows.append({
            "grant_id": _s(g.get("grant_id")), "grant_name": _s(g.get("grant_name")),
            "account_id": _s(a.get("account_id")), "account": _s(g.get("account")),
            "status": _s(g.get("status")), "fr_poc": _s(g.get("fr_poc")),
            "ops_poc": _s(g.get("ops_poc")),
            "core_donor": core, "engagement": eng,
            "poc_name": _s(poc.get("full_name")), "poc_id": _s(poc.get("contact_id")),
            "handles": [h for h in _s(a.get("sm_handles")).split("\n") if h],
            "q1": qs["q1"], "q2": qs["q2"], "q3": qs["q3"], "q4": qs["q4"], "ask": ask,
            "planned": sum(1 for v in qs.values() if v),
        })
    # A donor with settings but no deliverables is a real gap worth showing. A donor whose
    # OTHER grants carry the plan is not — listing their unplanned grants alongside would
    # bury the gap list (41 of 64 rows on the first pass), so those rows are dropped.
    planned_accounts = {r["account_id"] for r in rows if r["planned"] or r["ask"]}
    rows = [r for r in rows
            if r["planned"] or r["ask"] or r["account_id"] not in planned_accounts]
    return {"rows": rows,
            "donors": len({r["account_id"] for r in rows}),
            "engagements": len([r for r in rows if r["planned"]])}


def main(argv: list[str]) -> int:
    apply_it = "--apply" in argv
    fix_contacts = "--fix-contacts" in argv
    plan = build_plan()
    if not plan["rows"]:
        print("comms_plan: no rows (no service-account creds, or the tab is empty)")
        return 1
    print(f"comms_plan: {plan['rows']} sheet rows → "
          f"{len(plan['account_writes'])} accounts, {len(plan['grant_writes'])} grants")
    for aid, f in sorted(plan["account_writes"].items()):
        bits = [f"core={f['comms_core_donor'] or '-'}", f"eng={f['comms_engagement'] or '-'}",
                f"handles={len([h for h in f['sm_handles'].split(chr(10)) if h])}",
                f"poc={f['comms_poc'] or '-'}"]
        print(f"  ACCOUNT {aid:<28} {' '.join(bits)}")
    for gid, f in sorted(plan["grant_writes"].items()):
        qs = ",".join(q for q in ("q1", "q2", "q3", "q4") if f.get(f"comms_{q}"))
        print(f"  GRANT   {gid:<28} quarters=[{qs}] ask={'y' if f.get('comms_ask') else '-'}")
    tag = "" if fix_contacts else "   [skipped — pass --fix-contacts]"
    for c in plan["contact_creates"]:
        print(f"  CREATE CONTACT {c['full_name']} <{c['primary_email'] or 'no email'}> → {c['account']}{tag}")
    for a in plan["contact_adopts"]:
        print(f"  ADOPT CONTACT  {a['contact_id']} (was {a['was']!r}) ← {a['fields']}{tag}")
    for cid, aname in plan["contact_links"].items():
        print(f"  LINK CONTACT   {cid} → {aname}{tag}")
    for s in plan["skipped"]:
        print(f"  SKIP {s['donor']} · {s['grant_name'] or '(no grant name)'} "
              f"· code={s['code'] or '(blank)'} · {s['reason']}")
    if not apply_it:
        print("\ndry run — nothing written. Re-run with --apply to write.")
        return 0
    print("\napplying…")
    print("wrote:", apply_plan(plan, fix_contacts=fix_contacts))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
