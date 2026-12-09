# QuickBooks Online — AF USA setup & historical import

This folder builds the QuickBooks Online (QBO) starting data for **Avanti Fellows USA**
from the CRM. It does not touch the web app (`server.py` / `Preview.html`), so nothing
here appears in the CRM UI — but it lives in the repo so the work follows our PR/review
process, and because the **eventual goal is a live CRM↔QBO link** (see
[docs/CRM-QBO-SYNC.md](docs/CRM-QBO-SYNC.md)).

## Source of truth

Everything is generated from the CRM **`donations`** table (`entity='AF USA'`). That table
is already platform-ingested and bank-reconciled by the nightly pipeline — Benevity CSVs,
Stripe API, Fidelity/Bonterra/Crowdrise, and Chase deposit attribution. We do **not**
re-derive any of that here; we select the canonical donor-attributed rows and map each to
a QBO income account + restriction class. Run `python3 qb/build_import.py` to regenerate
(reads `data/local/crm.sqlite`, a prod snapshot — refresh with `./pull_snapshot.sh`).

## What gets imported — the giving ledger

Rule for a canonical gift (no double-counting):

```
tag_type IN ('Individual','Institution','Workplace-Match')
AND amount_usd > 0
AND account_id <> ''
```

`bank_deposit_id` is intentionally **not** filtered: the 296 rows that carry one are the
attributed *children* of a Chase deposit (real Benevity/Stripe/Fidelity gifts). The
deposit *parents* are `tag_type='Bank-Deposit'` (account cleared) and are excluded by the
tag filter — so children count once, parents never. "Reconciled" in the CRM means every
bank credit's sum ties; it does **not** mean every row names a donor.

## Reconciliation (full history 2011–2026)

```
All AF USA donation rows        594   $4,557,871
──────────────────────────────────────────────
GIVING LEDGER (imported)        445   $4,097,414   sales_receipts.csv
Bank-Deposit parents (excluded)  68   $  380,522   aggregators; children counted above
Recon / Reimb / Revenue / PP     79   $   78,787   fees, CD transfers, ACH returns, $25k Deloitte
Unmapped giving (no account)      2   $    1,146   Sample Securities $146 + Remote Deposit $1,000
```

## Mapping rules (all from CRM tags, no name-guessing)

**Income account** ← `tag_type` + `accounts.type`:

| CRM | QBO income account |
|---|---|
| `Workplace-Match` | 4050 Matching Gifts |
| `Institution`, acct.type=Corporate | 4030 Corporate Contributions |
| `Institution`, else | 4010 Foundation & Institutional Grants |
| `Individual`, acct.type=Corporate | 4030 Corporate Contributions |
| `Individual`, online platform / Platform / Anonymous | 4040 Online Giving |
| `Individual`, else | 4020 Individual Contributions |

**Restriction class** ← the donor's AF USA grants (`grants.account` join). Restricted only
when a grant_name matches a real programme earmark (CoEs, Girls in STEM, Wise Interventions,
Big bets, Breakthrough, Nodal, Pramiti, National Talent, Scholarship); an `Unrestricted`
grant wins; everything else defaults Unrestricted. This is the QBO **Class** dimension only
— net-asset tracking, editable post-import, and should be confirmed by the accountant.
Split: **$2.47M Unrestricted / $1.63M Restricted** (5 restricted donors).

## Files

| File | What |
|---|---|
| `build_import.py` | the generator (reproducible; mirrors the future API sync) |
| `chart_of_accounts.csv` | nonprofit CoA — import first |
| `exports/customers.csv` | 198 donors (Name, Type, CRM type, restriction, email) |
| `exports/sales_receipts.csv` | 445 gifts — the giving ledger |
| `exports/unmapped_review.csv` | 3 rows needing a human call before import |
| `docs/IMPORT-PLAN.md` | the staged import runbook (written after data sign-off) |
| `docs/CRM-QBO-SYNC.md` | the live API-sync design (later) |

## Known caveats (by design, not bugs)

1. **Cash-receipts log, not accrual.** Totals reconcile to the bank, not to the audited
   FS (which is accrual). QBO donor totals will differ from audited revenue by timing.
2. **3 review rows** (`unmapped_review.csv`): the $25k Deloitte FSA item (blank tag — gift
   vs reimbursement?) and 2 unattributed institutional deposits ($1,000 + $146).
3. **Restriction is best-effort** from grant names; confirm with the accountant.
4. **Corporate vs Foundation** split leans on `accounts.type`; a few corporates carry a
   placeholder type and land in 4010 — accountant can reclass.
