"""Centralised taxonomy + classification rules for the CRM.

Anything that was previously duplicated in multiple files (server.py,
chase_clue.py, donations_ingest.py, importers) lives here. One source of
truth so future tagging rules can't drift between modules.

Rules consolidated from one-off cleanup scripts that previously fixed bad
tagging in-place. Those scripts are gone; their lessons-learned live here.
"""
from __future__ import annotations

import os


def secret_path(name: str) -> str:
    """Resolve a local credential/secret FILE (service_account.json, .env, credentials.json,
    credentials.json, …). Defaults to the bare name — i.e. the current working directory,
    unchanged behaviour. Set ``AVANTI_SECRETS_DIR`` (e.g. ``~/.config/avanti-crm``, chmod 700) to
    keep live secrets out of the repo/synced tree.

    NOTE: **prod** resolves its secrets from Secret Manager (``vm_secrets``) + the GCE-metadata
    service account, NOT these files — this governs only the local-file fallbacks, so with the env
    unset the behaviour is identical to before.
    """
    d = os.environ.get("AVANTI_SECRETS_DIR")
    return os.path.join(os.path.expanduser(d), name) if d else name


# ---------------------------------------------------------------------
# Contact "kind" — a derived classification of a contact by provenance + signal,
# used for filtering (Contacts view) AND for scoping who is a "real" contact
# worth pushing to Mailchimp (everything except 'imported'). One rule, two callers.
# Priority: staff > donor > event > correspondent > imported.
#   correspondent = email-derived / has any interaction — a REAL contact (being
#     discovered from an email thread IS a signal; we corresponded).
#   imported = a raw bulk load (donation-platform / CSV import) with NO donation,
#     event, or interaction — the only genuinely zero-signal bucket to exclude.
# ---------------------------------------------------------------------
CONTACT_KINDS: list[str] = ["staff", "donor", "event", "correspondent", "imported"]

# created_by values that mark a RAW bulk load (not an email-discovered contact).
# A contact from one of these with no other signal is 'imported'; anything with a
# donation/event/interaction outranks it. Email-pipeline inserts ('system'/'') and
# manual adds (a person's email) are NOT here — they count as correspondents.
RAW_IMPORT_SOURCES: set = {
    "import", "cleanup", "crowdrise", "benevity", "benevity-promote",
    "paypal-tagging", "razorpay", "chase", "stripe", "bonterra", "givefreely",
}


def is_raw_import(created_by: str | None) -> bool:
    cb = (created_by or "").strip().lower()
    return cb in RAW_IMPORT_SOURCES or cb.startswith("google")


def contact_kind(*, is_staff: bool, is_donor: bool, attended_event: bool,
                 has_interaction: bool, raw_import: bool) -> str:
    """Classify a contact (see CONTACT_KINDS). `has_interaction` = any real signal
    (an account, org, title, LinkedIn, owner, a recorded last-contact, or a nonzero
    engagement score). Email/unknown-provenance contacts with no signal still count
    as 'correspondent' — only a raw bulk import with nothing else is 'imported'."""
    if is_staff:
        return "staff"
    if is_donor:
        return "donor"
    if attended_event:
        return "event"
    if has_interaction:
        return "correspondent"
    if raw_import:
        return "imported"
    return "correspondent"


# ---------------------------------------------------------------------
# Money not yet in the bank, by `donations.source` prefix: a synthetic undeposited-check row
# (virtual_office) or a Stripe bank transfer still clearing (stripe_api_import). Out of giving
# totals and receipts (server._is_pending_gift), and NEVER a reconcile child: the real gift is
# the bank deposit itself, so pairing one under that deposit flips the deposit to Bank-Deposit,
# wipes its donor tag and hides it from the cheque matcher (the $50K CAF/DAFgiving360 cheque,
# Oct 2026).
PENDING_SOURCES: tuple[str, ...] = ("vo-pending", "stripe_api-pending")


def deposit_tolerance(amount: float) -> float:
    """How far a deposit may sit from its gifts and still add up: the larger of $50 and 5%.
    Bank Recon's "Doesn't add up" status (server.getReconciliation) and the automatic fee
    adjustment (webdb.auto_fee_adjustments) share it, so a gap the adjustment is allowed to
    close is exactly one the page would call fine. A bigger gap is a mislink or a missing gift,
    not a fee: it stays visible instead of being booked as one."""
    return max(50.0, abs(float(amount or 0)) * 0.05)


# ---------------------------------------------------------------------
# Bank-deposit aggregator keywords (Chase / BoA descriptors that mean
# "this is a platform payout, expect children from a CSV/API to attach").
# Matched as substrings on lowercased bank_ref / donor_name / account_name.
# ---------------------------------------------------------------------
BANK_DEPOSIT_KEYWORDS: list[str] = [
    "benevity", "razorpay", "fidelity", "fidelity investm",
    "paypal", "indiegogo", "americares",
    "american online giving foundation", "amer online giv", "aogf",
    "crowdrise", "network for good", "bonterra", "bonterratech",
    "cybergrants", "charities aid foundation", "caf america",
    "merlin giving", "merlin-givefreely",
    "our change foundation", "ourchangefoundat",
    "stripe",
    "chariot",       # transfers out of the Chariot Deposit Account (chariot_api_import)
]


# ---------------------------------------------------------------------
# Generic bank descriptors that should NEVER be aliased to a specific
# donor. Aliasing `Remote Online Deposit` → one individual donor would
# wrongly attribute every future check deposit to that one donor.
# Discovered the hard way: had to clean up 30+ wrong tags in oneoff
# scripts. Now centralised here as the alias-creation blocklist used by
# server.mapDonation and chase_clue.
#
# Includes BANK_DEPOSIT_KEYWORDS plus a few extra raw-descriptor strings
# that Chase / BoA use for direct deposits (Wire, ACH, etc).
# ---------------------------------------------------------------------
GENERIC_DESCRIPTORS: set[str] = set(BANK_DEPOSIT_KEYWORDS) | {
    "remote online deposit", "fidelity grant", "fidelity investm",
    "wire", "ach credit", "domestic online wire",
    "bus mobile deposit", "amer online giv1 edi paymnt",
    "telephone transfer", "deposit", "counter credit",
}


def is_generic_descriptor(text: str) -> bool:
    """True if `text` (lowercased) contains any generic descriptor.
    Use as guard before creating donation_aliases or auto-tagging."""
    if not text:
        return False
    low = text.lower()
    return any(g in low for g in GENERIC_DESCRIPTORS)


# ---------------------------------------------------------------------
# Noise tag taxonomy.
#
#   NOISE_TAG_SET     — tags that are "real classification" but not a
#                       donor donation (refunds, internal moves, fees,
#                       passthrough). Excluded from donor lifetime totals.
#   NON_DONATION_TAGS — NOISE_TAG_SET plus Bank-Deposit (the lump Chase
#                       row whose children carry the actual attribution).
#                       Excluded from donor donation listings.
#                       Also Corpus: the principal of an endowment. It has a
#                       donor, but it is kept, not spent, so it is in no
#                       giving total (corpus.py owns what it means).
#   NOT_A_DONOR_TAGS  — the tags that say nothing about who gave: all of the
#                       above but Corpus, whose giver is a donor.
#   NO_DONOR_TAGS     — same as NOISE_TAG_SET; tagging UI lets these
#                       through without forcing an account selection
#                       (Reimbursements don't need a donor).
# ---------------------------------------------------------------------
NOISE_TAG_SET: set[str] = {
    "Reimbursement", "Reconciliation", "Revenue",
    "Udhyam-Pass-Through", "Platform-Payout",
    "Not a donation",   # catch-all: bank noise (e.g. a $0 Gusto ACCTVERIFY) — set via the status dropdown
    # Money OUT of the bank: outbound wires, payroll, vendor payments (negative `amount`).
    # Captured from the Stripe FC feed so an outbound grant is visible instead of silently
    # dropped — the AF USA → AF India transfers went 10 months unrecorded because the feed
    # discarded every debit. It MUST live in this deny-list: the giving filter is a deny-list,
    # so a tag absent from here counts as a donation, and a negative one would quietly
    # SUBTRACT from every total.
    "Bank-Debit",
}

# The Avanti Fellows India beneficiary account, as it appears in a Chase wire memo
# ("BEN:/40073046486 AVANTI FELLOWS"). This — NOT the name — identifies an affiliate
# transfer: AF USA is the ORIGINATOR on every outbound wire, so "AVANTI FELLOWS USA"
# also appears in wires to Breakthrough Trust and Udhyam. Matching on the name would
# book a third-party regrant as affiliate income.
AFUSA_INDIA_BEN_ACCT = "40073046486"

CORPUS_TAG = "Corpus"

NOT_A_DONOR_TAGS: set[str] = NOISE_TAG_SET | {"Bank-Deposit"}

NON_DONATION_TAGS: set[str] = NOT_A_DONOR_TAGS | {CORPUS_TAG}

NO_DONOR_TAGS: set[str] = NOISE_TAG_SET  # alias for clarity in tag UI


# ---------------------------------------------------------------------
# Post-classify rules: when a Chase/BoA bank_ref / donor_name / account_name
# contains one of these substrings, retag the row to the corresponding
# noise tag. Lets the reconciler skip noise rows when computing delta.
#
# Examples (current):
#   "youtube" in bank_ref          → Revenue
#   "udhyam" in account_name       → Udhyam-Pass-Through
#   "opening balance" in donor     → Reconciliation
#   "schwab foundation" in bank    → Reimbursement
# ---------------------------------------------------------------------
POST_CLASSIFY_RULES: dict[str, list[str]] = {
    "Platform-Payout": [
        "crowdrise", "benevity", "network for good",
        "american online giving foundation", "bonterratech",
        "schwab charitable", "benevity fund", "ebay",
        "india philanthropy", "counter credit", "indiegogo",
    ],
    "Revenue": ["youtube"],
    "Udhyam-Pass-Through": ["udhyam"],
    "Reconciliation": [
        "opening balance", "individal donor / contact", "to reconcile",
    ],
    "Reimbursement": ["schwab foundation"],
}


# ---------------------------------------------------------------------
# Platforms whose donations carry per-row fees (Stripe Sigma, Razorpay
# platform fee + tax). For these, the reconciler sums `net_amount` rather
# than `amount` when comparing children to the bank deposit, so platform
# fees don't show up as partial-reconciliation deltas.
# ---------------------------------------------------------------------
FEE_PLATFORMS: set[str] = {"Stripe", "Razorpay", "Chariot"}


# ---------------------------------------------------------------------
# Bank-statement coverage windows. Used by status logic to flag rows that
# have no bank statement to reconcile against (pre-2013 — before BoA
# ingest starts; 2017-03 to 2021-04 — gap between BoA wind-down and
# Chase/FRB opening).
# ---------------------------------------------------------------------
PRE_BANK_DATE = "2013-01-01"
BANK_GAP_START = "2017-03-01"
BANK_GAP_END = "2021-05-01"


# Grant fields the Giving page carries onto every row so it can column, filter and
# sort on them client-side (no second fetch). Flat and unrenamed, so a filter maps
# 1:1 to the grant field. fr_poc / grant_type / fc_nfc / status / amount are set
# explicitly by getPipeline (each needs a fallback or a rename), so not repeated here.
GIVING_GRANT_FIELDS = ("ops_poc", "cost_centre", "currency", "likelihood", "period",
                       "grant_flexibility", "surplus_use", "review_status", "reporting_frequency",
                       "comms_cadence", "grant_code", "start_date", "end_date",
                       "app_deadline", "decision_date",
                       # Giving flags a committed grant with no agreement / no budget on
                       # file, so the doc links come down with the row. `mou_link` is set
                       # explicitly on the row (getPipeline); this is the other half.
                       "budget_link",
                       # MoU status filter + the editable Utilised fields (grant_mou_utilised; the row's % is budget_utilisation.utilised)
                       "mou_status", "utilised_amount", "utilised_as_of",
                       # The Renewals lane holds an ask that renews an earlier grant until it is won
                       # (giving_stages; giving_sheet.js _shLane).
                       "renews_grant_id")


# Grant statuses that mean the grant is no longer live: they said no, or it ran its course.
# "closed" is the pre-rename spelling of "Grant Complete / Ended" — rows written before the
# 2026-08 rename, and any older export, still carry it, so both are recognised. Lowercase.
DEAD_GRANT_STATUS = {"rejected", "closed", "grant complete / ended"}

# Canonical value for a grant that has run its course. The seed/FIXES migrations write this
# one, so a startup can't revert a renamed row to the old spelling.
GRANT_STATUS_ENDED = "Grant Complete / Ended"

# How strong an event_attendance status is, strongest first. The event page lists guests in
# this order, and where one person has two rows for an event (a merge, or two loads of the
# same guest list) the strongest is the one kept. A declined is an answer, so it outranks a
# bare invite. Anything else ranks after `invited`.
ATTENDANCE_RANK = {"attended": 0, "rsvped": 1, "declined": 2, "invited": 3}
