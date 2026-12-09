"""Account enrichment + read-only finance tables.

Slimmed (2026-06): the CSV-based rebuild of accounts/contacts was retired —
the web CRM (SQLite via webdb.py) is now the source of truth, and the pipeline
sources accounts/contacts from `webdb.export_canonical_to_parquet()`. The former
CSV builders (build_crm, build_grants, build_af_usa, reconcile_prospects,
fix_classifications, apply_user_corrections, patch_accounts) are gone.

What remains:
  - enrich_accounts  — fill BLANK legal_name + domain on the CRM-sourced accounts
                       (derive domain from linked contacts, else one Claude pass).
                       Email→account matching needs a domain; CRM rows often omit it.
  - build_finance    — read-only cashflows from the budget CSVs
                       (finance modelling still lives in the budget workbook;
                       this is a separate input from the donor/account list).

`classify_account` is kept (used by the matching tests).
"""

from __future__ import annotations

import json
import os
import re
import sys
from collections import Counter

import pandas as pd
from dotenv import load_dotenv

import datastore

# override=False: the environment wins. On the VM it holds Secret Manager's current values
# (vm/vm_secrets.py); a stale .env must never replace them: in the web app an override put a
# pre-rotation WEB_OAUTH_CLIENT_JSON back, and every Gmail token refresh failed (Nov 2026). Locally .env still
# fills in whatever the shell doesn't set.
load_dotenv(override=False)


# === account classification helper (used by tests + diagnostics) ===

FOUNDATION_HINTS = ("foundation", "trust", "charit", "fund ", " fund", "endowment", "aip")
CORPORATE_HINTS = (
    "limited", "ltd", "pvt", "inc", "llc", "corp", "company", "industries", "international",
    "technologies", "tech", "solutions", "consulting", "capital", "bank", "advisors", "group",
    "partners", "services", "markets", "ventures", "labs", "asset", "energy", "finance",
)


def classify_account(name: str) -> str:
    n = name.lower()
    if any(h in n for h in FOUNDATION_HINTS):
        return "Foundation"
    if any(h in n for h in CORPORATE_HINTS):
        return "Corporate"
    parts = name.strip().split()
    if 1 <= len(parts) <= 4 and all(re.match(r"^[A-Z][a-z]+$", p.strip("().,")) for p in parts):
        return "Individual"
    if name.isupper() and len(name) <= 5:
        return "Corporate"
    return "Other"


# === enrich_accounts.py ===
"""Fill legal_name + domain on accounts. Derive a domain from linked contacts
where possible, then ask Claude to fill the rest. Only fills BLANKS — values
already set in the CRM (carried through the canonical export) are preserved.
"""

GENERIC_DOMAINS = {
    "gmail.com", "outlook.com", "yahoo.com", "hotmail.com", "icloud.com",
    "avantifellows.org", "avantifellowsusa.org", "googlemail.com",
}


def domain_of(email: str) -> str | None:
    if not isinstance(email, str) or "@" not in email:
        return None
    return email.split("@", 1)[1].lower().strip()


def llm_utils_rule() -> str:
    import llm_utils
    return llm_utils.UNTRUSTED_CONTEXT_RULE


def _blank(v) -> bool:
    return v is None or (isinstance(v, float) and pd.isna(v)) or str(v).strip() == ""


def run_enrich_accounts():
    accounts = pd.read_parquet(datastore.path("accounts"))
    contacts = pd.read_parquet(datastore.path("contacts"))
    print(f"Loaded {len(accounts)} accounts, {len(contacts)} contacts.")

    if "domain" not in accounts.columns:
        accounts["domain"] = None
    if "legal_name" not in accounts.columns:
        accounts["legal_name"] = None

    # Derive a domain from linked contacts, but only fill accounts that don't
    # already carry one from the CRM (never clobber a human-set domain).
    derived_domain = {}
    for aid, sub in contacts.groupby("account_id"):
        domains = [domain_of(e) for e in sub["primary_email"]]
        domains = [d for d in domains if d and d not in GENERIC_DOMAINS]
        if not domains:
            continue
        derived_domain[aid] = Counter(domains).most_common(1)[0][0]
    for idx, a in accounts.iterrows():
        if _blank(a.get("domain")) and a["account_id"] in derived_domain:
            accounts.at[idx, "domain"] = derived_domain[a["account_id"]]

    need_enrichment = accounts[
        (accounts["account_type"].isin(["Corporate", "Foundation", "Individual"]))
        & (accounts["domain"].map(_blank) | accounts["legal_name"].map(_blank))
    ].copy()
    print(f"Domain present on {(~accounts['domain'].map(_blank)).sum()} accounts.")
    print(f"Need LLM enrichment: {len(need_enrichment)}")

    if need_enrichment.empty:
        accounts.to_parquet(datastore.path("accounts"), index=False)
        print("[enrich_accounts] nothing to enrich")
        return

    items = [{
        "account_id": a["account_id"],
        "name_in_csv": a["account_name"],
        "type": a["account_type"],
        "context": "Avanti Fellows is an Indian education non-profit. The donor or contact is recorded with this short name in our CRM.",
    } for _, a in need_enrichment.iterrows()]

    _ENRICH_SYS = ("You fill in missing legal names and email domains for donor accounts "
                   "in a CRM. Answer only with the JSON array asked for.\n"
                   + llm_utils_rule())

    prompt = f"""For each entry below, fill in:
- legal_name: the full legal/official name of the entity (e.g. "Acme Capital Management LLC", "Sample Consulting Group", "Example General Insurance Company Limited"). For Individual type, just the person's likely full name. If you cannot determine confidently, return null.
- domain: the official email domain for that entity (e.g. "acmecapital.com", "sampleconsulting.com", "examplegeneral.com"). For Individual type, return null. If unsure, return null.

Be conservative. Better to return null than guess wrong. Context: these are donors or fundraising prospects for Avanti Fellows, an Indian education non-profit. Many of these are Indian/India-based entities or Indian subsidiaries of multinationals.

Input (JSON list):
{json.dumps(items, indent=2)}

Output ONLY a JSON array of objects with keys: account_id, legal_name, domain. No preamble, no code fences."""

    import llm_utils

    # Was a direct Anthropic() client gated on have_api_key(), which meant this step
    # printed "no ANTHROPIC_API_KEY — skipping enrichment" and did nothing on prod —
    # the same silent-skip that left reconcile (step 7f) dead for 70 days. It is masked
    # today only because SKIP_REBUILD=1 skips step 6 on prod for an unrelated reason.
    # Routed through llm_utils like every other prompt: Gemini via the metadata SA,
    # with the transient retry and sibling-model fallback that live in gemini_complete,
    # and stubbed by AVANTI_FAKE_LLM so it never reaches the network in tests.
    if not llm_utils.gemini_available():
        print("[enrich_accounts] Gemini not configured on this host — skipping enrichment")
        accounts.to_parquet(datastore.path("accounts"), index=False)
        return
    print("Calling Gemini to enrich...")
    raw = llm_utils.llm_complete(_ENRICH_SYS, prompt, max_tokens=8000)
    # parse_json_list is the house parser: returns [] on an unreadable reply but PRINTS
    # first, where the old bare json.loads would raise and kill the step.
    enriched = llm_utils.parse_json_list(raw, tag="enrich_accounts")
    if not enriched:
        print("[enrich_accounts] no usable enrichment returned — writing accounts unchanged")
        accounts.to_parquet(datastore.path("accounts"), index=False)
        return
    print(f"Got back {len(enriched)} enriched entries.")

    enriched_map = {e["account_id"]: e for e in enriched}
    for idx, a in accounts.iterrows():
        e = enriched_map.get(a["account_id"])
        if not e:
            continue
        if _blank(accounts.at[idx, "domain"]) and e.get("domain"):
            accounts.at[idx, "domain"] = e["domain"]
        if _blank(accounts.at[idx, "legal_name"]) and e.get("legal_name"):
            accounts.at[idx, "legal_name"] = e["legal_name"]

    accounts.to_parquet(datastore.path("accounts"), index=False)
    print(f"\n✓ Wrote accounts.parquet with legal_name + domain")
    print(f"  domain filled: {(~accounts['domain'].map(_blank)).sum()} / {len(accounts)}")
    print(f"  legal_name filled: {(~accounts['legal_name'].map(_blank)).sum()} / {len(accounts)}")


# === build_finance.py ===
"""Ingest read-only finance tables from the budget workbook CSVs.

  cashflows     long form of the wide monthly columns on the grants WIP tab:
                Funds_Expected_* / Budgeted_Spend_* / Cash_Balance_*
                → one row per (grant, month, kind, amount).

These are a separate input from the donor/account list — finance modelling
stays in the budget workbook. The transforms are pure (no network), so they
unit-test directly.

`budget_lines` used to be built here too, re-read nightly from the "Consolidated
Budgets" sheet tab. That tab was the FY2026-27 budgeting input and was LOCKED on
31 March 2026, so the nightly re-read presented a frozen March snapshot as a live
record — and `budget_feed` shipped it onward as each grant's Committed. The read
was removed on 2026-09-16 (CRM/budget contract rule 2: the budget app owns line
items). The TABLE stays, frozen at its last build and stamped
`source='sheet-fy27-lock'` by `webdb._migrate_freeze_budget_lines`, because it is
still the record of what FR authored for FY27 — it is simply never refreshed
again. Nothing re-reads the tab; there is deliberately no flag to turn it back on.
"""

GRANTS_CSV = "donor_budget.csv"

# Wide monthly column families on the grants WIP tab → cashflow "kind".
CASHFLOW_FAMILIES = {
    "Funds_Expected_": "expected",
    "Budgeted_Spend_": "budgeted_spend",
    "Cash_Balance_": "balance",
}
IDENTITY_COLS = ["Grant Code", "Donor Code", "Name of the Donor", "Grant Name"]
_MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}


def _num(x) -> float:
    if x is None or (isinstance(x, float) and pd.isna(x)):
        return 0.0
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).replace(",", "").replace("₹", "").replace("$", "").strip()
    if s in ("", "-", "–", "—"):
        return 0.0
    try:
        return float(s)
    except ValueError:
        return 0.0


def month_key(label: str) -> str | None:
    """'Apr 26' -> '2026-04'. Returns None if unparseable."""
    parts = str(label).strip().split()
    if len(parts) != 2:
        return None
    mon = _MONTHS.get(parts[0][:3].lower())
    if not mon:
        return None
    try:
        yy = int(parts[1])
    except ValueError:
        return None
    year = yy + 2000 if yy < 100 else yy
    return f"{year}-{mon:02d}"


def unpivot_cashflows(grants: pd.DataFrame) -> pd.DataFrame:
    """Wide monthly grant columns → long (grant identity, month, kind, amount).
    Zero/blank amounts are dropped to keep the table lean."""
    ids = [c for c in IDENTITY_COLS if c in grants.columns]
    rows: list[dict] = []
    for prefix, kind in CASHFLOW_FAMILIES.items():
        for col in grants.columns:
            if not str(col).startswith(prefix):
                continue
            label = str(col)[len(prefix):].strip()
            mkey = month_key(label)
            if not mkey:
                continue
            for _, r in grants.iterrows():
                amt = _num(r[col])
                if amt == 0.0:
                    continue
                row = {c.lower().replace(" ", "_").replace("name_of_the_", ""): r.get(c) for c in ids}
                row.update({"month": mkey, "month_label": label, "kind": kind, "amount": amt})
                rows.append(row)
    cols = [c.lower().replace(" ", "_").replace("name_of_the_", "") for c in ids] + \
           ["month", "month_label", "kind", "amount"]
    return pd.DataFrame(rows, columns=cols)


def _load_finance_grants() -> pd.DataFrame:
    """The grant/cashflow master. Live Google Sheet first (the team's source of truth,
    pulled daily by the pipeline), falling back to the checked-in CSV for offline/local
    runs or if the sheet pull fails."""
    try:
        import sheets_pull
        df = sheets_pull.fetch_grants_df()
        if df is not None and not df.empty:
            df.columns = df.columns.str.strip()
            print(f"[build_finance] pulled {len(df)} grant rows from the live sheet")
            return df
    except Exception as e:  # noqa: BLE001
        print(f"[build_finance] live sheet pull failed, using CSV: {type(e).__name__}: {e}", file=sys.stderr)
    grants = pd.read_csv(datastore.source(GRANTS_CSV))
    grants.columns = grants.columns.str.strip()
    return grants


def run_build_finance():
    wrote = []
    try:
        grants = _load_finance_grants()
        cf = unpivot_cashflows(grants)
        datastore.write(cf, "cashflows")
        wrote.append(f"cashflows ({len(cf)} rows)")
    except FileNotFoundError:
        print(f"[build_finance] {GRANTS_CSV} missing — skipping cashflows", file=sys.stderr)

    print(f"[build_finance] wrote {', '.join(wrote) if wrote else 'nothing'}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("step", nargs="?", default="enrich",
                    choices=["enrich", "finance"], help="which step to run")
    args = ap.parse_args()
    if args.step == "finance":
        run_build_finance()
    else:
        run_enrich_accounts()
