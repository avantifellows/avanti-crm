"""The flag engine: one registry of grant flag rules, each reporting fired, clear or unknown.

WHY. Until Dec 2026 the flags came out of `compliance.flags()` and `grant_budget_flags.flags()`,
which returned only the flags that fire. Nothing could tell "checked and clear" from "not
checked" (the Budget app unreadable, a source missing from the context), and the redesigned
grant page, switch-offs with notes and flag-linked tasks all need that difference: a task must
not close because its rule stopped being worked out (docs/FLAGS.md, "Flags and tasks are
separate"). This module is that registry. It adds no rule of its own: the rules moved here
unchanged from compliance.py and grant_budget_flags.py, and those two modules are now thin
adapters over it that return today's shape (fired flags only).

THE PARTS.
  Rule        one flag code: family, the grant-page box it belongs to, the funnel buckets it
              applies to (`stages`, from grant_funnel.bucket), its default severity, whether a
              person may switch it off, and `check(grant, ctx)`.
  check()     returns one outcome or a list of them, made with fired() / clear() / unknown().
              A rule that can fire on several items (one per overdue report) returns a list.
  run()       one grant through a set of rules. A rule whose stages do not include the grant's
              bucket produces NO result at all: it does not apply, which is neither clear nor
              unknown.
  evaluate()  every rule over a list of grants, with the context built once (Giving checks
              every grant at once, so nothing in a rule may read the database).
  suppress    (PR 3) a context may carry flag_suppressions.snapshot() as `suppress`; run() then
              marks each result a Don't flag / Not needed covers with `switched_off`. The result
              stays in the list, but is_open() is False for it, so fired_only() and counts()
              skip it and the health rating and Issues counts drop it together.
  counts()    the Issues rule (three counts), ported from the browser's `_issueBuckets`, which
              the cleanup PR (Dec 2026) deleted. Giving gets each grant's counted flags from
              issue_items() and only counts distinct keys, so it never re-derives the rule.

THE GATE. A rule applies when `grant_funnel.bucket(status)` is in its stages. Before this, the
gate was a hand-kept ("Approved", "Signed") pair, so a committed status an admin added in
Settings → Lists, or the legacy "Awarded", got no flags at all.

A RESULT is a plain dict (so it serialises as-is):
  code, state ('fired' | 'clear' | 'unknown'), family, box, severity, rank, label, detail,
  item, order, seq, and for fired budget results `data` (the old grant_budget_flags dict);
  an unknown result carries `reason`.
`order` and `seq` reproduce the order today's list was built in (reporting rows in row order,
then concern, documents, renewal, budget, FR's check), before the stable sort by severity.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import grant_funnel

FIRED, CLEAR, UNKNOWN = "fired", "clear", "unknown"

# Severity order shared by every consumer (compliance.SEV_RANK is this dict).
SEV_RANK = {"red": 3, "amber": 2, "info": 1}

# The funnel buckets (grant_funnel.bucket). Ended, Rejected and Paused all map to "" (out).
COMMITTED = frozenset({"committed"})


@dataclass(frozen=True)
class Rule:
    code: str                 # the id in docs/FLAGS.md, e.g. "REP-OVERDUE"
    family: str               # the family health() and the Issues buckets read
    box: str                  # the grant-page box it belongs to
    stages: frozenset         # grant_funnel buckets it applies to
    severity: str             # default severity; a fired outcome may override it (CONCERN)
    suppressible: bool        # may a person switch it off (with a note), from PR 3
    check: Callable           # (grant, ctx) -> outcome | [outcome]
    order: int                # position in today's list before the severity sort
    title: str = ""           # what it means, in a line


# --- outcomes, as a rule's check() returns them -------------------------------------------

def fired(label: str, detail: str, *, item: str = "", severity: str | None = None,
          seq: int = 0, data: dict | None = None) -> dict:
    o = {"state": FIRED, "label": label, "detail": detail, "item": item, "seq": seq}
    if severity:
        o["severity"] = severity
    if data is not None:
        o["data"] = data
    return o


def clear(item: str = "") -> dict:
    return {"state": CLEAR, "item": item}


def unknown(reason: str) -> dict:
    """The rule could not be checked: a source it needs is missing or unreadable."""
    return {"state": UNKNOWN, "reason": reason}


# --- the registry ---------------------------------------------------------------------------

_ALL: list[Rule] | None = None


def all_rules() -> list[Rule]:
    """Every rule, switched on or not, in list order. Built on first use: the rule modules import
    this one. The proposed rules (docs/FLAGS.md) are here from PR 7, switched off until Akshay's
    decisions (flag_decisions.SWITCHED_ON)."""
    global _ALL
    if _ALL is None:
        import flag_rules_delivery
        import flag_rules_docs
        import flag_rules_money
        import flag_rules_stage
        rules = (flag_rules_delivery.RULES + flag_rules_stage.RULES + flag_rules_docs.RULES
                 + flag_rules_money.RULES)
        codes = [r.code for r in rules]
        dupes = {c for c in codes if codes.count(c) > 1}
        if dupes:
            raise RuntimeError(f"flag codes registered twice: {sorted(dupes)}")
        for r in rules:
            if r.severity not in SEV_RANK:
                raise RuntimeError(f"{r.code}: unknown severity {r.severity!r}")
        _ALL = sorted(rules, key=lambda r: r.order)
    return _ALL


def registry() -> list[Rule]:
    """The rules that run: every rule whose switch is on (flag_decisions.is_on). Today's rules
    are on; the proposed ones are off until decided, so production shows exactly today's flags."""
    import flag_decisions
    return [r for r in all_rules() if flag_decisions.is_on(r.code)]


def rule(code: str) -> Rule:
    """Any registered rule, on or off: a switch-off can be stored against a rule before it runs."""
    for r in all_rules():
        if r.code == code:
            return r
    raise KeyError(f"no flag rule {code!r}")


# --- running rules --------------------------------------------------------------------------

def bucket_of(g: dict, ctx: dict) -> str:
    """The grant's funnel bucket, with the funnel the context carries (one read per request)."""
    return grant_funnel.bucket(g.get("status"), ctx.get("funnel"))


def phase_of(status, ctx: dict) -> str:
    """server._grant_phase's answer ('committed' / 'proposal' / ''), from the context's funnel.
    A context may carry its own `phase_of` (the grant_budget_flags adapter passes the phase
    its caller already worked out)."""
    fn = ctx.get("phase_of")
    if fn:
        return fn(status)
    b = grant_funnel.bucket(status, ctx.get("funnel"))
    return "committed" if b == "committed" else ("proposal" if b == "pipeline" else "")


def _result(r: Rule, o: dict) -> dict:
    sev = o.get("severity") or r.severity
    out = {"code": r.code, "state": o["state"], "family": r.family, "box": r.box,
           "severity": sev, "rank": SEV_RANK[sev], "label": o.get("label", ""),
           "detail": o.get("detail", ""), "item": o.get("item", ""), "order": r.order,
           "seq": o.get("seq", 0)}
    if "data" in o:
        out["data"] = o["data"]
    if o["state"] == UNKNOWN:
        out["reason"] = o.get("reason", "")
    return out


def run(g: dict, ctx: dict, rules=None, *, gate: bool = True, given: dict | None = None) -> list[dict]:
    """Every applicable rule on one grant, as results in rule order.

    gate   apply each rule's stages (False only for a caller that has already decided scope,
           like grant_budget_flags.flags, whose phase is passed in).
    given  {code: [outcome, ...]} used instead of calling that rule's check: for a caller that
           already ran the rule through another adapter (compliance.flags is handed the
           budget flags grant_budget_flags.flags produced). The stage gate still applies.
    """
    rules = registry() if rules is None else rules
    if gate and "funnel" not in ctx:
        ctx = dict(ctx, funnel=grant_funnel.funnel())
    b = bucket_of(g, ctx) if gate else None
    out: list[dict] = []
    for r in rules:
        if gate and b not in r.stages:
            continue
        got = given[r.code] if given and r.code in given else r.check(g, ctx)
        for o in (got if isinstance(got, list) else [got]):
            out.append(_result(r, o))
    if ctx.get("suppress"):
        import flag_suppressions
        out = flag_suppressions.apply(out, g, ctx["suppress"])
    return out


def context(fy: str | None = None) -> dict:
    """Everything every rule needs, built ONCE per request: compliance.health_context() (the
    reporting index, concerns, renewals, FR's checks, the funnel) plus the Budget app's codes
    and Committed totals and the CRM's funds available for the year."""
    import compliance
    import grant_budget_flags
    import server
    ctx = compliance.health_context()
    codes, committed = grant_budget_flags.context(fy or server._CC_FY)
    year = server._CC_FY_YEAR
    ctx.update(budget_codes=codes, committed=committed,
               funds_of=lambda g: server._funds_available(g, year))
    return ctx


def evaluate(grants, ctx: dict | None = None) -> dict[str, list[dict]]:
    """{grant_id: results} for every grant, every rule, every state."""
    ctx = context() if ctx is None else ctx
    if "funnel" not in ctx:
        ctx = dict(ctx, funnel=grant_funnel.funnel())
    return {(g.get("grant_id") or ""): run(g, ctx) for g in grants}


def is_open(r: dict) -> bool:
    """Fired and not switched off (flag_suppressions): what counts, rates and shows as a flag."""
    return r.get("state", FIRED) == FIRED and not r.get("switched_off")


def fired_only(results) -> list[dict]:
    """The open results (fired, not switched off), in today's order: list order, then most
    severe first."""
    hits = sorted((r for r in results if is_open(r)), key=lambda r: (r["order"], r["seq"]))
    hits.sort(key=lambda r: -r["rank"])
    return hits


# --- the Issues counts (the rule the browser's _issueBuckets held until Dec 2026) -------------

ISSUE_KEYS = ("docs", "overdue", "other")
_OVERDUE = re.compile("overdue", re.I)


def issue_bucket(f: dict) -> str:
    """Which of the three counts a flag lands in."""
    if f.get("family") == "docs":
        return "docs"
    if f.get("family") == "reporting" and _OVERDUE.search(f.get("label") or ""):
        return "overdue"
    return "other"


def _js(v) -> str:
    """A value as JS's Array.join writes it: null and undefined are empty."""
    return "" if v is None else str(v)


def is_account_wide(f: dict) -> bool:
    """An AI concern, or an overdue report tied to the account and no grant: it rides on every
    committed grant of the account, so it is counted, and shown, once per account."""
    return f.get("family") == "concern" or (
        f.get("family") == "reporting" and "account-level" in (f.get("detail") or ""))


def _counted(f: dict) -> bool:
    """Open (fired, not switched off) and red or amber: an Issue. Info flags (rank < 2) stay out."""
    return is_open(f) and (f.get("rank") or 0) >= 2


def _wide_key(g: dict, f: dict) -> str:
    """The key an account-wide flag is counted once by: the account, then what the flag says."""
    return "|".join([_js(g.get("account_id") or g.get("account") or ""), _js(f.get("family")),
                     _js(f.get("label")), _js(f.get("detail"))])


def issue_items(g: dict) -> list[dict]:
    """The Issues one grant row adds, for Giving: each counted flag as {family, severity, rank,
    label, detail, issue, key}. `issue` is its count (docs | overdue | other). `key` is the same
    for the same account-wide flag on every grant of the account, and unique to this grant
    otherwise. So the counts of ANY set of rows are the distinct keys per `issue`, which equals
    counts(rows): Giving filters its rows in the browser, and this lets it sum them without
    knowing the rule (tests/test_giving_issue_counts.py holds the two equal)."""
    gid = _js(g.get("grant_id"))
    out = []
    for i, f in enumerate(g.get("flags") or ()):
        if not _counted(f):
            continue
        out.append({"family": f.get("family"), "severity": f.get("severity"), "rank": f.get("rank"),
                    "label": f.get("label"), "detail": f.get("detail"), "issue": issue_bucket(f),
                    "key": ("acct:" + _wide_key(g, f)) if is_account_wide(f) else f"grant:{gid}#{i}"})
    return out


def buckets(rows) -> dict[str, list]:
    """{docs, overdue, other} -> [(row, flag)]: the pairs the three counts are made of.

    `rows` are grants as the page holds them: each with `account_id` (or `account`) and `flags`,
    either today's flag dicts or engine results (only fired ones count). Info flags (rank < 2)
    are dropped. An AI concern and an account-level overdue report ride on every committed grant
    of the account, so each is counted once per account, not once per grant."""
    out = {k: [] for k in ISSUE_KEYS}
    seen: set[str] = set()
    for g in rows or ():
        for f in g.get("flags") or ():
            if not _counted(f):
                continue
            if is_account_wide(f):
                k = _wide_key(g, f)
                if k in seen:
                    continue
                seen.add(k)
            out[issue_bucket(f)].append((g, f))
    return out


def counts(rows) -> dict[str, int]:
    """The three Issues counts: documents missing, reports overdue, other issues."""
    return {k: len(v) for k, v in buckets(rows).items()}
