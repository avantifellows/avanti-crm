"""Read-only grant feed for the budget tool (budget_poc) — CRM → budget, one way.

GET /api/budget/grants (thin route in server.py) returns every live AF-India
Approved/Signed grant: account identity, cost-centre tags, headline FY amounts,
the grant's type, term dates and carry-forward into the FY. Amounts are RUPEES
throughout.

**It carries only what the CRM owns.** Until 2026-09-16 it also shipped each
grant's LINE ITEMS, read from the FR-authored "Consolidated Budgets" sheet tab
(→ build_model → budget_lines), and the budget app wrote them in as the grant's
Committed. That tab was the FY2026-27 budgeting input and was LOCKED on
31 March 2026, so six months on a frozen March snapshot was being presented as
the CRM's live assertion of what each donor had committed. Measured 15 Sep: 21 of
44 committed grants disagreed with the budget app, and 13 carried Rs 3.81 cr more
Committed than the CRM had funds for. Rule 2 of the CRM/budget contract
(the internal BUDGET-APP-INTEGRATION doc, not in this repo) gives line items to the budget app; rule 4 keeps
purpose, restriction and cost-centre intent here. So the line items are gone from
this feed and the budget app keeps its own.

Dropping the key is SAFE on the receiving side, and that was checked in the
importer rather than assumed: af_budget_app db/import_crm.go ingests line items
insert-or-update with no delete, then recomputes each grant's committed_amount
from the line items it already holds ("untouched (feed-absent) grants recompute
to their existing value"). So the budget app's Committed stops being overwritten
and nothing is cleared. The 13 over-committed grants therefore do NOT self-heal —
they need zeroing budget-side (list 1a of the 15 Sep reconciliation).

Contract + field ownership live in the budget repo:
budget_poc/docs/todo/CRM_INTEGRATION_PLAN.md ("Proposed contract —
GET /api/budget/grants"). Join keys are crm_grant_id (= grants.grant_id) and
crm_account_id (= accounts.account_id); both are minted once (webdb.new_id /
legacy sheet codes) and never re-derived, so they are safe external keys.

Auth: shared bearer token in env AVANTI_BUDGET_API_TOKEN (Secret Manager
avanti-budget-api-token, fetched by vm/vm_secrets.py). Same fail-closed
semantics as /admin/refresh: token set → header must match; token unset →
allowed only outside prod.
"""
from datetime import datetime, timezone
import hmac
import os

import grant_fcra
import webdb

# The FY this feed reports. Indian fiscal year: April FY_START_YEAR – March
# FY_START_YEAR+1. Bump on the annual rollover (same cycle as webdb's FY-scoped syncs).
FY_START_YEAR = 2026



def is_feed_status(status, f: dict | None = None) -> bool:
    """A grant the feed carries: committed (grant_funnel.bucket), so a committed status an admin
    adds in Settings → Lists is fed like Approved and Signed. Pass `f` (a funnel()) in a loop."""
    import grant_funnel
    return grant_funnel.is_committed(status, f)

# The carry-forward INTO the feed's FY (funds available =
# fyNN_amount + fyNN_carry, both on the grant). For FY_START_YEAR=2026 that is
# fy27_carry — the FY26 closing balance a grant is still spending. Rupees.
_CARRY_COL = f"fy{FY_START_YEAR % 100 + 1}_carry"


def token_ok(auth_header: str | None, is_prod: bool) -> bool:
    """Authorize a feed request. With a token configured the Authorization header
    must be exactly 'Bearer <token>' (constant-time compare). With NO token, allow
    only in non-prod (open dev/staging convenience) — in prod, deny (fail closed)."""
    tok = os.environ.get("AVANTI_BUDGET_API_TOKEN")
    if tok:
        return hmac.compare_digest(auth_header or "", f"Bearer {tok}")
    return not is_prod


def _archived(v) -> bool:
    """True only for a real archived flag. Flag columns are TEXT ("1"/""), but a
    stray "0" must read as NOT archived — mirrors server._is_archived / the
    frontend _arch() (the flag-column footgun in CLAUDE.md)."""
    return str(v or "").strip().lower() not in ("", "0", "false", "no", "n")


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0



def split_cost_centres(raw: str, comma_names: list[str]) -> list[str]:
    """grants.cost_centre (comma-joined tag) → list of CC names. comma_names are
    the known cost-centre names that themselves contain commas — extracted whole
    first so a naive split can't shred them (the reason the contract mandates a
    JSON array, never a re-splittable string). Longest names first, so one
    comma-name that is a substring of another can't rip the shorter out of the
    longer and shred what remains."""
    rest = (raw or "").strip()
    out = []
    for name in sorted(comma_names, key=len, reverse=True):
        if name and name in rest:
            out.append(name)
            rest = rest.replace(name, "")
    out += [t.strip() for t in rest.split(",") if t.strip()]
    return out


def _comma_cc_names() -> list[str]:
    """Known cost-centre names containing commas, from the cost-centre master."""
    try:
        return [b["cost_centre"].strip() for b in webdb.rows("cost_centre_budgets")
                if "," in (b.get("cost_centre") or "")]
    except Exception as e:  # noqa: BLE001 — table absent on a fresh env
        print(f"[budget_feed] cost_centre_budgets unavailable: {type(e).__name__}: {e}")
        return []


def _grant_updated_at() -> dict[str, str]:
    """grant_id → latest changelog timestamp (for the feed's change detection)."""
    try:
        with webdb._conn() as c:
            return {r[0]: r[1] for r in c.execute(
                "SELECT row_id, MAX(ts) FROM changelog "
                "WHERE table_name='grants' GROUP BY row_id")}
    except Exception as e:  # noqa: BLE001
        print(f"[budget_feed] changelog unavailable: {type(e).__name__}: {e}")
        return {}


def grants_feed() -> dict:
    """The full feed: one row per live AF-India committed grant (is_feed_status)."""
    import grant_funnel
    fz = grant_funnel.funnel()
    # Live accounts only, and never let a later duplicate/archived row displace a
    # live one — a wrong crm_account_id would be persisted budget-side as a
    # never-re-derived join key.
    accounts: dict[str, dict] = {}
    for a in webdb.rows("accounts"):
        if _archived(a.get("archived")):
            continue
        accounts.setdefault((a.get("account_name") or "").strip(), a)
    updated = _grant_updated_at()
    comma_names = _comma_cc_names()
    grants = []
    for g in webdb.rows("grants"):
        if (g.get("entity") or "").strip() != "AF India":
            continue
        if not is_feed_status(g.get("status"), fz):
            continue
        if _archived(g.get("archived")):
            continue
        gid = (g.get("grant_id") or "").strip()
        code = (g.get("grant_code") or "").strip() or gid
        acct = accounts.get((g.get("account") or "").strip(), {})
        amounts = {f"fy{y}": _num(g.get(f"fy{y}_amount"))
                   for y in range(21, 33) if str(g.get(f"fy{y}_amount") or "").strip()}
        grants.append({
            "crm_grant_id": gid,
            "crm_account_id": acct.get("account_id", ""),
            "account_name": g.get("account", ""),
            "grant_name": g.get("grant_name", ""),
            "grant_code": code,
            "status": g.get("status", ""),
            "entity": g.get("entity", ""),
            "currency": g.get("currency") or "INR",
            "fc_nfc": grant_fcra.for_grant(g, acct),   # the grant's own, else the account's
            "fr_poc": g.get("fr_poc", ""),
            # CSR / Corporate / Foundation / Individual / Award — the budget tool derives its
            # donor CSR flag from this instead of a hand-set field. Only "CSR" is CSR:
            # "Corporate" is company money finance has not confirmed as CSR.
            "grant_type": (g.get("grant_type") or "").strip(),
            "start_date": (g.get("start_date") or "").strip(),
            "end_date": (g.get("end_date") or "").strip(),
            "carry_forward": _num(g.get(_CARRY_COL)),
            "cost_centres": split_cost_centres(g.get("cost_centre") or "", comma_names),
            # Does the donor hold us to every line item? "Yes" / "No", or "" = the FR owner
            # has not set it yet (never read "" as No). Set on the grant page (Oct 2026).
            "line_item_adherence": (g.get("line_item_adherence") or "").strip(),
            # "Full utilisation" (spend it all in the period) / "Carry forward allowed" /
            # "" = not set. Matches the Budget app's own grant-policy wording (Oct 2026).
            "utilisation": (g.get("utilisation") or "").strip(),
            "amounts": amounts,
            "proposal_link": g.get("proposal_link", ""),
            "budget_link": g.get("budget_link", ""),
            "updated_at": updated.get(gid, ""),
        })
    grants.sort(key=lambda r: ((r["account_name"] or "").lower(),
                               (r["grant_name"] or "").lower()))
    return {"generated_at": datetime.now(timezone.utc).isoformat(),
            "entity": "AF India",
            "fy": f"fy{FY_START_YEAR % 100 + 1}",
            "grants": grants}
