"""Inbound client for the budget app (budget.avantifellows.org) — budget → CRM.

Three separate budget → CRM feeds. They are NOT the same export and must never be merged
into each other:

1. **The per-line projection** (cost centre × expense head × line item × employee × grant,
   in rupees) → `budget_projection`. Drives the per-grant cost-centre/head breakdown on the
   grant page and the Budgets view's reconciliation flags.
   `GET /api/v1/projection.csv?fy=…` — **live**, with the `data/sources/` dump as fallback.
2. **Annual rupees per cost centre** → `cost_centre_budgets`, behind the Cost-centre
   funding page. `GET /api/v1/cost-centres.csv?fy=…` — **live**, same fallback shape.
3. **Grant allocations** (grant × line item × measure, monthly) → `grant_allocations`: the
   donor's own budget LINE ITEMS per grant, each with Committed / Allocated - Budget /
   Allocated - Projection and a 12-month split. **Two of the three measures are live** —
   DERIVED from (1): every grant-tagged projection row carries its donor line item (`DLI`),
   so `?view=budget` summed by grant × DLI is Allocated - Budget and `?view=projection` is
   Allocated - Projection (ties to the hand export to the rupee). **Committed is still the
   hand-exported CSV** — no endpoint carries it. See its own section below, and for why it
   is kept apart from `budget_lines`.

Why this module exists: (1) and (2) reached the CRM only as CSVs someone downloaded from
the Budget Dashboard by hand, because that export sits behind Google OAuth and the VM is
headless — so no cron job could fetch them and the dumps went stale between exports
(measured cost: five weeks' drift and eight missing cost centres, in
the internal BUDGET-APP-INTEGRATION doc, not in this repo). Both endpoints went live on 2026-09-08. **The dumps stay
as the fallback**, and every ingest records which source it came from, so a stale dump can
never masquerade as a live pull (`projection_status`).

Both endpoints return exactly the CSV the dashboard's "Download CSV" produces, so the
column maps below match their headers as-is. Both take `?view=projection` (the default) or
`?view=budget`, and reject any `fy` but the current one with a 400 rather than quietly
serving the wrong year. Contract: `budget_poc/docs/API.md`.

Direction of travel, for contrast: the CRM → budget grant feed is `budget_feed.py`
(`GET /api/budget/grants`, served by us). This is the reverse.

Auth: the budget app's own API key, from env `AVANTI_BUDGET_READ_TOKEN` (Secret Manager
`avanti-budget-read-token`) — the same key that reads `/api/v1/donor-centres`. It is **not**
`AVANTI_BUDGET_API_TOKEN`, which gates our outbound feed and which the budget app does not
accept for reads; see `token()`. Grant the VM service account `secretAccessor` **per
secret** (the footgun in the internal BUDGET-APP-INTEGRATION doc, not in this repo: a project-level grant still fails
and looks exactly like a bad token).

With no token, or on any failure, every feed falls back to its dump and nothing breaks. To
check the endpoints from the VM (which can reach the budget app — a laptop or the agent
sandbox usually cannot):

    ./venv/bin/python budget_api.py --probe

Point it at staging with AVANTI_BUDGET_API_BASE=https://budget-staging.avantifellows.org
and the staging key.
"""
from __future__ import annotations

import csv as _csv
import io
import os
import re

import requests

import webdb

BASE_URL = os.environ.get("AVANTI_BUDGET_API_BASE",
                          "https://budget.avantifellows.org").rstrip("/")
# Live since 2026-09-08 (the CTO, budget_poc/docs/API.md). Both endpoints return the same
# CSV the dashboard's "Download CSV" produces, so the export headers below match as-is.
# Overridable without a code change via AVANTI_BUDGET_PROJECTION_URL / _COST_CENTRES_URL —
# useful for pointing at budget-staging.avantifellows.org with the staging key.
PROJECTION_PATH = "/api/v1/projection.csv"       # ask #2: per-line grant x centre x head
COST_CENTRES_PATH = "/api/v1/cost-centres.csv"   # ask #1: annual rupees per cost centre
# Both accept ?view=projection (default) or ?view=budget, and reject any fy but the current
# one with a 400 rather than quietly serving the wrong file. The projection endpoint's two
# views are also what feed 3 (grant allocations) is DERIVED from — see that section.
_PROBE_PATHS = (PROJECTION_PATH, COST_CENTRES_PATH)
_TIMEOUT = 30

# Fallback dump only — NOT in git: it names every employee with an annual INR cost. The live
# API above is the source; a missing file is handled (read_csv_dump returns "missing").
# Backup copy: gs://avantifellows-avanti-crm/local-state/data-sources/.
CSV_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "data", "sources", "budget_projection_fy2026-27.csv")

# Source column → our lean column, matched on a normalised key so one map covers
# the CSV export headers ("Cost Centre", "Annual (INR)"), snake_case JSON
# (cost_centre, annual_inr) and camelCase JSON (costCentre) alike. Columns
# deliberately dropped (no planned query): AF ID, FC/NFC (junk — the real FC/NFC
# lives on the account) and Donor Account.
#
# `DLI` — the DONOR LINE ITEM every grant-tagged projection row is booked against — is
# kept (since 2026-09-15; it was dropped before). It is the join that lets the grant
# allocations (feed 3) be derived from these two views instead of hand-carried, so the
# 12 monthly columns come through as m_apr..m_mar for the same reason; budget_projection
# stores only the annual figure, the months feed the derivation.
#
# `cost_centre_id` IS now kept too. Both live feeds carry it (projection.csv's trailing
# "Cost Centre ID", cost-centres.csv's leading cost_centre_id) and it is the join key
# that lets the CRM stop matching cost centres by NAME — today that match is a >=6-char
# substring test in server._proj_cc_matches_tag, against 100 live centres where only 87
# used to name-match. Nothing reads the column yet: it is stored first so the join swap
# stays a separate, revertable change.
_ALIASES = {
    "dli": "dli", "donor_line_item": "dli",
    "cost_centre": "cost_centre", "costcentre": "cost_centre",
    "cost_centre_id": "cost_centre_id", "costcentreid": "cost_centre_id",
    "business_unit": "business_unit", "businessunit": "business_unit",
    "department": "department",
    "budget_owner": "budget_owner", "budgetowner": "budget_owner", "owner": "budget_owner",
    "expense_type": "expense_type", "expensetype": "expense_type",
    "expense_head": "expense_head", "expensehead": "expense_head",
    "line_item": "line_item", "lineitem": "line_item",
    "employee": "employee",
    "donor": "donor",
    "grant": "grant_id", "grant_id": "grant_id", "grantid": "grant_id",
    "grant_code": "grant_id", "grantcode": "grant_id",
}
# The annual rupee figure, best first: the projection view emits "Annual (INR)",
# older dumps "Amount (INR)". Kept ordered so a payload carrying both takes the
# annual one, never a monthly column.
_AMOUNT_ALIASES = ("annual_inr", "annual", "amount_inr", "amount", "total_inr", "total")
# The CSV headers the old server-side reader named explicitly, kept for the
# error message when a dump's headers don't resolve at all.
CSV_AMOUNT_HDRS = ("Annual (INR)", "Amount (INR)")


def _norm_key(k) -> str:
    """Header/JSON key → comparison key: lowercase, punctuation collapsed to '_'.
    'Cost Centre' / 'cost_centre' / 'costCentre' all reduce to a match in _ALIASES
    ('costCentre' via the no-underscore spellings above)."""
    return re.sub(r"[^a-z0-9]+", "_", str(k).strip().lower()).strip("_")


def _amount(src: dict) -> str:
    """The annual rupee figure from whichever alias the payload carries."""
    keyed = {_norm_key(k): v for k, v in src.items()}
    for a in _AMOUNT_ALIASES:
        v = keyed.get(a)
        if v not in (None, ""):
            return str(v).replace(",", "").replace("₹", "").strip()
    return ""


_MONTH_ABBR = ["apr", "may", "jun", "jul", "aug", "sep",
               "oct", "nov", "dec", "jan", "feb", "mar"]


def _month_col(key: str) -> str:
    """'Apr 2026 (INR)' / 'apr_2026_inr' -> 'm_apr'; anything else -> ''. Matched on the
    month name alone so next April's headers (a new calendar year) still land in fiscal
    order without a code change."""
    head = _norm_key(key).split("_")[0]
    return f"m_{head}" if head in _MONTH_ABBR else ""


def normalise_rows(src_rows) -> list[dict]:
    """Any per-line payload (CSV DictReader rows or JSON objects) → the lean row
    shape webdb.replace_budget_projection writes, plus the 12 monthly figures
    (m_apr..m_mar, blank when the payload has none) that derive_allocations reads.
    Unknown columns are dropped; missing ones come through blank rather than raising,
    so one added column budget-side can't break the ingest."""
    out = []
    for src in src_rows:
        if not isinstance(src, dict):
            continue
        row = {dst: "" for dst in set(_ALIASES.values())}
        for k, v in src.items():
            dst = _ALIASES.get(_norm_key(k)) or _month_col(k)
            if dst:
                val = ("" if v is None else str(v)).strip()
                row[dst] = (val.replace(",", "").replace("\u20b9", "").strip()
                            if dst.startswith("m_") else val)
        row["amount_inr"] = _amount(src)
        out.append(row)
    return out


def _usable(rows: list[dict]) -> str:
    """'' if these rows are safe to ingest, else why not. The ingest is a wholesale
    DELETE + INSERT per FY, so an empty or shapeless payload would wipe a working
    projection — this is the guard that makes the API path fail SAFE (fall back to
    the CSV) instead of fail EMPTY."""
    if not rows:
        return "no rows"
    if not any(r.get("cost_centre") for r in rows):
        return "no cost_centre on any row"
    if not any(r.get("grant_id") for r in rows):
        return "no grant on any row"
    total = 0.0
    for r in rows:
        try:
            total += float(r.get("amount_inr") or 0)
        except ValueError:
            pass
    if total <= 0:
        return "every amount is zero or unparseable"
    return ""


def token() -> str:
    """The budget app's own API key, or '' when none is configured (⇒ API pull is skipped).

    This is the SAME key that reads /api/v1/donor-centres. It is NOT
    AVANTI_BUDGET_API_TOKEN: that one is the shared secret gating OUR outbound feed
    (/api/budget/grants, budget_feed.py) and the budget app does not accept it for reads —
    The CTO said so explicitly when these endpoints went live. An earlier version of this
    module fell back to it, which would only ever have produced a 401 that looked like a
    misconfigured secret, so there is deliberately no fallback now."""
    return (os.environ.get("AVANTI_BUDGET_READ_TOKEN") or "").strip()


def projection_url() -> str:
    return (os.environ.get("AVANTI_BUDGET_PROJECTION_URL")
            or f"{BASE_URL}{PROJECTION_PATH}")


def cost_centres_url() -> str:
    return (os.environ.get("AVANTI_BUDGET_COST_CENTRES_URL")
            or f"{BASE_URL}{COST_CENTRES_PATH}")


def _get(url: str, fy: str, view: str = ""):
    """One authed GET, or (None, why). The budget app's documented failures are worth
    naming rather than lumping into "HTTP nnn": 401 = the key, 400 = an fy it won't serve.
    `view` ('projection' | 'budget') is sent only when given, so the default request is
    byte-for-byte what it was before views existed."""
    tok = token()
    if not tok:
        return None, "no AVANTI_BUDGET_READ_TOKEN configured"
    params = {"fy": fy}
    if view:
        params["view"] = view
    try:
        r = requests.get(url, params=params,
                         headers={"Authorization": f"Bearer {tok}",
                                  "Accept": "text/csv, application/json"},
                         timeout=_TIMEOUT)
    except requests.RequestException as e:
        return None, f"{url} unreachable: {type(e).__name__}: {e}"
    if r.status_code == 401:
        return None, f"{url} rejected the key (401) — AVANTI_BUDGET_READ_TOKEN is not the budget app's API key"
    if r.status_code == 400:
        return None, f"{url} will not serve fy={fy} (400) — the budget app only has the current FY"
    if not r.ok:
        return None, f"{url} returned HTTP {r.status_code}"
    return r, ""


def _parse_body(resp) -> list[dict]:
    """Response → per-line dicts. JSON list, JSON object wrapping a list under any
    key, or a CSV body — the budget app's export flavours differ per endpoint and
    we accept all three rather than pinning an unconfirmed contract."""
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "json" in ctype or resp.text.lstrip()[:1] in ("[", "{"):
        data = resp.json()
        if isinstance(data, list):
            return normalise_rows(data)
        if isinstance(data, dict):
            for v in data.values():                     # {"lines": [...]}, {"rows": [...]}
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    return normalise_rows(v)
        return []
    return normalise_rows(_csv.DictReader(io.StringIO(resp.text)))


def fetch_projection(fy: str, view: str = "") -> tuple[list[dict], str]:
    """Pull the projection over the token-authed endpoint. Returns (rows, note);
    rows is [] on any failure, with the reason in note. Never raises — the caller
    falls back to the CSV dump. `view='budget'` fetches the same grain with the
    BUDGETED rupees instead of the projected ones (what derive_allocations needs)."""
    url = projection_url()
    r, why = _get(url, fy, view)
    if r is None:
        return [], why
    try:
        rows = _parse_body(r)
    except Exception as e:  # noqa: BLE001 — an unknown body shape is a fallback, not a crash
        return [], f"{url} body unparseable: {type(e).__name__}: {e}"
    bad = _usable(rows)
    if bad:
        return [], f"{url} payload rejected ({bad})"
    return rows, f"{len(rows)} lines from {url}" + (f"?view={view}" if view else "")


def read_csv_dump(path: str | None = None) -> tuple[list[dict], str]:
    """The manual Budget-Dashboard dump in data/sources/ (deploy.sh rsyncs it).
    The fallback source, and what every ingest used before the API path existed."""
    p = path or CSV_PATH
    try:
        with open(p) as f:
            rdr = _csv.DictReader(f)
            rows = normalise_rows(rdr)
    except FileNotFoundError:
        return [], f"{p} missing"
    if not rows:
        return [], f"{p} empty"
    bad = _usable(rows)
    if bad:
        return [], (f"{p} unusable ({bad}) — expected an annual amount column, "
                    f"one of {', '.join(CSV_AMOUNT_HDRS)}")
    return rows, f"{len(rows)} lines from {os.path.basename(p)}"


def load_projection(fy: str, path: str | None = None,
                    prefer: str = "api") -> tuple[list[dict], str, str]:
    """(rows, source, note) for one FY. Three modes:

      'api'      live pull first, manual CSV as the fallback — the same
                 live-first/CSV-fallback shape as build_model._load_budget_lines.
                 What the ↻ Refresh projection button uses.
      'csv'      CSV only, no network. Used on boot and on the empty-table
                 bootstrap, which must not wait on the budget app.
      'api-only' live pull or nothing. Used by the nightly hook: re-ingesting an
                 unchanged CSV there would only restamp a stale dump as fresh.
    """
    notes = []
    if prefer in ("api", "api-only"):
        rows, note = fetch_projection(fy)
        if rows:
            return rows, "api", note
        notes.append(f"api: {note}")
        print(f"[budget_api] live projection pull unavailable — {note}", flush=True)
        if prefer == "api-only":
            return [], "none", "; ".join(notes)
    rows, note = read_csv_dump(path)
    notes.append(f"csv: {note}")
    return rows, ("csv" if rows else "none"), "; ".join(notes)


def refresh_projection(fy: str, path: str | None = None,
                       prefer: str = "api") -> tuple[int, str, str]:
    """Load the projection and replace budget_projection for this FY, wholesale.
    Returns (rows written, source, note). A failed load writes NOTHING — the
    previous projection survives rather than being blanked."""
    rows, source, note = load_projection(fy, path=path, prefer=prefer)
    if not rows:
        print(f"[budget_api] projection refresh wrote nothing — {note}", flush=True)
        return 0, source, note
    n = webdb.replace_budget_projection(fy, rows, source=source)
    print(f"[budget_api] projection refreshed: {n} lines, source={source} ({note})", flush=True)
    return n, source, note


def projection_status(fy: str, rows: list[dict] | None = None) -> dict:
    """Provenance of the projection currently in the DB: which source it came from,
    when, how many lines and grants. This is what stops a month-old manual dump
    reading as today's numbers in the Budgets view. Pass `rows` to reuse an
    already-read (cached) projection instead of re-querying."""
    rows = webdb.rows("budget_projection", "fy=?", (fy,)) if rows is None else rows
    updated = max((r.get("updated_at") or "" for r in rows), default="")
    sources = sorted({(r.get("source") or "") for r in rows if r.get("source")})
    return {"fy": fy, "rows": len(rows),
            "grants": len({(r.get("grant_id") or "").strip()
                           for r in rows if (r.get("grant_id") or "").strip()}),
            "source": sources[0] if len(sources) == 1 else ", ".join(sources),
            "updated_at": updated,
            "live_available": bool(token())}


# ---------------------------------------------------------------------------
# Feed 2: ANNUAL RUPEES PER COST CENTRE (ask #1, live 2026-09-08)
#
# One row per active cost centre. The endpoint's headers are already the
# cost_centre_budgets column names, so there is no column map to keep in step — only a
# whitelist of the keys the table stores. The extras it sends (personnel, non_personnel,
# view, fy) have no consumer and are dropped.
#
# `cost_centre_id` IS stored, as of 2026-09-09. It appears in this feed AND the
# projection, which makes it the join key that can replace every name-based
# cost-centre join in the CRM — server._proj_cc_matches_tag currently matches a
# normalised name of >=6 chars as a SUBSTRING, and there are now 100 live centres where
# only 87 used to name-match. Swapping the joins is a change to the matching logic and
# the grant card, so it is deliberately NOT done here: the column lands first, unread,
# so the swap is a separate and revertable change.
_CC_COLS = ("cost_centre", "cost_centre_id", "business_unit", "department",
            "budget_owner", "annual_budget", "dash_allocated", "dash_remaining")


def normalise_cost_centres(src_rows) -> list[dict]:
    """Endpoint/dump rows → the keys webdb.replace_cost_centre_budgets reads. Rupee columns
    are comma- and symbol-stripped here because that writer casts straight to int()."""
    out = []
    for src in src_rows:
        if not isinstance(src, dict):
            continue
        keyed = {_norm_key(k): ("" if v is None else str(v).strip()) for k, v in src.items()}
        row = {}
        for col in _CC_COLS:
            val = keyed.get(col, "")
            if col in ("annual_budget", "dash_allocated", "dash_remaining"):
                val = val.replace(",", "").replace("\u20b9", "").strip()
                val = val.split(".")[0] if val else ""      # whole rupees; int() rejects "12.00"
            row[col] = val
        if row["cost_centre"]:
            out.append(row)
    return out


def _cc_usable(rows: list[dict]) -> str:
    """'' if safe to ingest, else why not. Same reasoning as _usable: the write replaces the
    FY wholesale, and a cost-centre table that silently empties takes the funding page with
    it."""
    if not rows:
        return "no rows"
    total = 0
    for r in rows:
        try:
            total += int(r.get("annual_budget") or 0)
        except ValueError:
            return f"annual_budget is not a whole number ({r.get('annual_budget')!r})"
    if total <= 0:
        return "every annual_budget is zero"
    return ""


def fetch_cost_centres(fy: str) -> tuple[list[dict], str]:
    """Pull the annual cost-centre budgets. (rows, note); [] on any failure."""
    url = cost_centres_url()
    r, why = _get(url, fy)
    if r is None:
        return [], why
    try:
        rows = normalise_cost_centres(_csv.DictReader(io.StringIO(r.text)))
    except Exception as e:  # noqa: BLE001
        return [], f"{url} body unparseable: {type(e).__name__}: {e}"
    bad = _cc_usable(rows)
    if bad:
        return [], f"{url} payload rejected ({bad})"
    return rows, f"{len(rows)} cost centres from {url}"


def read_cost_centres_csv(path: str) -> tuple[list[dict], str]:
    """The hand-exported cost-centre dump in data/sources/ — the fallback.

    The dump is budget data, so it is not in git: its copy lives in the bucket at
    data/sources/<name>. A missing local file is pulled from there first (no-op without
    AVANTI_GCS_BUCKET, e.g. in tests)."""
    if not os.path.exists(path):
        import gcs_sync
        rel = os.path.join("data", "sources", os.path.basename(path))
        gcs_sync.pull_file(rel)
        if os.path.exists(rel) and not os.path.exists(path):
            path = rel
    try:
        with open(path) as f:
            rows = normalise_cost_centres(_csv.DictReader(f))
    except FileNotFoundError:
        return [], f"{path} missing"
    bad = _cc_usable(rows)
    if bad:
        return [], f"{path} unusable ({bad})"
    return rows, f"{len(rows)} cost centres from {os.path.basename(path)}"


def load_cost_centres(fy: str, path: str, prefer: str = "api") -> tuple[list[dict], str, str]:
    """(rows, source, note). Same three modes as load_projection: 'api' tries live then the
    dump, 'csv' skips the network (boot), 'api-only' is live or nothing."""
    notes = []
    if prefer in ("api", "api-only"):
        rows, note = fetch_cost_centres(fy)
        if rows:
            return rows, "api", note
        notes.append(f"api: {note}")
        print(f"[budget_api] live cost-centre pull unavailable — {note}", flush=True)
        if prefer == "api-only":
            return [], "none", "; ".join(notes)
    rows, note = read_cost_centres_csv(path)
    notes.append(f"csv: {note}")
    return rows, ("csv" if rows else "none"), "; ".join(notes)


# ---------------------------------------------------------------------------
# Feed 3: GRANT ALLOCATIONS (grant x line item x measure, monthly)
#
# A different export from the projection above, and the one that carries what the
# projection does not: the donor's own budget LINE ITEMS per grant. Three measures per
# line -- Committed, Allocated - Budget, Allocated - Projection -- each with an annual
# figure and a 12-month Apr-Mar split.
#
# It is the BUDGET APP's assertion of a grant's line-item budget. `budget_lines` (the
# FR-authored "Consolidated Budgets" sheet) is the CRM's own, and the CRM feeds that one
# OUTWARD via budget_feed.py. They do not agree -- on the 2026-27 export, 26 of the 38
# shared grant codes matched to the rupee, 12 did not, and 8 codes were present that the
# sheet has never carried -- so this is kept in its own table and never merged into
# budget_lines. Same posture as the projection: shown and compared, never adopted.
#
# Two of the three measures are LIVE since 2026-09-15, derived rather than fetched: every
# grant-tagged projection row carries the donor line item (`DLI`) it is booked against, so
# `?view=budget` summed by grant x DLI IS "Allocated - Budget" and `?view=projection` summed
# the same way IS "Allocated - Projection" -- checked against the hand export on one grant,
# both to the rupee (Rs 1,09,87,842 and Rs 39,61,813). `refresh_allocations_live` rewrites
# those two measures from the API nightly; `derive_allocations` is the arithmetic.
#
# "Committed" -- what the donor promised per line -- is NOT in any endpoint, so it still
# comes from the hand-exported CSV (`--allocations <path>`) and keeps source='csv'. A
# committed line the budget app has allocated nothing to (that grant had four, Rs 5.5L) is
# absent from both views, so it survives only via that Committed row; the card then shows
# it with 0 allocated, which is the right reading. The endpoint that would retire the
# hand-off is a grant x line x measure export -- still an ask.
#
# WHERE THE EXPORT LIVES: beside the live database (`/data/budget_exports/` on the VM), NOT
# in the repo. It names individual donors against the amounts they gave, and nothing with a
# person's giving goes in git. It used to be tracked at data/sources/ and rsynced by
# deploy.sh; since 2026-09-24 it is copied to the VM on its own and loaded with
# `--allocations`. Nothing is lost if the file is: it is re-exportable from the budget app
# (Donors → Grant CSV (monthly)) and the loaded rows live in the DB, which Litestream keeps.
# AVANTI_ALLOCATIONS_CSV overrides the path.
ALLOC_CSV_PATH = (os.environ.get("AVANTI_ALLOCATIONS_CSV")
                  or os.path.join(os.path.dirname(os.path.abspath(webdb.DB_PATH)),
                                  "budget_exports", "grant_allocations_monthly_fy2026-27.csv"))

# The three measures the export emits, in the order the grant page shows them.
ALLOC_MEASURES = ("Committed", "Allocated - Budget", "Allocated - Projection")

# Source header -> our column, on the same normalised key as _ALIASES. Dropped: nothing —
# every column here has a consumer on the grant card. The 12 monthly headers carry the
# calendar year ("Apr 2026 (INR)"), so they are matched on the month name alone and land
# in fiscal order, which keeps next year's export readable without a code change.
_ALLOC_ALIASES = {
    "donor": "donor", "donor_code": "donor_code", "fc_nfc": "fc_nfc",
    "grant_code": "grant_code", "grant_name": "grant_name",
    "commitment_status": "commitment_status", "carry_forward": "carry_forward",
    "line_item": "line_item", "measure": "measure",
    "annual_inr": "annual_inr", "annual": "annual_inr",
    "months_total_inr": "months_total_inr", "months_total": "months_total_inr",
}
def _alloc_col(key: str) -> str:
    """Header -> column. 'Apr 2026 (INR)' -> 'm_apr'; 'Annual (INR)' -> 'annual_inr'."""
    k = _norm_key(key)
    direct = _ALLOC_ALIASES.get(k) or _ALLOC_ALIASES.get(k.replace("_inr", ""))
    return direct or _month_col(key)


def normalise_allocations(src_rows) -> list[dict]:
    """Export rows -> the lean shape webdb.replace_grant_allocations writes. Amounts keep
    their paise (the export emits 2dp); blank cells become 0."""
    out = []
    for src in src_rows:
        if not isinstance(src, dict):
            continue
        row = {}
        for k, v in src.items():
            dst = _alloc_col(k)
            if not dst:
                continue
            val = ("" if v is None else str(v)).strip()
            num = dst.startswith(("m_", "annual", "months"))
            row[dst] = val.replace(",", "").replace("\u20b9", "").strip() if num else val
        if (row.get("grant_code") or "").strip() and (row.get("line_item") or "").strip():
            out.append(row)
    return out


def _alloc_usable(rows: list[dict]) -> str:
    """'' if safe to ingest, else why not — the same fail-safe guard as _usable: the
    ingest replaces the FY wholesale, so a shapeless export must be refused, not written."""
    if not rows:
        return "no rows"
    if not any(r.get("measure") in ALLOC_MEASURES for r in rows):
        return f"no row carries a known measure ({', '.join(ALLOC_MEASURES)})"
    total = 0.0
    for r in rows:
        try:
            total += float(r.get("annual_inr") or 0)
        except ValueError:
            pass
    if total <= 0:
        return "every annual amount is zero or unparseable"
    return ""


def read_allocations_csv(path: str | None = None) -> tuple[list[dict], str]:
    """The hand-exported grant-allocations dump, beside the live DB (see ALLOC_CSV_PATH)."""
    p = path or ALLOC_CSV_PATH
    try:
        with open(p) as f:
            rows = normalise_allocations(_csv.DictReader(f))
    except FileNotFoundError:
        return [], f"{p} missing"
    bad = _alloc_usable(rows)
    if bad:
        return [], f"{p} unusable ({bad})"
    return rows, f"{len(rows)} rows from {os.path.basename(p)}"


def refresh_allocations(fy: str, path: str | None = None) -> tuple[int, str]:
    """Load the grant-allocations export into grant_allocations, wholesale for one FY —
    all three measures, source='csv'. A failed read writes NOTHING — the previous
    allocations survive. The next live refresh (post-boot, nightly, or
    `--allocations-live`) then re-derives the two Allocated measures from the API and
    leaves the export's Committed rows in place."""
    rows, note = read_allocations_csv(path)
    if not rows:
        print(f"[budget_api] grant allocations not refreshed — {note}", flush=True)
        return 0, note
    n = webdb.replace_grant_allocations(fy, rows, source="csv")
    print(f"[budget_api] grant allocations refreshed: {n} rows ({note})", flush=True)
    return n, note


# Which projection view yields which allocation measure. The third measure, Committed,
# has no view — see the section comment.
LIVE_ALLOC_VIEWS = (("budget", "Allocated - Budget"), ("projection", "Allocated - Projection"))
_UNASSIGNED_LINE = "(no line item)"


def derive_allocations(view_rows: dict[str, list[dict]], meta: dict | None = None) -> list[dict]:
    """Projection-view rows -> grant_allocations rows for the two Allocated measures.

    `view_rows` maps a measure name to normalise_rows() output for the matching view
    (`{"Allocated - Budget": budget_view_rows, "Allocated - Projection": projection_rows}`).
    Rows with no grant are the untagged remainder and are skipped; a grant row with a blank
    DLI is kept under _UNASSIGNED_LINE so the grant's total still ties to the projection.
    Annual and the 12 months are summed per grant x DLI; months_total is the sum of the
    months (the API has no separate column for it, unlike the export).

    `meta` is {GRANT_CODE: {donor_code, grant_name, commitment_status, carry_forward}} taken
    from the Committed rows already in the table, so the grant-level header on the card
    keeps reading what the export said; donor and fc_nfc come from the API rows themselves.
    """
    meta = meta or {}
    out: dict[tuple[str, str, str], dict] = {}
    for measure, rows in view_rows.items():
        for r in rows:
            code = (r.get("grant_id") or "").strip()
            if not code:
                continue
            line = (r.get("dli") or "").strip() or _UNASSIGNED_LINE
            key = (code.upper(), line, measure)
            e = out.get(key)
            if e is None:
                m = meta.get(code.upper(), {})
                e = out[key] = {
                    "donor": (r.get("donor") or "").strip(),
                    "donor_code": m.get("donor_code", ""),
                    "fc_nfc": m.get("fc_nfc", ""),
                    "grant_code": code, "grant_name": m.get("grant_name", ""),
                    "commitment_status": m.get("commitment_status", ""),
                    "carry_forward": m.get("carry_forward", ""),
                    "line_item": line, "measure": measure,
                    "annual_inr": 0.0, "months_total_inr": 0.0,
                    **{c: 0.0 for c in webdb.ALLOC_MONTH_COLS},
                }
            e["annual_inr"] += _num(r.get("amount_inr"))
            for c in webdb.ALLOC_MONTH_COLS:
                v = _num(r.get(c))
                e[c] += v
                e["months_total_inr"] += v
    rows = list(out.values())
    for e in rows:                                   # 2dp like the export, no float dust
        for k in ("annual_inr", "months_total_inr", *webdb.ALLOC_MONTH_COLS):
            e[k] = round(e[k], 2)
    return rows


def _num(v) -> float:
    try:
        return float(str(v).replace(",", "").replace("\u20b9", "").strip() or 0)
    except ValueError:
        return 0.0


def _committed_meta(fy: str) -> dict:
    """Grant-level fields from the rows already stored (any measure, Committed preferred)
    so a live refresh doesn't blank the card's header."""
    meta: dict[str, dict] = {}
    for r in sorted(webdb.rows("grant_allocations", "fy=?", (fy,)),
                    key=lambda r: r.get("measure") != "Committed"):
        code = (r.get("grant_code") or "").strip().upper()
        if code and code not in meta:
            meta[code] = {k: r.get(k, "") for k in
                          ("donor_code", "fc_nfc", "grant_name", "commitment_status", "carry_forward")}
    return meta


def fetch_allocations(fy: str) -> tuple[list[dict], str]:
    """Both projection views -> derived Allocated rows. (rows, note); [] if EITHER view
    failed — writing one measure without the other would show a budget-vs-projection gap
    that is really a half-landed refresh."""
    views: dict[str, list[dict]] = {}
    notes = []
    for view, measure in LIVE_ALLOC_VIEWS:
        rows, note = fetch_projection(fy, view=view)
        if not rows:
            return [], f"view={view}: {note}"
        views[measure] = rows
        notes.append(note)
    if not any((r.get("dli") or "").strip() for rows in views.values() for r in rows):
        return [], "payload rejected (no DLI on any row — the budget app dropped the column?)"
    rows = derive_allocations(views, _committed_meta(fy))
    return rows, "; ".join(notes)


def refresh_allocations_live(fy: str) -> tuple[int, str, str]:
    """Rewrite the two Allocated measures in grant_allocations from the live API, leaving
    the Committed rows (the hand export's) untouched. Returns (rows written, source, note);
    a failed pull writes nothing. api-only by design — there is no dump of these views."""
    rows, note = fetch_allocations(fy)
    if not rows:
        print(f"[budget_api] live grant allocations unavailable — {note}", flush=True)
        return 0, "none", note
    n = webdb.replace_grant_allocations(fy, rows, source="api",
                                        measures=[m for _, m in LIVE_ALLOC_VIEWS])
    print(f"[budget_api] grant allocations (Allocated x2) refreshed from the API: {n} rows "
          f"({note})", flush=True)
    return n, "api", note


def _pickup_key(fy: str) -> str:
    return f"alloc_export_md5_{fy}"


def pickup_allocations(fy: str, path: str | None = None) -> tuple[str, str]:
    """Load a NEW Committed export dropped beside the DB — the VM cron pickup's job (4x a day).

    Stopgap until the budget app serves Committed over its API. The maintainer's Mac downloads the
    export each morning and copies it to ALLOC_CSV_PATH; it runs no database write. This
    picks the file up through reviewed code, so the load step is the same `refresh_allocations`
    a human runs with `--allocations`.

    Cheap when idle: the file's md5 is compared with the last one loaded (app_config), so an
    unchanged file costs one hash and writes nothing. A changed file is validated by the same
    reader as `--allocations` and, if unusable, REFUSED loudly with nothing written and the md5
    NOT recorded, so the next tick tries again once a good file lands. After a load the two
    Allocated measures are re-derived from the API, so the table goes back to 'mixed'.

    Returns (status, note), status one of: 'missing', 'unchanged', 'loaded', 'refused'."""
    import hashlib
    p = path or ALLOC_CSV_PATH
    try:
        with open(p, "rb") as f:
            digest = hashlib.md5(f.read()).hexdigest()
    except FileNotFoundError:
        return "missing", f"no export at {p}"
    if webdb.config_get(_pickup_key(fy)) == digest:
        return "unchanged", f"{os.path.basename(p)} already loaded (md5 {digest[:8]})"
    n, note = refresh_allocations(fy, path=p)
    if not n:
        print(f"[budget_api] ERROR: Committed export REFUSED, previous allocations kept — "
              f"{note}", flush=True)
        return "refused", note
    live_n, _src, live_note = refresh_allocations_live(fy)
    webdb.config_set(_pickup_key(fy), digest)
    return "loaded", (f"{n} rows from {os.path.basename(p)} (md5 {digest[:8]}); "
                      f"Allocated re-derived: {live_n} rows ({live_note})")


def grant_allocations(fy: str, grant_code: str, crm_funds: float | None = None) -> dict:
    """One grant's line-item budget for the grant page: a row per line item carrying all
    three measures, plus the grant-level metadata and totals the card needs.

    `crm_funds` is the grant's funds available in the CRM (server._funds_available). Passing
    it turns on the `committed_excess` call-out below — rule 4 of the CRM/budget contract:
    where the two sides disagree, the CRM says so rather than quietly picking one.

    Keyed on grant_code because that is what the export carries (grants.grant_id is the
    CRM's own key and the budget app never sees it) — the same join budget_lines uses.
    Comparison is case-insensitive on a trimmed code, like grant_guards.key."""
    code = (grant_code or "").strip().upper()
    if not code:
        return {"grant_code": "", "lines": [], "totals": {}, "source": "", "updated_at": "",
                "sources": {}, "crm_funds": crm_funds or 0.0, "committed_excess": 0.0}
    rows = [r for r in webdb.rows("grant_allocations", "fy=?", (fy,))
            if (r.get("grant_code") or "").strip().upper() == code]
    lines: dict[str, dict] = {}
    # Provenance PER MEASURE: since 2026-09-15 the two Allocated measures come from the API
    # nightly while Committed is still the hand export, so one source/date for the card
    # would misdate one or the other.
    sources: dict[str, dict] = {}
    for r in rows:
        li = (r.get("line_item") or "").strip()
        mname = (r.get("measure") or "").strip()
        sp = sources.setdefault(mname, {"source": "", "updated_at": ""})
        sp["source"] = sp["source"] or (r.get("source") or "")
        sp["updated_at"] = max(sp["updated_at"], r.get("updated_at") or "")
        e = lines.setdefault(li, {"line_item": li, "measures": {}})
        e["measures"][mname] = {
            "annual": float(r.get("annual_inr") or 0),
            "months_total": float(r.get("months_total_inr") or 0),
            "months": [float(r.get(c) or 0) for c in webdb.ALLOC_MONTH_COLS],
        }
    totals = {m: round(sum(l["measures"].get(m, {}).get("annual", 0.0)
                           for l in lines.values()), 2) for m in ALLOC_MEASURES}
    # Header fields: prefer a Committed row (the export carries grant_name etc.; derived
    # rows only carry what the API has plus what _committed_meta copied over).
    first = next((r for r in rows if r.get("measure") == "Committed"), rows[0] if rows else {})
    return {
        "grant_code": (first.get("grant_code") or grant_code or "").strip(),
        "grant_name": first.get("grant_name", ""),
        "donor": first.get("donor", ""),
        "donor_code": first.get("donor_code", ""),
        "fc_nfc": first.get("fc_nfc", ""),
        "commitment_status": first.get("commitment_status", ""),
        "carry_forward": first.get("carry_forward", ""),
        "measures": list(ALLOC_MEASURES),
        # Committed money with no month against it: the export's Annual exceeds its
        # Months Total on 57 of 342 committed lines (Rs 41.0M on the 2026-27 export), which
        # is real unspread commitment, not a rounding artefact.
        "unspread": round(sum(l["measures"].get("Committed", {}).get("annual", 0.0)
                              - l["measures"].get("Committed", {}).get("months_total", 0.0)
                              for l in lines.values()), 2),
        "lines": sorted(lines.values(), key=lambda l: -(l["measures"]
                        .get("Committed", {}).get("annual", 0.0))),
        "totals": totals,
        "source": first.get("source", ""),
        "updated_at": first.get("updated_at", ""),
        "sources": sources,
        "crm_funds": round(crm_funds, 2) if crm_funds is not None else None,
        # Committed money the CRM has no funds behind. The CRM owns what a donor promised
        # (rule 4), so an excess is the BUDGET APP's to fix, and it is almost always a
        # DUPLICATED line rather than a real over-commitment: measured 16 Sep, one grant held
        # a ₹1.2 cr lump AND its own five-line breakdown of the same ₹1.2 cr (2×),
        # another carried "Curriculum, Comtent and Assessments" beside "…Content…"
        # (₹7.5 L), and a third had "Product" beside "Product (Per Student)" and
        # "Travel & Training" beside "…(Per Employee)" (₹5.85 L). Each excess equalled the
        # duplicate exactly. Tolerance of ₹1 keeps float noise out.
        "committed_excess": (round(totals.get("Committed", 0.0) - crm_funds, 2)
                             if crm_funds is not None
                             and totals.get("Committed", 0.0) - crm_funds > 1 else 0.0),
    }


def stored_source(table: str, fy: str) -> str:
    """The `source` recorded on the rows already in `table` for this FY — '' when it is
    empty, 'mixed' when a refresh half-landed. Unreadable counts as '' (fall through to
    the dump) rather than raising: this is called on the boot path."""
    try:
        srcs = {(r.get("source") or "").strip() for r in webdb.rows(table, "fy=?", (fy,))}
    except Exception as e:  # noqa: BLE001 — reported, not swallowed
        print(f"[budget_api] {table} source unreadable ({e!r}) — treating as empty", flush=True)
        return ""
    srcs.discard("")
    if not srcs:
        return ""
    return srcs.pop() if len(srcs) == 1 else "mixed"


def _boot_reload(table: str, fy: str, ingest, label: str) -> str:
    """Boot-time CSV reload of one budget table, UNLESS it already holds a live pull.

    The reload exists so an updated dump that deploy.sh rsynced reaches prod without
    anyone pressing anything. But `replace_*` swaps the FY wholesale, so run
    unconditionally it also overwrites api rows with the dump — and since the live
    endpoints went in (2026-09-08) that is a downgrade, not a refresh. Measured on
    2026-09-09: prod restarted at 05:42, the boot reload put the 21 Jul dump back, and
    `getProjectionStatus` read 'csv' with a same-morning timestamp — a seven-week-old
    projection wearing today's date, which is the exact confusion `projection_status`
    was built to end. The nightly api-only pull then had to win the race with every
    restart to stay visible.

    So: the dump may replace a dump, never a live pull. api rows are left alone and the
    nightly hook (or the ↻ button, or `post_boot_refresh` below) keeps them current.
    'mixed' counts as live: grant_allocations is mixed BY DESIGN (Committed from the
    export, the two Allocated measures from the API), and for the other tables a
    half-landed refresh is fixed by the post-boot pull, not by the dump.
    """
    if stored_source(table, fy) in ("api", "mixed"):
        return f"{label} kept (live pull — not downgraded to the dump)"
    return f"{label} {ingest()} " + ("rows" if table == "grant_allocations" else "lines")


def boot_refresh(fy: str) -> str:
    """Re-read BOTH dumps on startup — the projection (data/sources/, rsynced by deploy.sh)
    and the grant allocations (beside the live DB, see ALLOC_CSV_PATH) — so an updated dump
    reaches prod without anyone pressing anything. CSV only, no network: boot must stay offline and fast because
    deploy.sh health-gates /healthz. Returns a one-line summary for the boot log.

    Skips a table already holding a live pull — see `_boot_reload`. For grant_allocations
    that means: once the post-boot pull has derived the Allocated measures, the export is
    re-read only through `--allocations <path>` (a deliberate hand-off), never by boot."""
    import server                                   # lazy: server imports this module
    return ", ".join((
        _boot_reload("budget_projection", fy,
                     lambda: server.refresh_budget_projection(fy, prefer="csv"), "projection"),
        _boot_reload("grant_allocations", fy,
                     lambda: refresh_allocations(fy)[0], "allocations"),
    ))


def boot_refresh_cost_centres(fy: str) -> int | str:
    """The same boot reload for cost_centre_budgets, which has a live endpoint too and so
    the same downgrade risk. Lives here, next to `boot_refresh`, so the rule is written
    once and `server`'s startup keeps calling one line."""
    import server                                   # lazy: server imports this module
    return _boot_reload("cost_centre_budgets", fy,
                        lambda: server.refresh_cost_centre_budgets(prefer="csv"), "cost centres")


def post_boot_refresh(fy: str) -> dict:
    """The live pull, run once shortly AFTER boot (off the event loop) — not during it,
    because deploy.sh health-gates /healthz and boot must stay offline.

    Without this, a restart leaves prod on the dump until the next nightly
    /admin/refresh, i.e. most of a working day after every deploy. api-only and never
    fatal, same as `nightly_refresh`, which it delegates to."""
    return nightly_refresh()


def nightly_refresh() -> dict:
    """The /admin/refresh hook's pull: both live feeds, api-only, never fatal. Returns
    {table: rows} for whatever actually came from the API, so a fallback to a dump reports
    nothing rather than looking like a refresh. api-only on purpose — re-ingesting an
    unchanged CSV nightly would restamp a stale dump as fresh, which is the confusion
    projection_status exists to end. Feed 3's two Allocated measures are derived from the
    projection's two views in the same pass; its Committed measure has no endpoint."""
    import server                                   # lazy: server imports this module
    out: dict[str, int] = {}
    if not token():
        return out
    for table, call in (("budget_projection",
                         lambda: server.refresh_budget_projection_full(prefer="api-only")),
                        ("cost_centre_budgets",
                         lambda: server.refresh_cost_centre_budgets_full(prefer="api-only")),
                        ("grant_allocations", lambda: refresh_allocations_live(server._CC_FY))):
        try:
            n, source, note = call()
        except Exception as e:  # noqa: BLE001 — the hook's job is the derived tables
            print(f"[budget_api] nightly {table} pull failed: {type(e).__name__}: {e}", flush=True)
            continue
        if n and source == "api":
            out[table] = n
        else:
            print(f"[budget_api] nightly {table} not refreshed — {note}", flush=True)
    return out


# --- RPCs (registered in server.RPC by __name__) -----------------------------------

def refreshBudgetProjection(user):
    """↻ Refresh projection: pull the projection and rebuild the per-grant reconciliation.
    Live endpoint first, the manual dump as the fallback — the returned `source` says which
    one answered, because the button must never claim a live refresh it didn't get."""
    import server
    n, source, note = server.refresh_budget_projection_full()
    return dict(projection_status(server._CC_FY), rows=n, source=source, note=note,
                grants=len(server._projection_grant_index()))


def getProjectionStatus(user):
    """Where the projection now in the DB came from and when — 'api' = a live pull, 'csv' =
    the hand-exported dump, which goes stale silently (five weeks' drift and eight missing
    cost centres, measured — the internal BUDGET-APP-INTEGRATION doc, not in this repo). Shown in the Budgets header
    so nobody reads a month-old dump as today's numbers. Since 2026-09-08 the endpoint is
    live, so 'csv' here now means the pull FAILED (bad key, or the budget app down) rather
    than "not built yet" — worth acting on."""
    import server
    return projection_status(server._CC_FY)


def feed_status(fy: str) -> dict:
    """How fresh the budget numbers behind the Giving page's Budget flags are.

    Those flags read ONE table, grant_allocations, which mixes two ages BY DESIGN:
      live_at       the two Allocated measures, rewritten from the API nightly, after every
                    deploy and by the ↻ button. Whether a grant has a budget at all
                    ("No budget") is answered from these.
      committed_at  the Committed measure -- what the donor promised per line -- which no
                    endpoint serves, so it is only as fresh as the last hand export.
                    "Amount Mismatch" compares CRM funds against THIS, so a refresh cannot
                    move it; the page says so rather than implying it does.
    Unreadable counts as empty, same as stored_source: this rides on the dashboard load."""
    live, committed = "", ""
    try:
        for r in webdb.rows("grant_allocations", "fy=?", (fy,)):
            ts = r.get("updated_at") or ""
            if (r.get("measure") or "") == "Committed":
                committed = max(committed, ts)
            elif (r.get("source") or "") == "api":
                live = max(live, ts)
    except Exception as e:  # noqa: BLE001 — reported, not swallowed
        print(f"[budget_api] feed status unreadable ({e!r})", flush=True)
    # Stored as naive UTC ("2026-09-22 18:12"); a browser would parse that as LOCAL time and
    # misstate the age by the UTC offset (5.5h in India), so send ISO-8601 with the Z.
    iso = lambda ts: ts.replace(" ", "T") + ":00Z" if len(ts) == 16 else ts  # noqa: E731
    return {"fy": fy, "live_at": iso(live), "committed_at": iso(committed),
            "live_available": bool(token())}


def refreshBudgetFeeds(user):
    """↻ on the Giving page: the nightly pull, on demand -- projection, cost-centre budgets
    and the two Allocated measures, api-only. Editor-only (not in server._READ_OK): it
    rewrites three tables. `refreshed` lists only what the API actually answered, so the
    toast can never claim a live refresh that fell back or failed."""
    import server
    refreshed = nightly_refresh()
    return {"refreshed": refreshed, "status": feed_status(server._CC_FY)}


def reconcile_allocations(fy: str) -> dict:
    """Which grants the budget app is MISSING, and which it has that the CRM doesn't.

    The set the budget app is supposed to hold is exactly what we already feed it:
    budget_feed's filter — live, AF India, Approved/Signed — so this reuses that module's
    own statuses rather than re-deriving "committed" here. Grant codes are the join
    (case-insensitive on a trimmed code), because that is the key the budget app stores.

    Returns {missing_from_budget: [...], extra_in_budget: [...], donors_to_create: [...]}.
    A code the CRM holds under a DIFFERENT name than the budget app cannot be detected
    here — it shows up as one missing + one extra with the same money, so the amounts are
    reported alongside to make that visible."""
    import budget_feed

    alloc = webdb.rows("grant_allocations", "fy=?", (fy,))
    have: dict[str, dict] = {}
    for r in alloc:
        code = (r.get("grant_code") or "").strip().upper()
        if not code:
            continue
        e = have.setdefault(code, {"grant_code": (r.get("grant_code") or "").strip(),
                                   "donor": r.get("donor", ""),
                                   "grant_name": r.get("grant_name", ""), "committed": 0.0})
        if (r.get("measure") or "").strip() == "Committed":
            e["committed"] += float(r.get("annual_inr") or 0)
    budget_donors = {(r.get("donor") or "").strip().lower() for r in alloc}

    fy_col = f"fy{int(fy.split('-')[0]) % 100 + 1}_amount"      # '2026-27' -> fy27_amount
    missing, donors = [], {}
    for g in webdb.rows("grants"):
        if budget_feed._archived(g.get("archived")):
            continue
        if (g.get("entity") or "").strip() != "AF India":
            continue
        if (g.get("status") or "").strip() not in budget_feed._FEED_STATUSES:
            continue
        code = (g.get("grant_code") or "").strip()
        if not code or code.upper() in have:
            continue
        acct = (g.get("account") or "").strip()
        row = {"grant_code": code, "account": acct, "grant_name": g.get("grant_name", ""),
               "status": g.get("status", ""), "fy_amount": float(g.get(fy_col) or 0),
               "donor_in_budget": acct.lower() in budget_donors}
        missing.append(row)
        if not row["donor_in_budget"]:
            donors.setdefault(acct, 0.0)
            donors[acct] += row["fy_amount"]
    missing.sort(key=lambda r: -r["fy_amount"])

    crm_codes = {(g.get("grant_code") or "").strip().upper() for g in webdb.rows("grants")}
    extra = sorted((e for c, e in have.items() if c not in crm_codes),
                   key=lambda e: -e["committed"])
    return {"fy": fy, "missing_from_budget": missing, "extra_in_budget": extra,
            "donors_to_create": [{"account": k, "fy_amount": v} for k, v in
                                 sorted(donors.items(), key=lambda kv: -kv[1])]}


def _print_reconcile(fy: str) -> int:
    r = reconcile_allocations(fy)
    def rs(v):
        return f"Rs {v:,.0f}"
    print(f"\nFY {fy} — CRM (AF India, Approved/Signed) vs the budget app's grant allocations\n")
    print(f"IN THE CRM, MISSING FROM THE BUDGET APP ({len(r['missing_from_budget'])}):")
    for m in r["missing_from_budget"]:
        flag = "" if m["donor_in_budget"] else "   [donor also missing]"
        print(f"  {m['grant_code']:12} {rs(m['fy_amount']):>16}  {m['status']:9} "
              f"{m['account'][:38]:38} {m['grant_name'][:30]}{flag}")
    tot = sum(m["fy_amount"] for m in r["missing_from_budget"])
    print(f"  {'':12} {rs(tot):>16}  total\n")
    print(f"DONORS TO CREATE FIRST ({len(r['donors_to_create'])}):")
    for d in r["donors_to_create"]:
        print(f"  {d['account'][:52]:52} {rs(d['fy_amount']):>16}")
    print(f"\nIN THE BUDGET APP, NO SUCH GRANT CODE IN THE CRM ({len(r['extra_in_budget'])}):")
    for e in r["extra_in_budget"]:
        print(f"  {e['grant_code']:12} {rs(e['committed']):>16}  {e['donor'][:38]:38} {e['grant_name'][:30]}")
    print("\nNOTE: a grant both sides hold under DIFFERENT codes appears in both lists with"
          "\nthe same money — check the amounts before creating anything.\n")
    return 0


def _probe(fy: str = "2026-27") -> int:
    """Check both live endpoints and report what each returns — status, content type, row
    count, a sample row, and whether the payload would be accepted. Run it from the VM (it
    can reach the budget app; a laptop or the agent sandbox usually cannot). Exit 0 only if
    BOTH feeds came back usable, so it works as a post-deploy smoke check.

    Point it at staging with AVANTI_BUDGET_API_BASE + the staging key."""
    tok = token()
    print(f"base:  {BASE_URL}")
    print(f"key:   {'set (%d chars)' % len(tok) if tok else 'MISSING — set AVANTI_BUDGET_READ_TOKEN'}")
    print(f"fy:    {fy}")
    if not tok:
        print("\nThe budget app's API key is the same one that reads /api/v1/donor-centres.\n"
              "AVANTI_BUDGET_API_TOKEN is NOT it — that gates our outbound feed.")
        return 1
    feeds = ((projection_url(), fetch_projection, "projection → budget_projection"),
             (projection_url() + "?view=budget", lambda fy: fetch_projection(fy, view="budget"),
              "projection, budget view → grant_allocations (Allocated - Budget)"),
             (cost_centres_url(), fetch_cost_centres, "cost centres → cost_centre_budgets"))
    ok = True
    for url, fetch, label in feeds:
        print(f"\n{label}\n  {url}")
        rows, note = fetch(fy)
        print(f"  {'USABLE' if rows else 'NOT USABLE'} — {note}")
        if rows:
            print(f"  {len(rows)} rows · sample: {rows[0]}")
            if "dli" in rows[0]:
                print(f"  rows with a DLI: {sum(1 for r in rows if r.get('dli'))} "
                      f"(0 here means the derived allocations would be refused)")
        ok = ok and bool(rows)
    return 0 if ok else 1


if __name__ == "__main__":
    import argparse
    import sys
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--probe", action="store_true",
                    help="try the candidate endpoints and report status + payload shape")
    ap.add_argument("--fy", default="2026-27", help="fiscal year to refresh (default 2026-27)")
    ap.add_argument("--csv-only", action="store_true",
                    help="skip the API, ingest the projection CSV dump")
    ap.add_argument("--cost-centres", action="store_true",
                    help="refresh the annual cost-centre budgets (live, dump as fallback)")
    ap.add_argument("--allocations", nargs="?", const="", metavar="CSV",
                    help="ingest a grant-allocations export (grant x line item x measure, "
                         "monthly). Give it a path to load a NEW export straight from the "
                         "budget app; omit the path to re-read the dump beside the live DB "
                         "(budget_exports/ under the DB's directory — /data on the VM).")
    ap.add_argument("--allocations-live", action="store_true",
                    help="re-derive the two Allocated measures of grant_allocations from the "
                         "live projection views (what the nightly hook does); Committed rows "
                         "are left as the export loaded them")
    ap.add_argument("--allocations-pickup", action="store_true",
                    help="load the Committed export beside the live DB IF it changed since "
                         "the last load (md5), then re-derive Allocated; a no-op otherwise. "
                         "What the vm/cron pickup task runs (4x a day).")
    ap.add_argument("--reconcile", action="store_true",
                    help="list the grants + donors the budget app is missing (and the "
                         "grant codes it holds that the CRM doesn't)")
    a = ap.parse_args()
    if a.probe:
        sys.exit(_probe(a.fy))
    if a.reconcile:
        sys.exit(_print_reconcile(a.fy))
    if a.cost_centres:
        import server
        n, source, note = server.refresh_cost_centre_budgets_full(
            a.fy, prefer="csv" if a.csv_only else "api")
        print(f"{n} cost centres, source={source} ({note})")
        sys.exit(0 if n else 1)
    if a.allocations is not None:
        n, note = refresh_allocations(a.fy, path=a.allocations or None)
        print(f"{n} rows ({note})")
        sys.exit(0 if n else 1)
    if a.allocations_live:
        n, source, note = refresh_allocations_live(a.fy)
        print(f"{n} rows, source={source} ({note})")
        sys.exit(0 if n else 1)
    if a.allocations_pickup:
        status, note = pickup_allocations(a.fy)
        print(f"{status}: {note}")
        sys.exit(1 if status == "refused" else 0)
    n, source, note = refresh_projection(a.fy, prefer="csv" if a.csv_only else "api")
    print(f"{n} lines, source={source} ({note})")
    sys.exit(0 if n else 1)
