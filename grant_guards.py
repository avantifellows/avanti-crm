"""Guards for grant codes and grant budgets.

Three things the CRM used to leave to convention, each of which failed in practice:

1. **Every grant carries a human grant code.** `grant_code` is the key the donor
   budget MIS (`budget_lines.grant_code`) and the Budget-app projection join on,
   so a grant left on its auto `GR-xxxxxxxx` id is invisible to every budget
   reconciliation. On 2026-09-04 an audit found 13 live Approved/Signed/Sent
   grants (~Rs 10.5 cr of committed + pipeline money) still on the auto id, all
   matching zero budget lines. Creation now demands a real code.

2. **A code has exactly one live owner.** The old duplicate check lived inside
   `server.setInlineField` and tried to free an archived squatter by resetting
   its code *to its own grant_id*. When the squatter's `grant_id` **was** the
   code — `EXA-COE`, `ACM-COE` — that reset changed nothing, the guard logged
   success, and the duplicate survived. Parking now suffixes (`EXA-COE-OLD`).

3. **A committed grant has a donor budget — flexible ones included.** Approved/Signed
   money with no line items in the BUDGET APP is money nobody has planned how to spend.
   `budget_gap` names it so the grant page can say so. The source moved from the CRM's
   own (now frozen) Consolidated Budgets sheet to `grant_allocations` on 2026-09-16 —
   see `budget_codes`.

   **Flexible grants are NOT exempt** (16 Sep 2026). They used to be, on the
   reasoning that unrestricted money has nothing to allocate in advance. That was not
   safe: five flexible grants carry deliverable-linked indicators in the budget app that
   we report against, so "no budget needed" could leave a reporting commitment with no
   plan behind it. The rule now is that a flexible grant carries a budget like any other
   — it may simply be ONE line, "General Funds", which then carries its DLI. Six of the
   ten committed flexible grants already have exactly that shape (a single `Flexible` /
   `General` / `Flexible use` line); `is_flexible` now only softens the WORDING of the
   gap message, and enforces the tag/field agreement in `flex_tag_conflict`.

The rules are pure functions over row dicts, testable without a database; the small
DB-touching wrappers at the bottom are the only entry points the write paths call, so
create, form-edit, inline-edit and bulk-edit cannot drift on what a legal code or a
budgeted grant is. Kept out of `server.py`, which may only shrink.
"""

import re

from apierrors import UserError

# The auto id `webdb.new_id('GR')` hands a new grant. A code of this shape is a
# placeholder, never a real code.
AUTO_CODE_RE = re.compile(r"^GR-[0-9a-f]{4,}$", re.I)

# Flexibility is the CRM's own assertion about a grant, and it lives on the grant:
# `grants.grant_flexibility`, one of FLEXIBILITY or blank (nobody has said). It is NOT read off `grants.cost_centre`, which names BUDGET-APP cost
# centres — rule 4 of the CRM/budget contract (the internal BUDGET-APP-INTEGRATION doc, not in this repo) keeps
# what a grant is FOR in the CRM, so deciding a CRM-owned property from a budget-owned
# name string is a defect. It is also how one funder's ORG grant passed as flexible for months: the
# grant names 36 centres and carries 6 DLIs, but its tag was written "Flexible".
# It was free text until Dec 2026, and "Not Flexible" / "Non-flexible" were real stored values, so
# "flex" alone isn't enough. The list is fixed here, not in Admin → Lists: a third choice needs a
# decision about which side is_flexible puts it on.
FLEXIBILITY = ["Flexible", "Restricted"]
_FLEX_RE = re.compile(r"flex", re.I)
_NOT_FLEX_RE = re.compile(r"\b(?:not|non)[- ]?\s*flex", re.I)

CODE_REQUIRED_MSG = ("Grant code is required. Pick a short human code the budget MIS can "
                     "join on (e.g. EXF-ORG, ACM-SCH, USA-SAMPLECORP-UNRESTRICTED) — "
                     "not the auto grant id.")


def norm(code) -> str:
    """A code as stored: trimmed, case preserved."""
    return str(code or "").strip()


def key(code) -> str:
    """A code as compared: trimmed and upper-cased (codes are case-insensitive)."""
    return norm(code).upper()


def is_auto(code) -> bool:
    """True for the `GR-…` placeholder the id generator produces."""
    return bool(AUTO_CODE_RE.match(norm(code)))


def is_archived(grant) -> bool:
    """Flag columns are TEXT: only a non-empty string is true (never `0`/`"0"`)."""
    return bool(str(grant.get("archived") or "").strip())


def is_flexible(grant) -> bool:
    """The grant says its own money is unrestricted.

    NOT an exemption from the budget guard since 16 Sep 2026 — a flexible grant budgets
    like any other, it may just do it in one line ("General Funds"). This now decides how
    the gap message is WORDED, and whether a "Flexible — …" cost-centre tag agrees with the
    grant (flex_tag_conflict). Blank is not flexible: an unanswered question is not an
    answer."""
    v = str(grant.get("grant_flexibility") or "")
    return bool(_FLEX_RE.search(v)) and not _NOT_FLEX_RE.search(v)


def tidy_flexibility() -> None:
    """Store "Flexible " and "restricted" as the list spells them. Runs once per database
    (webdb._once), when the field became a dropdown. Spelling only: a blank stays blank, and
    anything that is not one of the two answers is counted and left for a person to read."""
    import webdb
    by_key = {v.lower(): v for v in FLEXIBILITY}
    fixed = left = 0
    for g in webdb.rows("grants"):
        raw = str(g.get("grant_flexibility") or "")
        val = by_key.get(raw.strip().lower(), "")
        if val and val != raw:
            webdb.update_fields("grants", "grant_id", g["grant_id"], {"grant_flexibility": val})
            fixed += 1
        elif raw.strip() and not val:
            left += 1
    if fixed or left:
        print(f"[grant_flexibility] {fixed} respelled, {left} not on the list (left as they are)")


def flex_tag_conflict(grant) -> str:
    """Why this grant's cost-centre tag and its flexibility field contradict each other —
    '' when they agree.

    A tag reading "Flexible — Org Wide" on a grant whose flexibility field says
    "Restricted" made two screens tell two stories (two grants, 15 Sep 2026), and
    now that `is_flexible` reads only the field, the tag would be a lie nothing corrects.
    Blank counts as a conflict too: the tag is claiming flexible money the grant has not
    claimed for itself."""
    if not _FLEX_RE.search(str(grant.get("cost_centre") or "")):
        return ""
    if is_flexible(grant):
        return ""
    got = str(grant.get("grant_flexibility") or "").strip()
    return ("its cost centre is tagged flexible but the grant's own flexibility is "
            + (f"{got!r}" if got else "blank")
            + ". Set Grant flexibility to Flexible if the money really is unrestricted, "
              "or tag the real cost centres it funds.")


def require_code(code) -> str:
    """The stored form of a code that is present and human. Raises otherwise."""
    c = norm(code)
    if not c or is_auto(c):
        raise UserError(CODE_REQUIRED_MSG)
    return c


def live_owner(grants, code, exclude_id=""):
    """The one LIVE grant already holding `code`, or None. Archived grants are
    ignored — a dead duplicate must not block a live grant from taking its code."""
    k = key(code)
    if not k:
        return None
    for g in grants:
        if g.get("grant_id") == exclude_id or is_archived(g):
            continue
        if key(g.get("grant_code")) == k:
            return g
    return None


def assert_unique(grants, code, grant_id=""):
    """Raise if another live grant already owns `code`."""
    clash = live_owner(grants, code, grant_id)
    if clash:
        raise UserError("Grant code %r is already used by %s."
                         % (norm(code), clash.get("grant_name") or clash.get("grant_id")))


def park_plan(grants, code, keep_id=""):
    """[(grant_id, new_code)] freeing `code` from every ARCHIVED grant squatting it.

    A squatter is moved to its own `grant_id` when that differs from the code;
    when it does not — the case the old in-line guard silently no-op'd, because
    the archived grant's id *was* the code — it is suffixed `-OLD`, `-OLD2`, …
    past anything already taken. `keep_id` is the grant that gets to own the code.
    """
    k = key(code)
    if not k:
        return []
    taken = {key(g.get("grant_code")) for g in grants} | {key(g.get("grant_id")) for g in grants}
    plan = []
    for g in grants:
        gid = g.get("grant_id") or ""
        if gid == keep_id or not is_archived(g) or key(g.get("grant_code")) != k:
            continue
        if key(gid) != k:
            new = gid                      # its own id is free by definition
        else:
            new, n = norm(code) + "-OLD", 1
            while key(new) in taken:
                n += 1
                new = "%s-OLD%d" % (norm(code), n)
        taken.add(key(new))
        plan.append((gid, new))
    return plan


# The donor budget is an AF INDIA artifact, whichever side holds it: of 58 live AF USA
# grants exactly one matches a budget line, against 37 of 201 on the India side, and the
# budget app budgets AF India only. Gating AF USA on it would block every US approval
# permanently with no legitimate way out, so the entity is exempt until AF USA is budgeted
# somewhere the CRM reads.
# Written as an EXEMPT list, not "gate only AF India": a `saveRecord` edit is full-record, so a
# partial `values` dict can arrive with entity="" — and an unknown entity must fail SAFE (gated),
# not exempt itself.
_BUDGET_EXEMPT_ENTITIES = ("AF USA",)


def owes_budget(grant, budget_codes, phase) -> bool:
    """Is this grant in scope for the budget rules at all — before asking whether it HAS one.

    Split out of `budget_gap` so a second consumer cannot half-restate the scope. That is not
    hypothetical: `grant_budget_flags` first re-listed three of these four conditions and
    dropped the entity exemption, which made every committed AF USA grant eligible for an
    "Amount Mismatch" against a budget it is explicitly not expected to have.

    `budget_codes` = the set of `key(grant_code)` the budget app holds line items for, or None
    when that can't be read, which disables the rule. `phase` = `server._grant_phase(status)`;
    the committed vocabulary lives there and is not re-derived here.
    """
    if budget_codes is None or is_archived(grant) or phase != "committed":
        return False
    return str(grant.get("entity") or "").strip() not in _BUDGET_EXEMPT_ENTITIES


def budget_gap(grant, budget_codes, phase) -> str:
    """Why this grant should carry a donor budget and doesn't — '' when it's fine."""
    if not owes_budget(grant, budget_codes, phase):
        return ""
    if key(grant.get("grant_code")) in budget_codes:
        return ""
    # Both halves of this sentence moved the same week: the SOURCE is the budget app's
    # line items (the Consolidated Budgets tab is frozen), and FLEXIBLE is the grant's own
    # field (not its cost-centre tag).
    flex = (" It is flexible, so ONE line — \u201cGeneral Funds\u201d — is enough;"
            " unrestricted money still needs something to report against."
            if is_flexible(grant) else "")
    return ("This grant is committed but the Budget app holds no line items against its "
            "code. Budget it in the Budget app." + flex)


# --- money fields ---------------------------------------------------------------------
# `grants.fyNN_amount` / `fyNN_carry` are TEXT columns holding a number. The app reads them
# through `server._num`, which strips commas, so a value typed with Indian grouping looks
# right in the UI and is wrong everywhere else: one grant stored "6,03,66,800" and every SQL
# consumer — the MCP connector, the budget feed, any CSV export — read ₹6. Stored form is
# plain digits; the write paths normalise on the way in so it cannot come back.
# utilised_amount (grant_mou_utilised.py) is the same kind of number and follows the same rule.
_MONEY_FIELD_RE = re.compile(r"^(fy\d{2}_(amount|carry)|utilised_amount)$", re.I)
# Grouping and currency decoration a human types or pastes: commas, spaces (incl. NBSP and
# narrow NBSP), rupee/dollar signs.
_MONEY_STRIP_RE = re.compile(r"[,\s  ₹$]")
_MONEY_OK_RE = re.compile(r"^-?\d*\.?\d*$")


def is_money_field(field) -> bool:
    """True for the grant money columns whose stored form must be plain digits."""
    return bool(_MONEY_FIELD_RE.match(str(field or "")))


def normalise_amount(value):
    """A money string as it must be STORED — plain digits — or None if it is not a number.

    THE one strip rule. The write path and the backfill migration must agree on what
    counts as decoration, and they did not: `_migrate_grant_money_format` stripped commas
    only, so one grant's "₹58,967,875" survived a run that cleaned its comma-only sibling —
    ₹13.7 cr of a funder's FY28-30 left unreadable to SQL. Returning None rather than
    raising lets the migration report-and-skip while `clean_amount` raises."""
    raw = str(value if value is not None else "").strip()
    if not raw:
        return ""
    out = _MONEY_STRIP_RE.sub("", raw)
    if not _MONEY_OK_RE.match(out) or out in ("", "-", ".", "-."):
        return None
    return out


def clean_amount(field, value):
    """A grant money value as it must be STORED. Returns non-money fields untouched.

    Strips grouping and currency decoration so "₹6,03,66,800" stores as 60366800, and
    raises on anything that is not a number once stripped — the value is money, and a
    silent 0 is worse than an error the person who typed it can see."""
    if not is_money_field(field) or value is None:
        return value
    out = normalise_amount(value)
    if out is None:
        raise UserError(f"{field}: {str(value).strip()!r} is not a number. Enter digits only "
                        "(commas and ₹ are fine to type, letters and other symbols are not).")
    return out


# --- code suggestion -----------------------------------------------------------------
# Codes are <DONOR>-<PURPOSE> on AF India (EXF-MUM, ACM-SCH, SMP-ORG) and
# USA-<DONOR>-<PURPOSE> on AF USA (USA-SAMPLECORP-UNRESTRICTED). The donor half is
# whatever the account's existing grants already use — the budget MIS keys on it, so
# a new grant for a known donor must reuse the donor's established prefix, never
# invent a second one (e.g. EXA- vs the MIS's EXF- for Example Foundation).

# Purpose suffixes actually in use, keyed by what shows up in grant names.
_PURPOSE = [
    (("girls in stem", "girls scholarship", "girls"), "GIS"),
    (("scholarship",), "SCH"),
    (("coe", "centre of excellence", "center of excellence"), "COE"),
    (("nodal",), "NOD"),
    (("pmu", "programme management", "program management"), "PMU"),
    (("alumni", "career", "fellowship"), "ALM"),
    (("device", "tablet", "book", "chromebook"), "DEV"),
    (("online", "live class", "boot camp", "bootcamp"), "ONL"),
    (("product", "platform", "tool", "tech"), "PRD"),
    (("research", "evaluation", "rct"), "RES"),
    (("counsel", "guidance"), "CNS"),
    (("flexible", "unrestricted", "org wide", "org-wide", "core"), "ORG"),
]

_STOP = {"the", "and", "for", "of", "a", "an", "to", "in", "&", "foundation", "trust",
         "limited", "ltd", "pvt", "private", "india", "family", "group", "fund",
         "charitable", "company", "technologies", "international"}


def _words(text):
    return [w for w in re.split(r"[^A-Za-z0-9]+", str(text or "")) if w and w.lower() not in _STOP]


def purpose_suffix(grant_name) -> str:
    """3-letter purpose half of a code, from the grant's name."""
    low = " " + str(grant_name or "").lower() + " "
    for keys, suffix in _PURPOSE:
        if any(k in low for k in keys):
            return suffix
    w = _words(grant_name)
    return (w[0][:3].upper() if w else "ORG")


def donor_prefix(grants, account, budget_lines=()) -> str:
    """The donor half of the account's codes: whatever its existing grants use, else
    the budget MIS's own `donor_code` for the donor, else initials of the name."""
    acct = str(account or "").strip()
    seen = {}
    for g in grants:
        if (g.get("account") or "").strip() != acct:
            continue
        head = norm(g.get("grant_code")).split("-")[0].upper()
        if not head or is_auto(g.get("grant_code")):
            continue
        if head == "USA":                                  # AF USA codes are USA-<donor>-…
            parts = norm(g.get("grant_code")).split("-")
            head = ("USA-" + parts[1]).upper() if len(parts) > 2 else head
        seen[head] = seen.get(head, 0) + 1
    if seen:
        return max(seen, key=lambda h: seen[h])
    for r in budget_lines:                                 # the MIS's own donor code
        dc = norm(r.get("donor_code")).upper()
        if dc and _words(r.get("donor_name"))[:1] and _words(acct)[:1] \
                and _words(r.get("donor_name"))[0][:3].lower() == _words(acct)[0][:3].lower():
            return dc
    w = _words(acct)
    if not w:
        return "NEW"
    return (w[0][:3] if len(w) == 1 else "".join(x[0] for x in w[:3])).upper()


def suggest_code(grants, account, grant_name, entity="", budget_lines=()) -> str:
    """A free `<DONOR>-<PURPOSE>` code for a new grant. Never returns a code a live
    grant already holds — a numeric tail is appended until it is free."""
    pre = donor_prefix(grants, account, budget_lines)
    if str(entity or "").strip() == "AF USA" and not pre.startswith("USA-"):
        w = _words(account)
        pre = "USA-" + ("".join(w)[:16].upper() if w else "DONOR")
    base = "%s-%s" % (pre, purpose_suffix(grant_name))
    cand, n = base, 1
    while live_owner(grants, cand) is not None:
        n += 1
        cand = "%s%d" % (base, n)
    return cand


# --- DB-touching wrappers ------------------------------------------------------------
# These live here rather than in server.py (which may only shrink) and are the ONLY
# entry points the write paths use, so create, form-edit, inline-edit and bulk-edit
# cannot drift apart on what a legal code or a budgeted grant is.

import webdb  # noqa: E402  (kept below the pure rules so they stay import-light)


def budget_codes():
    """{key(grant_code)} of every grant the BUDGET APP holds line items for, or None when a
    source cannot be READ. None means "can't tell" and disables the gate: a read fault is an
    environment fault, and failing closed would block every move to Approved for the whole
    team. An ABSENT table is not a fault — `webdb.rows` returns [] — so it reads as "nothing
    is budgeted" and the gate fires, which is the behaviour a fresh environment has always had.

    Read from `grant_allocations` — the budget app's own per-grant line items, refreshed
    nightly from its API. It used to read `budget_lines`, the FR-authored "Consolidated
    Budgets" sheet, which has been frozen since 31 March 2026: gating live approvals on a
    locked spreadsheet meant any grant budgeted after March could never satisfy the rule.
    Measured on prod, 16 Sep: of 56 committed AF-India grants the frozen sheet knows 37 and
    the budget app knows 44. The frozen sheet stays as the FALLBACK, so an environment that
    has not ingested allocations yet (a fresh clone, a local run) still gates on something
    real rather than silently skipping the rule."""
    codes = _codes_from("grant_allocations")
    if codes:
        return codes
    # Nothing in the budget app's allocations (a fresh clone, or the nightly ingest has not
    # run) — fall back to the frozen sheet. NOTE the asymmetry: an allocations table that is
    # readable but EMPTY falls through, while an empty budget_lines returns an empty SET, not
    # None. "Readable but empty" means nothing is budgeted and the gate must fire; only an
    # UNREADABLE source is "can't tell". Collapsing the two would silently switch the gate off
    # for everyone the first time an ingest produced no rows.
    return _codes_from("budget_lines")


def _codes_from(table):
    """{key(grant_code)} in `table`, or None if it can't be read at all."""
    try:
        return {key(r.get("grant_code")) for r in webdb.rows(table) if key(r.get("grant_code"))}
    except Exception as e:                                    # noqa: BLE001 — reported, not swallowed
        print("[grant_guards] %s unreadable (%r)" % (table, e))
        return None


def apply_code(grants, grant_id, code, user) -> str:
    """Validate a code and return the value to store: present, human, and the only LIVE
    owner. Parks any archived duplicate. `grants` is passed in so the caller controls the
    read (server uses its overlay-aware `_rows`)."""
    c = require_code(code)
    assert_unique(grants, c, grant_id)
    for gid, parked in park_plan(grants, c, grant_id):
        webdb.update_fields("grants", "grant_id", gid, {"grant_code": parked})
        webdb.log("grants", str(gid), "code-parked",
                  "grant_code parked→%s (archived dup of live %s)" % (parked, c), user)
    return c


# There is deliberately NO gate on moving a grant into the committed phase any more. It used to
# refuse Approved/Signed until the Budget app held line items for the grant's code; since
# 2026-09-29: a grant can be approved first and budgeted after — the approval is a fact about
# the donor, the line items are finance's follow-up. The gap is surfaced instead, and keeps
# being surfaced until the line items land: `budget_gap` → the red "No budget" flag
# (grant_budget_flags / compliance) on the Giving, account and grant pages.


def assert_no_flex_conflict(grant):
    """Refuse a write that would leave a grant claiming flexible money on its cost-centre
    tag and denying it on its own flexibility field. `grant` is the row AS IT WOULD BE
    after the write (old row merged with the new values), not the row as stored."""
    conflict = flex_tag_conflict(grant)
    if conflict:
        raise UserError("%s: %s" % (norm(grant.get("grant_code")) or grant.get("grant_id")
                                    or "This grant", conflict))


CURRENCY_MSG = ("{who}: an AF USA grant is booked in USD — enter its amounts in dollars and set "
                "Currency to USD. AF USA totals are dollar totals, so a rupee figure there is read "
                "as dollars (Rs 43.2L shows as $4.3M).")


def currency_conflict(grant) -> bool:
    """An AF USA grant carrying a non-USD currency.

    Every AF USA figure in the CRM (Giving, the account and dashboard totals, the CY columns)
    is summed and shown as dollars, and AF USA's books (QBO) are in dollars. One grant was entered
    as Rs 43,23,000 with currency INR on an AF USA grant (Nov 2026) — a $50k gift that read as
    $4.3M wherever the currency was not carried. Refused rather than converted: the signed
    dollar amount is the fact, and converting rupees back at a coarse rate would not reproduce it.
    Blank currency is not a conflict (it defaults to USD everywhere it is read)."""
    ent = str(grant.get("entity") or "").strip()
    cur = str(grant.get("currency") or "").strip().upper()
    return ent == "AF USA" and bool(cur) and cur != "USD"


def assert_currency_matches_entity(grant):
    """Refuse a write that would leave an AF USA grant in a currency other than USD. `grant`
    is the row AS IT WOULD BE after the write, as in assert_no_flex_conflict."""
    if currency_conflict(grant):
        raise UserError(CURRENCY_MSG.format(
            who=norm(grant.get("grant_code")) or grant.get("grant_id") or "This grant"))


def assert_grant_rules(grant):
    """Every row-level rule a grant write must pass, run on the row AS IT WOULD BE after the
    write. The one call the write paths make (form create/edit, inline edit, the connector, the
    doc writer), so they cannot drift on which rules apply."""
    assert_no_flex_conflict(grant)
    assert_currency_matches_entity(grant)


def suggestGrantCode(user, account, grantName="", entity=""):
    """RPC: a free <DONOR>-<PURPOSE> code for a grant about to be created, reusing whatever
    donor prefix the account's existing grants (and the budget MIS) already use. The create
    forms prefill this; the human may overwrite it, but not blank it."""
    return {"code": suggest_code(webdb.rows("grants"), account, grantName, entity,
                                 webdb.rows("budget_lines"))}
