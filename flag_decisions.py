"""The proposed grant flags' open decisions, in one place, and their switches.

WHY. docs/FLAGS.md proposes nine new flags (PAY-OVERDUE, BUD-LINE-OVER, BUD-UNSPENT, CONTACT-30,
DOC-NEEDED, COMMS-NOPLAN, FIELDS-STAGE, DECISION-PASSED, RENEWAL-ASK-LATE) and asks Akshay eight
questions before they go live (its "Decisions for Akshay", 1–8). PR 7 of the grant page redesign
(Dec 2026) builds every rule now, with FLAGS.md's recommended setting, and registers each one
SWITCHED OFF, so production shows exactly today's flags until he decides. Each threshold or choice
a decision covers is a named constant below, beside the decision it waits on. The rules
themselves live in the flag_rules_*.py files by family; they read these constants.

TURNING A RULE ON is one line: set its entry in SWITCHED_ON to True. Nothing else changes: the
rule is already in flag_engine.all_rules(), its context is built only while it is on (context()
below), and its page box is mapped. A rule in REPLACES switches the rules it replaces off when it
goes on (DOC-NEEDED replaces DOC-MOU and DOC-BUDGET, so a missing MoU is never flagged twice).

A switched-off rule is NOT run by flag_engine.run() / evaluate() (unless a caller hands it the
rule explicitly, as the tests do), so nothing on Giving, the account page, the grant page, the
connector or the digests changes. Its code still resolves through flag_engine.rule(), so a
"Not needed" can be stored against it before it goes on: the Documents box writes every
document's Not needed as DOC-NEEDED, which covers today's DOC-MOU / DOC-BUDGET flags too (ALIASES).
"""
from __future__ import annotations

# --- the switches ---------------------------------------------------------------------------
# code -> on? Every code here is a proposed rule (docs/FLAGS.md "Proposed flags"). A code not
# listed is one of today's rules and is always on. The comment names the decision it waits on.
SWITCHED_ON = {
    "PAY-OVERDUE": False,       # PAY-OVERDUE section: red or amber, its family, and is Ended in?
    "BUD-LINE-OVER": False,     # decision 2: which lines count as over
    "BUD-UNSPENT": False,       # decision 2 (same pull, same review) and decision 8 (colour)
    "CONTACT-30": False,        # decision 6: one contact threshold
    "DOC-NEEDED": False,        # decision 5: Not needed defaults by kind of grant, set first
    "COMMS-NOPLAN": False,      # decision 5: an AF USA default, set first
    "FIELDS-STAGE": False,      # decision 1: the core field list (field_stages.CORE)
    "DECISION-PASSED": False,   # decision 1: the decision date is filled on 2 of 357 grants
    "RENEWAL-ASK-LATE": False,  # decision 4: the renewal window
}

# A rule that, once on, takes over from older ones (they switch off with it on).
REPLACES = {"DOC-NEEDED": ("DOC-MOU", "DOC-BUDGET")}

# A switch-off stored under one code also covers these (flag_suppressions._covers): a document
# marked Not needed is ONE row, code DOC-NEEDED and item = its link column, whichever of the
# document rules is live. Each old code is about one document (ALIAS_ITEM), so the match is per
# document: a DOC-NEEDED row on mou_link covers DOC-MOU, a DOC-MOU row covers DOC-NEEDED's
# mou_link result once that rule is on, and DOC-MOU never covers DOC-BUDGET.
ALIASES = {"DOC-MOU": "DOC-NEEDED", "DOC-BUDGET": "DOC-NEEDED"}
ALIAS_ITEM = {"DOC-MOU": "mou_link", "DOC-BUDGET": "budget_link"}


def is_on(code: str) -> bool:
    """Is this rule run? Today's rules are on unless a proposed rule that replaces them is on."""
    if code in SWITCHED_ON:
        return SWITCHED_ON[code]
    return not any(SWITCHED_ON.get(new) and code in old for new, old in REPLACES.items())


def covers(row_code: str, row_item: str, res_code: str, res_item: str) -> bool:
    """Does a switch-off (row_code, row_item; a blank item = the whole flag) cover a result?"""
    if row_code == res_code or ALIASES.get(res_code) == row_code:
        return not row_item or row_item == res_item          # same rule, or DOC-NEEDED over an old one
    if ALIASES.get(row_code) == res_code:                     # an old document rule over DOC-NEEDED
        return (row_item or ALIAS_ITEM[row_code]) == res_item
    return False


def per_item(row_code: str, row_item: str) -> bool:
    """Is this switch-off about one item (a document, a field)? An old document rule always is."""
    return bool(row_item) or row_code in ALIAS_ITEM


# --- decision 8: one severity scale, or two ---------------------------------------------------
# Each proposed rule's colour as FLAGS.md proposes it. The register's 1–5 score (what a flag
# blocks: 5 money or an obligation lost, 4 money at risk, 3 a compliance gap, 2 a process gap,
# 1 data hygiene) is kept beside it, so a decision that the score SETS the colour (5 and 4 red,
# 3 and 2 amber, 1 info) is one change: SEVERITY = {c: SCORE_COLOUR[s] for c, s in SCORE.items()}.
SEVERITY = {
    "PAY-OVERDUE": "red",       # FLAGS.md: red as proposed; amber "may be fairer" until gift-linking is routine
    "BUD-LINE-OVER": "amber",
    "BUD-UNSPENT": "amber",
    "CONTACT-30": "amber",
    "DOC-NEEDED": "amber",
    "COMMS-NOPLAN": "amber",
    "FIELDS-STAGE": "amber",
    "DECISION-PASSED": "amber",
    "RENEWAL-ASK-LATE": "red",
}
SCORE = {"PAY-OVERDUE": 4, "BUD-LINE-OVER": 4, "BUD-UNSPENT": 4, "CONTACT-30": 2,
         "DOC-NEEDED": 3, "COMMS-NOPLAN": 2, "FIELDS-STAGE": 1, "DECISION-PASSED": 2,
         "RENEWAL-ASK-LATE": 4}
SCORE_COLOUR = {5: "red", 4: "red", 3: "amber", 2: "amber", 1: "info"}

# The family each joins. compliance.health() turns a row red on amber-or-worse flags in two
# different paperwork families; NUDGE_FAMILIES never count toward that, so these rules cannot
# redden a Giving row by themselves (FLAGS.md: "every new flag has to say which family it joins").
FAMILY = {
    "PAY-OVERDUE": "money",
    "BUD-LINE-OVER": "budget",
    "BUD-UNSPENT": "budget",
    "CONTACT-30": "relationship",
    "DOC-NEEDED": "docs",
    "COMMS-NOPLAN": "comms",
    "FIELDS-STAGE": "fields",
    "DECISION-PASSED": "pipeline",
    "RENEWAL-ASK-LATE": "renewal",
}
NUDGE_FAMILIES = frozenset({"concern", "renewal", "relationship", "comms", "fields", "pipeline"})

# --- decision 1: the fields-to-fill core list --------------------------------------------------
# field_stages.CORE owns the list (one table of fields per stage). Board 4's full Show list fires on
# 92/92 Cultivation, 40/40 Pipeline and 81/82 Committed grants; the core list on 51 / 11 / 44.

# --- decision 2: which lines count as over ----------------------------------------------------
# Recommended: the Budget app's own definition, a line over on a grant whose donor holds us to
# line items (line_item_adherence = Yes): 18 grants. False = every grant's lines: 33.
LINE_OVER_ADHERENT_ONLY = True
# BUD-UNSPENT fires when year-end (actuals + projection) is below this % of the funds available on
# a Full utilisation grant: 100 fires on 13, 95 (a 5% margin) on 10.
UNSPENT_BELOW_PCT = 100

# --- decision 3: when FR-unchecked turns amber -------------------------------------------------
# Recommended: info until a date FR agrees to (FLAGS.md suggests 15 Jan 2027), amber from then.
# None keeps today's rule (info, hidden). Set an ISO date to turn it amber from that day.
FR_UNCHECKED_AMBER_FROM: str | None = None
FR_UNCHECKED_AMBER_FROM_RECOMMENDED = "2027-01-15"

# --- decision 4: the renewal window -----------------------------------------------------------
# RENEWAL-ASK-LATE: a renewal ask not sent yet whose renewed grant ends within this many days. FLAGS.md
# proposes 60, red; it also suggests two steps (amber at 90, red at 30): set RENEWAL_ASK_AMBER_DAYS
# to 90 and RENEWAL_ASK_LATE_DAYS to 30 for that. REN-NOTSTARTED's 180-day window is
# grant_renewals.RENEW_WINDOW_DAYS, unchanged here.
RENEWAL_ASK_LATE_DAYS = 60
RENEWAL_ASK_AMBER_DAYS: int | None = None

# --- decision 5: documents and the comms plan, needed by default --------------------------------
# The documents a grant needs unless marked Not needed (DOC-NEEDED). All four: 45 Committed
# grants; MoU and Budget alone (today's two): 39. Admin defaults by kind (AF USA transfers) are
# flag_defaults rows (flag_suppressions.setFlagDefault, code DOC-NEEDED, item = the link column),
# not code: set them before DOC-NEEDED goes on.
DOCS_NEEDED_BY_DEFAULT = ("mou_link", "proposal_link", "budget_link", "reports_link")

# --- decision 6: one contact threshold --------------------------------------------------------
# CONTACT-30: days since the account's last interaction (last_heard.latest: email or WhatsApp from
# them, a note, a meeting held) on a Committed grant. Giving's "Days since" turns amber at 90 today
# (giving_sheet.js); the decision is one number for both.
CONTACT_DAYS = 30

# --- PAY-OVERDUE ------------------------------------------------------------------------------
# The schedule statuses that fire (grant_disbursements.schedule owns the status). "due" = date
# passed, nothing linked covers it. "part" (some linked) is not in FLAGS.md's rule.
PAY_OVERDUE_STATUSES = ("due",)


# --- the context the proposed rules read ------------------------------------------------------

def _enabled(codes) -> set:
    return {c for c in SWITCHED_ON if SWITCHED_ON[c]} if codes is None else set(codes)


def context(codes=None) -> dict:
    """The sources the proposed rules read, built ONCE per request, and only for the rules that
    are on (or the `codes` asked for). A rule whose source is not here reports `unknown`. With
    every rule off this reads nothing and returns {}."""
    want = _enabled(codes)
    out: dict = {}
    if not want:
        return out
    import webdb
    grants = [g for g in webdb.rows("grants") if not str(g.get("archived") or "").strip()]
    if "PAY-OVERDUE" in want:
        out["payouts"] = _payouts(grants)
    if want & {"BUD-LINE-OVER", "BUD-UNSPENT"}:
        out["budget_pull"] = _budget_pull()
    if "BUD-UNSPENT" in want:
        import server       # late: server imports the flag modules
        year = server._CC_FY_YEAR
        out["funds_of"] = lambda g: server._funds_available(g, year)
    if "CONTACT-30" in want:
        out["last_heard"] = _last_heard()
    if "COMMS-NOPLAN" in want:
        out["comms_planned"] = {str(e.get("grant_id") or "").strip()
                                for e in webdb.rows("comms_engagements")
                                if str(e.get("status") or "").strip() != "Dismissed"}
    if "RENEWAL-ASK-LATE" in want:
        import grant_renewals
        # The grant each ask renews, and the renewed set that grant_renewals.renewal_state reads.
        out["renewals"] = {"grants": {g.get("grant_id") or "": g for g in grants},
                           "renewed": grant_renewals.renewed_ids(grants)}
    if "FIELDS-STAGE" in want:
        out["acct_fr_poc"] = {a.get("account_name") or "": a.get("fr_poc") or ""
                              for a in webdb.rows("accounts")}
    return out


def _payouts(grants) -> dict:
    """{grant_id: schedule rows} for every live grant that has a disbursement schedule."""
    import grant_disbursements
    import webdb
    if not webdb.has_table("grant_disbursements"):
        return {}
    have = {str(r.get("grant_id") or "") for r in webdb.rows("grant_disbursements")
            if not str(r.get("archived") or "").strip()}
    return {g["grant_id"]: grant_disbursements.schedule(g["grant_id"])["rows"]
            for g in grants if g.get("grant_id") in have}


def _budget_pull() -> dict | None:
    """{CRM code: {actuals, projection, lines}} from the daily Budget app pull; None before the
    first pull (the rules are then unknown, as the BUD rules are when the app is unreadable)."""
    import budget_utilisation
    snap = budget_utilisation.snapshot()
    if not snap:
        return None
    lines: dict = {}
    for ln in snap.get("lines", []):
        lines.setdefault(ln["grant_code"], []).append(ln)
    out = {}
    for g in snap.get("grants", []):
        code = (g.get("crm_code") or g.get("grant_code") or "").strip().upper()
        if code:
            out[code] = {"actuals": g.get("actuals") or 0, "projection": g.get("projection") or 0,
                         "lines": lines.get(g["grant_code"], [])}
    return out


def _last_heard() -> dict:
    """{account_id: (yyyy-mm-dd, source)}: last_heard.latest, the rule Giving's Days since uses."""
    import last_heard
    import webdb
    accts = webdb.rows("accounts")
    by_name = {a.get("account_name") or "": a.get("account_id") or "" for a in accts}
    ids = set(by_name.values()) - {""}
    c_accts = {}
    for c in webdb.rows("contacts"):
        refs = (r.strip() for r in str(c.get("account") or "").split(","))
        c_accts[c.get("contact_id")] = [by_name.get(r) or r for r in refs if (by_name.get(r) or r) in ids]
    return last_heard.latest(ids, c_accts)
