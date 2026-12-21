"""The grant-status funnel, in one place: which statuses are Cultivation / Pipeline /
Committed, how likely each is to land, and which Giving-page phase column a grant sits in.

The vocabulary is data. `grant_status` is an admin-managed list (list_admin, Settings →
Lists) and every row carries a `funnel_bucket` + `probability`. The sets below are only the
CODE DEFAULTS: `funnel()` overlays the list on top of them, so a status added in the Lists
admin classifies correctly everywhere with no code change. If the list is unseeded (a bare
test DB) the defaults pass through unchanged.

Every caller that asks "is this grant pipeline / committed?" goes through `bucket()` (or
`grant_phase()` / `phase_column()` built on it) rather than keeping its own copy of the status
strings. Six hand-kept copies is how a new status ("Renewal due", Dec 2026) would otherwise
have counted as pipeline on one page and vanished on the next.

Lives outside server.py (which may only shrink); server.py re-exports the old underscore
names so existing callers keep working.
"""
from __future__ import annotations

import list_admin

# --- code defaults (overlaid by the grant_status list — see funnel()) ---------------------
STAGE_COMMITTED = {"approved", "signed"}
# "Renewal due" = an existing donor whose current grant ends and whose next one we still need
# to initiate. High-probability, so it is pipeline, not cultivation: AF India renewals kept
# 84% of FY25 money into FY26 and 80% of FY26 into FY27.
STAGE_PIPELINE = {"sent", "renewal due", "final stages of approval"}
# Early rungs of the one ask pipe — being worked, not yet a live proposal
# (the internal PIPELINE-MODEL-PLAN doc, "Unified weighted pipeline").
STAGE_CULTIVATION = {"qualified lead", "outreach made", "in conversation", "concept note"}
# Giving's Prospecting stage (Dec 2026): the cultivation statuses before any conversation. The
# browser's _SH_PROSPECT (giving_sheet.js) is the same two.
PROSPECTING = {"qualified lead", "outreach made"}

# Award + legacy labels. Not on the list (nobody picks them any more) but old rows and award
# grants still carry them, so they keep their place in the funnel.
LEGACY_BUCKET = {"submitted": "pipeline", "shortlisted": "pipeline", "proposal": "pipeline",
                 "proposal stage": "pipeline", "awarded": "committed"}

# Any non-rejected grant: the mapped buckets are added by funnel(); these are the extras.
LIVE_GRANT_STATUS = STAGE_PIPELINE | STAGE_COMMITTED | set(LEGACY_BUCKET)

# Default probability that an ask at a given stage lands — the weighted-pipeline forecast
# multiplier (the internal PIPELINE-MODEL-PLAN doc, not in this repo). Stage-default only, no per-grant override.
# Covers the grant ladder, award labels, and individual target-gift statuses.
ASK_STAGE_PROB = {
    "qualified lead": 0.0, "outreach made": 0.0, "in conversation": 0.20,
    "concept note": 0.40, "sent": 0.60, "renewal due": 0.70, "final stages of approval": 0.80,
    "approved": 1.0, "signed": 1.0,      # realised; "closed" = the pre-rename spelling of the next
    "grant complete / ended": 1.0, "closed": 1.0,
    "rejected": 0.0, "deprioritized": 0.0, "on hold": 0.0,
    "submitted": 0.40, "shortlisted": 0.60, "awarded": 1.0, "not selected": 0.0,  # award labels
    "open": 0.0, "asked": 0.60, "given": 1.0, "skipped": 0.0,                      # target gifts
}
_GIFT_OPEN = {"open", "asked"}   # individual target-gift stages that are live asks

# --- Giving page phase columns ------------------------------------------------------------
# getPipeline totals each grant into one column. Proposal (a live ask that's out) = Sent +
# Renewal due + Final stages; Committed (money you can count) = Approved + Signed. Renewal due
# has its own column so next year's renewals are visible apart from fresh asks.
PHASE_COLUMN = {"proposal": "Sent", "proposal stage": "Sent", "sent": "Sent", "submitted": "Sent",
                "renewal due": "Renewal",
                "final stages of approval": "Final", "shortlisted": "Final",
                "approved": "Approved", "awarded": "Approved", "signed": "Signed"}
PIPELINE_COLUMNS = ("Sent", "Renewal", "Final")
COMMITTED_COLUMNS = ("Approved", "Signed")
PHASE_COLUMNS = PIPELINE_COLUMNS + COMMITTED_COLUMNS


def _k(status) -> str:
    return str(status or "").strip().lower()


def funnel() -> dict:
    """Effective funnel maps (committed/pipeline/cultivation/live sets, prob dict, and
    out_labels) = code defaults above overlaid with the admin-managed grant_status list.
    `out_labels` maps a status value → the account chip for a 'bucket=out' status (this is
    how 'Deprioritized' surfaces — data, not code). list_admin caches the DB part."""
    return list_admin.funnel({"committed": STAGE_COMMITTED, "pipeline": STAGE_PIPELINE,
                              "cultivation": STAGE_CULTIVATION, "live": LIVE_GRANT_STATUS,
                              "prob": ASK_STAGE_PROB,
                              # code default for the 'out'-with-chip statuses, so an unseeded
                              # DB still surfaces Deprioritized (superseded by the list once seeded)
                              "out_labels": {"deprioritized": "Deprioritized"}})


def bucket(status, f: dict | None = None) -> str:
    """'committed' / 'pipeline' / 'cultivation' for a status, '' for anything else (out,
    blank, unknown). Award/legacy labels fold in. Pass `f` (a funnel()) in a loop."""
    k = _k(status)
    f = f or funnel()
    for b in ("committed", "pipeline", "cultivation"):
        if k in f[b]:
            return b
    return LEGACY_BUCKET.get(k, "")


def is_committed(status, f: dict | None = None) -> bool:
    """Is this status a committed (won) grant? The one answer to "Approved or Signed?", which
    used to be a hand-kept tuple in compliance, grant_renewals, server and the feeds: a status
    an admin adds to the committed list counts everywhere at once."""
    return bucket(status, f) == "committed"


def grant_phase(status) -> str:
    """'committed' (Approved/Signed), 'proposal' (any pipeline-bucket status — Sent, Renewal
    due, Final stages), or '' (neither). The one place the Giving funnel and the Cost Centres
    funding split agree on what counts."""
    b = bucket(status)
    return "committed" if b == "committed" else ("proposal" if b == "pipeline" else "")


def phase_column(status, f: dict | None = None) -> str:
    """The getPipeline column a grant's amount is totalled in ('' = none of them). A status
    the list maps to pipeline/committed but that has no column of its own (one an admin added)
    lands in the first column of its bucket, so it still counts."""
    col = PHASE_COLUMN.get(_k(status))
    if col:
        return col
    b = bucket(status, f)
    return PIPELINE_COLUMNS[0] if b == "pipeline" else (COMMITTED_COLUMNS[0] if b == "committed" else "")


def ask_probability(stage) -> float:
    """Landing probability (0.0–1.0) for an ask at this stage; unknown → 0. Reads the
    effective map so an admin-set grant_status probability takes effect."""
    return funnel()["prob"].get(_k(stage), 0.0)


def is_open_ask(stage) -> bool:
    """A live ask (any funnel rung, or an open/asked target gift) — floats to the top of an
    account's asks list."""
    return bool(bucket(stage)) or _k(stage) in _GIFT_OPEN


def client_map() -> dict:
    """{bucket: {status: bucket}, prob: {status: p}} for the browser (webBootstrap), so the
    Giving lanes, status pills and the donor page classify with the same map as the server."""
    f = funnel()
    b = dict(LEGACY_BUCKET)
    for name in ("cultivation", "pipeline", "committed"):
        b.update({s: name for s in f[name]})
    return {"bucket": b, "prob": f["prob"]}
