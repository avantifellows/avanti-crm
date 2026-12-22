"""Which grant fields each stage shows, as data: board 4 of the grant page design (Dec 2026).

WHY. The grant page's Details box listed every field at every stage, so a Qualified lead showed
an empty Utilisation rule and a signed grant an empty Submission deadline. Board 4 of the design
canvas sets, per field, what each stage does with it. This module is that table, and the one
place that says which fields a stage needs filled (CORE, read by the FIELDS-STAGE flag), so the
page, the flag and the connector agree.

STAGES are the CRM's funnel buckets (grant_funnel.bucket), so a status an admin adds in
Settings → Lists lands in the right column. The out bucket splits by status: Ended, and Lost
(Rejected and Paused share one column on board 4: every field reads the same for both).

MODES, per field and stage:
  show   shown and edited in place in Details
  view   shown, not edited in place. Only the grant code once won (Change code asks first,
         grant_move.py) and the account's people on a grant that is over (set them on the account)
  move   shown in another box instead (`box`); Details draws it until that box claims it
  hide   not shown, except under "Show all fields"
HIDING IS DISPLAY ONLY. Nothing is cleared: a hidden field keeps its value and edits under "Show all
fields". The page has no Edit form (22 Dec 2026), so a grant's own field that is `view` somewhere
could not be corrected there at all: every one but the code is `show`, `move` or `hide`.

Status is not here: it shows once, in the page header. Board POC is the account's, read-only on
the grant at every stage. AF USA grants are not in the Budget app, so cost centres and the money
terms stay hidden on them at every stage.
"""
from __future__ import annotations

import grant_funnel

STAGES = ("cultivation", "pipeline", "committed", "ended", "lost")
STAGE_LABEL = {"cultivation": "Cultivation", "pipeline": "Pipeline", "committed": "Committed",
               "ended": "Ended", "lost": "Rejected or paused"}
SHOW, VIEW, MOVE, HIDE = "show", "view", "move", "hide"

# The out bucket by status (status_ui.js _STAGE_OUT says the same in the browser; Rejected and
# Paused are one column here).
_ENDED = {"grant complete / ended", "closed", "ended"}

# Fields that exist only on an AF India grant (the Budget app's), hidden on AF USA at every stage.
AF_INDIA_ONLY = ("cost_centre", "grant_flexibility", "line_item_adherence", "utilisation",
                 "surplus_use", "budget_app")


def _modes(c, p, k, e, lost) -> dict:
    return dict(zip(STAGES, (c, p, k, e, lost)))


# key, label, the grant columns it reads, its modes by stage, and for a move the box it goes to.
# `scope` "account" = the account's field, shown on the grant (FR POC edits the account; Board POC
# is read-only here). Order is the order Details draws them in.
FIELDS = [
    {"key": "likelihood", "label": "Likelihood", "cols": ["likelihood"], "group": "Pipeline",
     "modes": _modes(SHOW, SHOW, HIDE, HIDE, HIDE)},
    {"key": "rejection_reason", "label": "Rejection or pass reason", "cols": ["rejection_reason"],
     "group": "Pipeline", "modes": _modes(HIDE, HIDE, HIDE, HIDE, SHOW)},
    {"key": "app_deadline", "label": "Submission deadline", "cols": ["app_deadline"], "group": "Pipeline",
     "modes": _modes(SHOW, HIDE, HIDE, HIDE, HIDE)},
    {"key": "decision_date", "label": "Decision date", "cols": ["decision_date"], "group": "Pipeline",
     "modes": _modes(HIDE, SHOW, HIDE, HIDE, HIDE)},
    {"key": "term", "label": "Term", "cols": ["start_date", "end_date"], "group": "Term and people",
     "modes": _modes(HIDE, SHOW, SHOW, SHOW, HIDE)},
    {"key": "fr_poc", "label": "FR POC", "cols": ["fr_poc"], "group": "Term and people", "scope": "account",
     "modes": _modes(SHOW, SHOW, SHOW, VIEW, VIEW)},
    {"key": "board_poc", "label": "Board POC", "cols": ["board_poc"], "group": "Term and people",
     "scope": "account", "readonly": True, "modes": _modes(SHOW, SHOW, SHOW, VIEW, VIEW)},
    {"key": "ops_poc", "label": "Ops POC", "cols": ["ops_poc"], "group": "Term and people",
     "modes": _modes(HIDE, HIDE, SHOW, SHOW, HIDE)},
    {"key": "comms_cadence", "label": "Meeting cadence", "cols": ["comms_cadence"], "group": "Term and people",
     "box": "meetings", "modes": _modes(HIDE, HIDE, MOVE, HIDE, HIDE)},
    {"key": "grant_code", "label": "Grant code", "cols": ["grant_code"], "group": "Classification",
     "modes": _modes(SHOW, SHOW, VIEW, VIEW, VIEW),
     "why": "The Budget app joins on it: once won, Change code asks first."},
    {"key": "grant_type", "label": "Donor type", "cols": ["grant_type"], "group": "Classification",
     "modes": _modes(SHOW, SHOW, SHOW, SHOW, SHOW)},
    {"key": "fc_nfc", "label": "FC / NFC", "cols": ["fc_nfc"], "group": "Classification",
     "modes": _modes(HIDE, SHOW, SHOW, SHOW, HIDE)},
    {"key": "currency", "label": "Currency", "cols": ["currency"], "group": "Classification",
     "modes": _modes(SHOW, SHOW, SHOW, SHOW, SHOW)},
    {"key": "entity", "label": "Entity", "cols": ["entity"], "group": "Classification",
     "modes": _modes(SHOW, SHOW, SHOW, SHOW, SHOW)},
    {"key": "cost_centre", "label": "Cost centres", "cols": ["cost_centre"], "group": "Money terms",
     "box": "budget", "modes": _modes(HIDE, HIDE, MOVE, SHOW, HIDE)},
    {"key": "grant_flexibility", "label": "Flexibility", "cols": ["grant_flexibility", "flexibility_description"],
     "group": "Money terms", "box": "budget", "modes": _modes(HIDE, HIDE, MOVE, SHOW, HIDE)},
    {"key": "line_item_adherence", "label": "Line-item adherence", "cols": ["line_item_adherence"],
     "group": "Money terms", "box": "budget", "modes": _modes(HIDE, HIDE, MOVE, SHOW, HIDE)},
    {"key": "utilisation", "label": "Utilisation rule", "cols": ["utilisation"], "group": "Money terms",
     "box": "budget", "modes": _modes(HIDE, HIDE, MOVE, SHOW, HIDE)},
    {"key": "surplus_use", "label": "Reserves and surplus", "cols": ["surplus_use"], "group": "Money terms",
     "box": "budget", "modes": _modes(HIDE, HIDE, MOVE, SHOW, HIDE)},
    {"key": "budget_app", "label": "Budget", "cols": [], "group": "Money terms", "box": "budget",
     "modes": _modes(HIDE, HIDE, MOVE, HIDE, HIDE)},
    {"key": "renewal", "label": "Renewal", "cols": ["renews_grant_id", "no_renewal"], "group": "Renewal",
     "modes": _modes(HIDE, SHOW, SHOW, SHOW, HIDE)},
    {"key": "mou_status", "label": "MoU status", "cols": ["mou_status"], "group": "Classification",
     "box": "documents", "modes": _modes(HIDE, HIDE, MOVE, MOVE, HIDE)},
]
BY_KEY = {f["key"]: f for f in FIELDS}

# --- the fields a stage needs filled (FIELDS-STAGE; docs/FLAGS.md decision 1) ---------------
# The recommended core list. Board 4's full Show list fires on every open grant (submission
# deadline and decision date are almost never set), so the flag reads this shorter one.
#   key -> blank test below. "amount_ahead" = any of FY27–FY29; "renews" only at Renewal due;
#   the four money terms only on AF India (AF USA is not in the Budget app).
CORE = {
    "cultivation": ("fr_poc", "grant_type", "currency", "entity"),
    "pipeline": ("term", "fr_poc", "amount_ahead", "renews"),
    "committed": ("term", "fr_poc", "fc_nfc", "cost_centre", "grant_flexibility",
                  "line_item_adherence", "utilisation"),
}
# The boxes that already draw the fields moving to them. Until a box is listed here, Details keeps
# drawing its fields, so nothing disappears before its new home exists. The money terms stay in
# Details (PR 6 did not move them); when the Budget box draws them, add "budget" here.
BOXES_READY = ("meetings", "documents")

CORE_LABEL = {"amount_ahead": "Amount for FY27–FY29", "renews": "The grant it renews"}
AMOUNT_AHEAD_YEARS = (27, 28, 29)


def _s(v) -> str:
    return str(v or "").strip()


def stage_of(status, f: dict | None = None) -> str:
    """'cultivation' | 'pipeline' | 'committed' | 'ended' | 'lost', or '' for a blank status.
    Pass `f` (grant_funnel.funnel()) in a loop."""
    s = _s(status).lower()
    if not s:
        return ""
    b = grant_funnel.bucket(s, f)
    if b:
        return b
    return "ended" if s in _ENDED else "lost"


def mode(key: str, stage: str, entity: str = "") -> str:
    """One field's mode at a stage. A blank stage (no status) shows everything."""
    fd = BY_KEY[key]
    if entity == "AF USA" and key in AF_INDIA_ONLY:
        return HIDE
    if not stage:
        return SHOW
    return fd["modes"][stage]


def _blank(g: dict, key: str, fr_poc: str = "") -> bool:
    if key == "fr_poc":
        return not _s(fr_poc)
    if key == "term":
        return not (_s(g.get("start_date")) and _s(g.get("end_date")))
    if key == "amount_ahead":
        def num(v):
            try:
                return float(_s(v).replace(",", "") or 0)
            except ValueError:
                return 0.0
        return not any(num(g.get(f"fy{y}_amount")) > 0 for y in AMOUNT_AHEAD_YEARS)
    if key == "renews":
        return not _s(g.get("renews_grant_id"))
    return not any(_s(g.get(c)) for c in BY_KEY[key]["cols"])


def core(g: dict, stage: str) -> tuple:
    """The core keys this grant must have filled at its stage."""
    keys = CORE.get(stage, ())
    if "renews" in keys and _s(g.get("status")).lower() != "renewal due":
        keys = tuple(k for k in keys if k != "renews")
    if _s(g.get("entity")) == "AF USA":
        keys = tuple(k for k in keys if k not in AF_INDIA_ONLY)
    return keys


def label(key: str) -> str:
    return CORE_LABEL.get(key) or BY_KEY[key]["label"]


def missing(g: dict, stage: str, fr_poc: str = "") -> list[str]:
    """The core keys blank on this grant at its stage, in CORE's order. `fr_poc` is the
    account's (FR POC lives on the account)."""
    return [k for k in core(g, stage) if _blank(g, k, fr_poc)]


def where(mode_: str, box: str) -> str:
    """The box that draws a field by default: 'details', the box it moved to, or '' (hidden)."""
    if mode_ in (SHOW, VIEW):
        return "details"
    if mode_ == MOVE:
        return box if box in BOXES_READY else "details"
    return ""


def layout(g: dict, *, stage: str | None = None, fr_poc: str = "", board_poc: str = "",
           f: dict | None = None) -> dict:
    """What Details draws for this grant: {stage, stage_label, fields: [...], missing: [...]}.
    Each field: key, label, group, mode, where (see where()), cols, box (for a move), scope,
    readonly, core (a core field at this stage), blank. Every field is listed, hidden ones too, so
    "Show all fields" needs no second call. Hiding is display only: no write path reads this."""
    st = stage_of(g.get("status"), f) if stage is None else stage
    keys = set(core(g, st))
    out = []
    for fd in FIELDS:
        k = fd["key"]
        blank = (not _s(board_poc)) if k == "board_poc" else (
            False if k in ("budget_app", "renewal") else _blank(g, k, fr_poc))
        m = mode(k, st, _s(g.get("entity")))
        out.append({"key": k, "label": fd["label"], "group": fd["group"], "mode": m,
                    "where": where(m, fd.get("box", "")), "cols": list(fd["cols"]), "box": fd.get("box", ""), "scope": fd.get("scope", "grant"),
                    "readonly": bool(fd.get("readonly")), "why": fd.get("why", ""),
                    "core": k in keys, "blank": blank})
    return {"stage": st, "stage_label": STAGE_LABEL.get(st, "Any stage"), "fields": out,
            "missing": [{"key": k, "label": label(k)} for k in missing(g, st, fr_poc)]}
