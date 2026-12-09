"""Admin-managed dropdown lists (the internal MASTER-PLAN doc, not in this repo #10).

The CRM's controlled vocabularies live in the `list_options` table so an admin can
add / relabel / reorder them without a code deploy. Each row is one option:

- ``value``  — the STABLE key logic matches on (never changes once created).
- ``label``  — the display string (freely editable).
- ``funnel_bucket`` / ``probability`` / ``out_label`` — used ONLY by the ``grant_status``
  list, so the derived funnel (``_STAGE_*`` / ``_LIVE_GRANT_STATUS`` / ``_ASK_STAGE_PROB``
  in server.py) is data-driven: adding a status FORCES a mapping, and it classifies with
  no code change. ``out_label`` on a ``bucket=out`` status is the account chip to show
  (that is exactly how "Deprioritized" works — data, not code).

Three tiers (``LIST_META[name]["tier"]``):
- ``free``   — add / relabel / reorder / activate freely.
- ``mapped`` — ``grant_status``: addable, but add/edit forces bucket + probability.
- ``system`` — logic-bound (entity, roles, currency, statuses): relabel / reorder /
  activate only; value locked, no add or delete (no safe auto-mapping exists).

server.py owns the code ENUMS + funnel defaults and passes them in; this module never
imports server.py (avoids a cycle). The table is seeded add-only from those defaults on
startup, so code stays the source of truth for the initial value sets.
"""
from __future__ import annotations

import webdb

# Lists surfaced in the admin page, with their tier + human title. Order = display order.
LIST_META: dict[str, dict] = {
    "grant_status":     {"tier": "mapped", "title": "Grant status"},
    "report_type":      {"tier": "free",   "title": "Report type"},
    "donor_file_type":  {"tier": "free",   "title": "Donor file type"},
    "donor_file_subtype": {"tier": "free", "title": "Donor file sub-type"},
    "donor_file_status": {"tier": "free",  "title": "Donor file review status"},
    "grant_type":       {"tier": "free",   "title": "Grant type"},
    "comms_type":       {"tier": "free",   "title": "Comms type"},
    "comms_cadence":    {"tier": "free",   "title": "Comms cadence"},
    "board_role":       {"tier": "free",   "title": "Board role"},
    # Who can be picked as a contact's / account's Board POC: India + US board members and
    # advisors, most of whom are NOT CRM users. Seeded from team members with a board_role
    # (value = their team_id, so existing board_poc data still matches); anyone else is added
    # here by name. Rename = edit the label; retire = hide. Never deleted — records point at it.
    "board_poc":        {"tier": "free",   "title": "Board POC (board members & advisors)"},
    "priority":         {"tier": "free",   "title": "Priority"},
    "likelihood":       {"tier": "free",   "title": "Likelihood"},
    "date_status":      {"tier": "free",   "title": "Date status"},
    "type":             {"tier": "system", "title": "Account type"},
    "entity":           {"tier": "system", "title": "Entity"},
    "currency":         {"tier": "system", "title": "Currency"},
    "team_role":        {"tier": "system", "title": "Team role"},
    "meeting_status":   {"tier": "system", "title": "Meeting status"},
    "task_status":      {"tier": "system", "title": "Task status"},
    "comms_status":     {"tier": "system", "title": "Comms status"},
    "engagement_level": {"tier": "system", "title": "Engagement level"},
    "fc_nfc":           {"tier": "system", "title": "FC / NFC"},
}
FUNNEL_BUCKETS = ("committed", "pipeline", "cultivation", "out")

# Funnel mapping seeded for grant_status: value.lower() -> (bucket, probability 0-100,
# out_label). Mirrors the historical hardcoded _STAGE_*/_ASK_STAGE_PROB + Deprioritized,
# so seeding reproduces today's behaviour exactly.
_GS_SEED: dict[str, tuple] = {
    "qualified lead": ("cultivation", 0, ""),
    "outreach made": ("cultivation", 0, ""),
    "in conversation": ("cultivation", 20, ""),
    "concept note": ("cultivation", 40, ""),
    "renewal due": ("pipeline", 70, ""),     # an existing donor's next grant, still to initiate
    "sent": ("pipeline", 60, ""),
    "final stages of approval": ("pipeline", 80, ""),
    "approved": ("committed", 100, ""),
    "signed": ("committed", 100, ""),
    "grant complete / ended": ("out", 100, ""),  # realised: 100% prob but not a live funnel position
    "closed": ("out", 100, ""),                  # pre-rename spelling of the above
    "rejected": ("out", 0, ""),
    "deprioritized": ("out", 0, "Deprioritized"),
    "on hold": ("out", 0, ""),
}

# Seed values for managed lists that are NOT backed by a code ENUM (server.ENUMS has no
# entry for them). report_type is the standard grant-reporting kinds (#2); frequency is a
# separate axis handled by the reporting form, not a list.
_SEED_EXTRA: dict[str, list] = {
    "report_type": [
        "Program Update Reports",
        "Finance / Utilization Reports",
        "Compliance Reports",
        "Utilization Certificate (Company Certified)",
        "Utilization Certificate (Audited)",
    ],
    # Donor-file classification (the "Type" of a filed Drive document). Free-vocab,
    # pick-or-type — admins relabel/extend in Admin → Lists. Superset of report_type
    # so a filed report can reuse those kinds; broader for non-report docs. Reconciles
    # the reorg's section scheme with #295's managed-list approach.
    "donor_file_type": [
        "Proposal & Budget",
        # Two stages, not three: "Grant Application" was merged into Proposal & Budget on
        # 2026-08-04 — proposing and applying are the same act, and as separate types the model
        # oscillated on 97 files. What remains is what we ASKED FOR against an agreed grant, and
        # what was SIGNED.
        "Request Letters",
        "Agreement / Grant Letter",
        "MoU",
        # Government-side paperwork, kept apart from the donor agreement: an MoU with a state
        # or with Navodaya Vidyalaya Samiti, a school permission letter, a govt circular.
        # Different counterparty, different purpose (permission to operate, not funding).
        "Govt MoU / Permission",
        # Contracts where Avanti BUYS a service — program coordinators, coaching vendors,
        # an evaluation firm. Not a donor grant agreement and not a memorandum.
        "Service Agreement / Contract",
        "Report / Update",
        # An impact assessment is its own thing — a third-party or self-administered evaluation
        # of a programme, with its questionnaires and response sheets. It was landing in
        # Report / Update, Research and Due Diligence depending on which classifier saw it.
        "Impact Assessment",
        "Utilization Certificate",
        "Receipt / 80G / 10BE",
        # Vendor bills / purchase invoices — expense evidence, deliberately SEPARATE from the
        # donor-facing 80G/10BE receipts so finance can find each without the other.
        "Invoice / Bill",
        "Financials",
        "Due Diligence",
        "Meeting Notes",
        "Research",
        # Documents whose SUBJECT is named beneficiaries or the sites we run — student rosters and
        # profiles, school/centre/teacher master lists, and per-scholar evidence (fee challans,
        # admission letters, signed device acknowledgements). The largest unplaceable group in the
        # 2026-08-05 audit: ten near-identical rosters were split across three types, and per-scholar
        # fee documents had landed in "Receipt / 80G / 10BE" — the opposite direction of money.
        "Beneficiary & School Records",
        # Avanti's own programme design and delivery material: handbooks, scholarship SOPs,
        # onboarding and training plans, mentorship design, dashboard guides. It describes HOW the
        # programme runs, carries no ask and reports no period, so it was being forced into
        # Proposal & Budget by sitting beside proposals in Drive.
        "Programme Materials",
        "Photos",
        # The classifier has always emitted this (reorg's "Comms & Logos" section has no
        # SECTION_MAP entry, so it passes through as the type) but it was missing from the
        # vocabulary, so the Type filter offered a value the list didn't know about.
        "Comms & Logos",
        "Other",
    ],
    # Finer document class within a Type (the DONOR-FOLDER-STANDARD bracket items).
    "donor_file_subtype": [
        "80G", "10BE", "Utilization Certificate", "FCRA / FRL", "12A / 80G registration",
        "Audited financials", "PAN", "Bank details", "NDA", "MoU",
        "Grant / sanction letter", "Budget", "Proposal", "Progress / impact report",
        "Photos", "Deck / presentation",
        # Most "due diligence" IS the funder's org-information questionnaire; Due Diligence
        # existed as a Type with nothing to file it under (the AF USA ops lead, 2026-08-10).
        "Organisation information form",
    ],
    # Human review/classification workflow state for a donor file. The two duplicate
    # states are written by donor_file_dupes.mark(): the copies get "Duplicate — delete"
    # (hidden from the Donor Files view unless the "Show duplicates" toggle is on) and the
    # surviving row gets "Keep (canonical)".
    "donor_file_status": [
        "Unreviewed",
        "Reviewed",
        "Reclassify",
        "Not relevant",
        "Duplicate — delete",
        # A superseded REVISION, not a copy: an earlier draft of a document whose final version is
        # filed alongside it. Set by donor_file_versions; the tag carries superseded-by:<file_id>.
        "Deprecated version",
        "Keep (canonical)",
    ],
}

_funnel_cache: dict | None = None   # DB-derived funnel maps; None = rebuild on next read


def _invalidate():
    global _funnel_cache
    _funnel_cache = None


# --- seeding -----------------------------------------------------------------
def seed(enums: dict):
    """Idempotent, ADD-ONLY seed of list_options from the code ENUMS (called at startup).
    Never updates or deletes an existing row — so an admin's label/order/active edits are
    preserved across restarts, and code only ever *introduces* new option values."""
    webdb.ensure_schema()
    have = {(r["list_name"], r["value"]) for r in webdb.rows("list_options")}
    now = webdb.now_iso()
    for name, meta in LIST_META.items():
        tier = meta["tier"]
        is_system = "1" if tier == "system" else ""
        for i, value in enumerate(enums.get(name) or _SEED_EXTRA.get(name) or []):
            if (name, value) in have:
                continue
            bucket = prob = None
            out_label = ""
            if name == "grant_status":
                b, p, ol = _GS_SEED.get(value.lower(), ("cultivation", 0, ""))
                bucket, prob, out_label = b, p, ol
            webdb.insert("list_options", {
                "list_name": name, "value": value, "label": value, "sort_order": i,
                "active": "1", "is_system": is_system, "funnel_bucket": bucket,
                "probability": prob, "out_label": out_label,
                "updated_by": "system", "updated_at": now})
    _seed_board_poc(have, now)
    _invalidate()


def _seed_board_poc(have: set, now: str):
    """ADD-ONLY: every active team member with a board_role becomes a board_poc option
    (value = team_id, label = name). Runs each startup, so marking someone board-eligible on
    the Team page still makes them pickable; a row that already exists (hidden or relabelled
    on the Lists page) is never touched."""
    existing = [r for r in webdb.rows("list_options", "list_name=?", ("board_poc",))]
    order = max([r.get("sort_order") or 0 for r in existing], default=-1) + 1
    for t in sorted(webdb.rows("team"), key=lambda r: r.get("name") or ""):
        tid = (t.get("team_id") or "").strip()
        if not tid or ("board_poc", tid) in have or not (t.get("board_role") or "").strip():
            continue
        if (t.get("active") is not None and t.get("active") != "1") or str(t.get("archived") or "").strip():
            continue
        webdb.insert("list_options", {
            "list_name": "board_poc", "value": tid, "label": (t.get("name") or tid).strip(),
            "sort_order": order, "active": "1", "is_system": "", "funnel_bucket": None,
            "probability": None, "out_label": "", "updated_by": "system", "updated_at": now})
        have.add(("board_poc", tid))
        order += 1


def can_edit(is_admin: bool, member: dict | None) -> bool:
    """Who may manage the Lists page: admins, plus editors in Fundraising (or 'Both').
    Viewers and finance logins stay read-only. Nothing on that page deletes — options are
    relabelled or hidden — so widening it beyond admins risks no data."""
    if is_admin:
        return True
    if not member or (member.get("role") or "editor") not in ("admin", "editor"):
        return False
    return (member.get("department") or "Fundraising") in ("Fundraising", "Both")


# --- reads used by the app ---------------------------------------------------
def options(name: str) -> list[dict]:
    """Active options for a list, sorted, as [{value, label}] — feeds dropdowns."""
    rows = [r for r in webdb.rows("list_options", "list_name=?", (name,))
            if (r.get("active") or "") == "1"]
    rows.sort(key=lambda r: (r.get("sort_order") if r.get("sort_order") is not None else 999,
                             r.get("label") or ""))
    return [{"value": r["value"], "label": r.get("label") or r["value"]} for r in rows]


def values(name: str) -> list[str]:
    """Active option values (validation + a plain list for saveRecord/ENUMS fallback)."""
    return [o["value"] for o in options(name)]


def client_lists() -> dict:
    """All managed lists as {name: [{value,label}]} for the webBootstrap payload, so the
    front-end dropdowns render current labels/order without a hardcoded copy."""
    return {name: options(name) for name in LIST_META}


def funnel(defaults: dict) -> dict:
    """Effective funnel maps = code `defaults` overlaid with the grant_status list rows.
    `defaults` = {committed,pipeline,cultivation,live: set, prob: dict}. Returns those
    keys plus `out_labels` (value.lower() -> account chip label). If no grant_status rows
    exist yet (e.g. a test DB that never seeded), the code defaults pass through unchanged."""
    global _funnel_cache
    if _funnel_cache is None:   # rebuild the DB-derived part once, cache until a list edit
        rows = webdb.rows("list_options", "list_name=? AND active=?", ("grant_status", "1"))
        committed, pipeline, cultivation, out_labels, prob = set(), set(), set(), {}, {}
        for r in rows:
            v = (r.get("value") or "").lower()
            b = (r.get("funnel_bucket") or "").lower()
            p = r.get("probability")
            if p is not None:
                prob[v] = float(p) / 100.0
            if b == "committed":
                committed.add(v)
            elif b == "pipeline":
                pipeline.add(v)
            elif b == "cultivation":
                cultivation.add(v)
            elif b == "out" and (r.get("out_label") or "").strip():
                out_labels[v] = r["out_label"].strip()
        _funnel_cache = {"committed": committed, "pipeline": pipeline, "cultivation": cultivation,
                         "out_labels": out_labels, "prob": prob, "_had_rows": bool(rows)}
    c = _funnel_cache
    if not c["_had_rows"]:      # DB never seeded (e.g. a bare test DB) → code defaults pass through
        return {"committed": set(defaults.get("committed") or set()),
                "pipeline": set(defaults.get("pipeline") or set()),
                "cultivation": set(defaults.get("cultivation") or set()),
                "live": set(defaults.get("live") or set()),
                "prob": dict(defaults.get("prob") or {}),
                "out_labels": dict(defaults.get("out_labels") or {})}
    return {"committed": set(c["committed"]), "pipeline": set(c["pipeline"]),
            "cultivation": set(c["cultivation"]),
            # keep code's award/legacy live labels; the mapped buckets are always live
            "live": (set(defaults.get("live") or set()) | c["committed"] | c["pipeline"] | c["cultivation"]),
            "prob": {**(defaults.get("prob") or {}), **c["prob"]},
            "out_labels": {**(defaults.get("out_labels") or {}), **c["out_labels"]}}


# --- admin CRUD (all gated by the caller / server RPC) -----------------------
def admin_view() -> list[dict]:
    """Every managed list with its tier + all options (incl. inactive) for the admin page."""
    by_list: dict[str, list] = {}
    for r in webdb.rows("list_options"):
        by_list.setdefault(r["list_name"], []).append(r)
    out = []
    for name, meta in LIST_META.items():
        opts = sorted(by_list.get(name, []),
                      key=lambda r: (r.get("sort_order") if r.get("sort_order") is not None else 999,
                                     r.get("label") or ""))
        out.append({"name": name, "title": meta["title"], "tier": meta["tier"],
                    "options": [{"value": r["value"], "label": r.get("label") or r["value"],
                                 "active": (r.get("active") or "") == "1",
                                 "is_system": (r.get("is_system") or "") == "1",
                                 "funnel_bucket": r.get("funnel_bucket") or "",
                                 "probability": r.get("probability"),
                                 "out_label": r.get("out_label") or ""} for r in opts]})
    return out


def _existing(list_name, value):
    for r in webdb.rows("list_options", "list_name=? AND value=?", (list_name, value)):
        return r
    return None


def save_option(user, list_name, value, label="", funnel_bucket="", probability=None,
                out_label="", active="1"):
    """Add or edit one option. Enforces the tier rules:
      - unknown list → error;
      - a NEW value on a `system` list → rejected (can't add to logic-bound lists);
      - `grant_status` add/edit → funnel_bucket (one of FUNNEL_BUCKETS) + probability REQUIRED,
        and out_label required when bucket == 'out' is NOT forced (blank = no chip);
      - `value` is immutable (it's the PK / what logic matches) — editing keeps it, only
        label/bucket/probability/out_label/active change.
    """
    meta = LIST_META.get(list_name)
    if not meta:
        raise ValueError(f"Unknown list {list_name!r}")
    value = (value or "").strip()
    if not value:
        raise ValueError("value is required")
    prev = _existing(list_name, value)
    if prev is None and meta["tier"] == "system":
        raise ValueError(f"{list_name} is a system list — its values are fixed in code; "
                         "you can relabel/reorder/deactivate but not add new ones.")
    row = {"list_name": list_name, "value": value,
           "label": (label or "").strip() or value,
           "active": "1" if str(active) in ("1", "True", "true") else "",
           "is_system": "1" if meta["tier"] == "system" else "",
           "funnel_bucket": "", "probability": None, "out_label": "",
           "updated_by": user, "updated_at": webdb.now_iso()}
    if list_name == "grant_status":
        b = (funnel_bucket or "").strip().lower()
        if b not in FUNNEL_BUCKETS:
            raise ValueError("grant_status needs a funnel bucket "
                             "(committed / pipeline / cultivation / out)")
        try:
            p = int(probability)
        except (TypeError, ValueError):
            raise ValueError("grant_status needs a probability 0–100")
        if not (0 <= p <= 100):
            raise ValueError("probability must be 0–100")
        row.update(funnel_bucket=b, probability=p,
                   out_label=(out_label or "").strip() if b == "out" else "")
    # keep the existing sort_order on edit; append to the end for a new value
    if prev is not None:
        row["sort_order"] = prev.get("sort_order")
    else:
        existing = webdb.rows("list_options", "list_name=?", (list_name,))
        row["sort_order"] = max([r.get("sort_order") or 0 for r in existing], default=-1) + 1
    with webdb._conn() as c:
        cols = list(row)
        ph = ",".join(["?"] * len(cols))
        setc = ",".join(f'"{k}"=excluded."{k}"' for k in cols
                        if k not in ("list_name", "value"))
        c.execute(f'INSERT INTO list_options ({",".join(cols)}) VALUES ({ph}) '
                  f'ON CONFLICT(list_name, value) DO UPDATE SET {setc}',
                  [row[k] for k in cols])
    webdb.log_change("list_options", f"{list_name}:{value}", "save" if prev else "add", user,
                     [{"field": "label", "old": (prev or {}).get("label", ""), "new": row["label"]}])
    _invalidate()
    return {"ok": True, "value": value}


def set_active(user, list_name, value, active=True):
    if not _existing(list_name, value):
        raise ValueError("no such option")
    with webdb._conn() as c:
        c.execute('UPDATE list_options SET active=?, updated_by=?, updated_at=? '
                  'WHERE list_name=? AND value=?',
                  ["1" if active else "", user, webdb.now_iso(), list_name, value])
    _invalidate()
    return {"ok": True, "active": bool(active)}


def reorder(user, list_name, ordered_values):
    """Set sort_order to the given value order."""
    if list_name not in LIST_META:
        raise ValueError(f"Unknown list {list_name!r}")
    now = webdb.now_iso()
    with webdb._conn() as c:
        for i, v in enumerate(ordered_values or []):
            c.execute('UPDATE list_options SET sort_order=?, updated_by=?, updated_at=? '
                      'WHERE list_name=? AND value=?', [i, user, now, list_name, v])
    _invalidate()
    return {"ok": True, "count": len(ordered_values or [])}
