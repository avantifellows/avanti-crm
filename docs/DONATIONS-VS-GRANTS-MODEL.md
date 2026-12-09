# Donations vs grants: what each one means, and what to call it

Written 2026-08-31, before the India donor backfill lands. Every figure below was measured
against the live CRM that day.

> **Status, 31 Aug 2026 — both steps have shipped.** The audited-receipt backfill is applied to
> production (PR #469: 106 donations, ₹117.42 cr, 51 donors, reconciling to the rupee in every
> fiscal year). The double-count described below is **fixed**: `_giving_maps()` now returns
> `received`, `committed` and `outstanding` separately, and `giving` survives only as a
> deprecated alias equal to `max(received, committed)`. The rest of this note is the reasoning,
> kept as written.

## The problem in one sentence

The word "giving" names three different numbers in this app, and one of them **adds actual
cash to projected cash** — so a donor who has both a grant and a logged gift for the same
year is counted twice.

## What the code actually does today

`server._giving_maps()` (server.py:2018) builds two figures per account:

| figure | shown as | built from |
|---|---|---|
| `lifetime` → `total_giving` | "Giving to date" on the Accounts list + account page | **donations only**, all time, keyed by currency. Grants never enter it. |
| `giving` | "Giving" (current period) | donations dated in the current period **plus** the grant's `fy26_amount` (AF USA) or `fy27_amount` (AF India) — **added together** |

And the **Giving page** itself is a third thing again: it lists *grants*, filtered by a
FY/CY period picker (Preview.html:2029).

So the same word means actual-cash-lifetime in one place, actual-plus-projected-this-year in
another, and a grant list in a third.

### The double-count is real, and currently latent

One live account today has both a logged FY27 AF India gift and an FY27 grant amount:

| account | logged donations FY27 | grant `fy27_amount` | what the Giving figure reports |
|---|---:|---:|---:|
| Avanti Fellows USA (AF USA) | $250,000 (2 wires, 22 + 24 Apr 2026) | ₹5,50,90,350 | both, summed → ≈ $913,739 |

Those two wires *are* part of the projected transfer. The projection says the money is coming;
the donations say it arrived; adding them books it twice — about $250k of overstatement on one
account.

It is latent only because **AF India barely logs donations yet**. That is the asymmetry:

| | donation rows | earliest gift | accounts | grants | grants w/ FY27 money |
|---|---:|---|---:|---:|---:|
| AF USA | 503 | 2012-01-25 | 220 | 58 | 7 |
| AF India | 184 | **2020-11-12** | 83 | **198** | **63** |

AF USA is donation-led and its 58 grants are a thin institutional layer over 14 years of
receipts. AF India is the mirror image — the grants table carries the money and donations
are a 2020-onward trickle. Which is exactly why the US model already works and the India one
does not.

### How empty the India side actually is

Checked against the live CRM: of the 24 largest AF India donors that **already have accounts**
— Sample Hardware, Sample IT, Example Bank, Sample Insurance, Sample Consumer, Sample Motors, Acme Trust, USAID, Sample Securities, Sample Strategy,
Sample Consulting, Sample Engineering, Example Tech, Safari, Sample Logistics, Fidelity, Sample Health and the rest — the
number with even one logged AF India donation row is:

**Zero. Not one of them. Not a single rupee.**

So the gap is not 24 missing donors. It is the whole receipt history:

| | amount |
|---|---:|
| Audited AF India receipts FY19–FY25 | ₹131.38 cr |
| less the two audited aggregate lines (not donors) | −₹10.30 cr |
| less Avanti Fellows USA intra-group transfer | −₹3.69 cr |
| **backfillable donor receipts** | **₹117.39 cr across 51 donors** |
| — of which donors with no CRM account at all | ₹13.79 cr (24 donors) |
| — of which donors **with** an account and no gifts | **₹103.60 cr** (27 donors) |

Sample Health is the case in miniature. The account exists. A grant exists —
`SAMPLEHE-FY2223`, "Project Udaan… NEET Test Prep for 40 JNV students", marked *Grant
Complete / Ended*. Every one of its `fyNN_amount` columns is **blank**. And there is no
donation row. The audit says ₹10,80,000 arrived in FY2022-23. In the CRM that money does not
exist in either table — the grant records that something happened, and nothing records what.

This is the argument for the model in one example: a grant is a document, and a document with
no receipt behind it is not a record of money.

## The model, stated precisely

Your framing is right; making it exact:

- **A donation is a receipt.** Cash arrived: date, amount, currency, payer. An immutable
  historical fact. Individuals and institutions both have them. This is the **only**
  honest source of truth for history.
- **A grant is the instrument** — the agreement the money comes *under*. Institutional only;
  individuals have none. Its `fyNN_amount` columns are a **plan**, not a fact.
- One grant has many donations. A donation may point at a grant (money drawn under that
  agreement) or at nothing (an individual gift, a one-off).

So per account, per FY, there are three numbers and they must never be conflated:

```
Committed   = Σ grant fyNN_amount        (the promise)
Received    = Σ donations in that FY     (the cash)
Outstanding = Committed − Received       (still to come)
```

**Never `Committed + Received`.** That is the current bug.

This is not a novel scheme — it is the standard grants-management triple, and it is the same
shape as the audited "Project Grants" schedule (opening → movement → closing) that
`gs://avantifellows-avanti-crm/local-state/repo-scrub-2026-12/docs/RESUME-2026-08-31-donor-ledger.md` already identified as the model worth copying. The audit
has been keeping this ledger correctly for six years; we are rebuilding what it already does.

## What the Giving page should show

Anchor on **Received** for closed years and **Committed** for the open one. The data makes
this urgent rather than tidy — the current grant-anchored history is wrong by crores in both
directions:

| FY | Giving page today (Committed) | Audited (Received) | error |
|---|---:|---:|---:|
| FY21 | ₹7.20 cr (5 grants) | ₹5.79 cr | **overstates ₹1.41 cr** |
| FY22 | ₹15.64 cr (9 grants) | ₹23.55 cr | **understates ₹7.91 cr** |
| FY23 | ₹19.79 cr (10 grants) | ₹24.11 cr | understates ₹4.32 cr |
| FY24 | ₹26.31 cr (11 grants) | ₹26.86 cr | −₹0.55 cr |
| FY25 | ₹34.55 cr (21 grants) | ₹34.34 cr | +₹0.21 cr |

It converges only at FY24–FY25, where CRM grant coverage finally caught up with the audit.
Everything earlier is fiction — and it is fiction in both directions, so no blanket correction
factor helps.

Three qualifications on the rule:

1. **The open year shows both.** Committed is the anchor, Received is progress against it,
   Outstanding is the gap. Anchoring the open year on Committed alone hides what has actually
   landed mid-year.
2. **Closed years keep Committed as a secondary figure.** `Received < Committed` on a closed
   year is a **shortfall** — money promised that never arrived. FY21 is exactly that case.
   Anchor on Received, but do not discard Committed or the signal disappears.
3. **The flip must key off whether actuals exist for that year, not a date literal.** The
   windows in `_giving_maps()` are hardcoded (`2026-04-01`, `2027-03-31`) and go stale
   silently every April.

Donors with no grant — every individual, and the whole historical backfill — simply have no
Committed figure. Received is the only number, and that is correct, not missing.

### Ordering, again

Flipping the anchor **before** the backfill lands makes every past AF India year read **₹0**,
because there is not one India donation row to anchor on. The page would get dramatically
worse before it got better. Backfill first, then flip, then logging.

## Nomenclature

Retire "giving" as the name of a *number*. Keep it only as the name of a *page*.

| today | proposed | means |
|---|---|---|
| `total_giving` / "Giving to date" | **Received (lifetime)** | all cash ever, from donations |
| `giving` (current period) | split into **Received (FY)** and **Committed (FY)** | never one blended figure |
| — | **Outstanding** | Committed − Received |
| Giving page (grants list) | **Commitments** | it lists grants; say so |

"Pipeline" already means pre-commitment grants and should keep that meaning.

## What this means for the historical backfill

1. **The 33 backfill rows go into `donations`.** That is what makes *Received (lifetime)*
   true for AF India back to 2011 — today it is blank before Nov 2020.
2. **Do not create grants for these donors.** We hold no agreements for them. A grant row
   invented to carry a historical amount is a phantom commitment that will read as money
   still expected.
3. **The backfill cannot trigger the double-count.** Every row is FY25 or earlier, and
   `giving` only inspects CY26 / FY27. So it is safe to land *before* the fix.

## Sequencing — this is the part that matters

The backfill is safe today. But it is the first step of a programme whose *second* step is
dangerous if taken in the wrong order:

1. **Backfill history into `donations`** — safe now, fixes lifetime, touches nothing current.
2. **Fix `_giving_maps()` to stop adding actual to projected** — replace the `+` with the
   Received / Committed / Outstanding split.
3. **Only then log India donations at volume** (the budget-tool integration).

### Manual logging does not buy time (decided 2026-08-31)

India donations will be logged **by hand for now**, with the budget tool wired in later.
That does not defer step 2 — it starts it. The double-count does not care how a donation
row got there: the moment somebody hand-enters an FY27 AF India gift for a donor that has
an FY27 grant amount, that account's Giving figure counts the money twice. 63 India grants
carry FY27 money today, spread across **51 accounts** — so 51 accounts are one manual entry
away from it.

So the honest ordering under a manual regime is: hand-entered gifts are safe against any
account with no FY27 grant, and every gift against one of those **51** silently inflates
until `_giving_maps()` is fixed. Fixing it is a small change — splitting one `+` into two
reported figures — and it should land before manual logging becomes routine rather than
after someone reconciles a donor report against it.

Do 3 before 2 and **every India donor with a grant starts double-counting at once** — 63
accounts carry FY27 grant money today. The current single-account error becomes systemic.

## Two smaller things found on the way

- The period windows in `_giving_maps()` are **hardcoded date literals** (`2026-01-01`,
  `2026-04-01`, `2027-03-31`). They need editing every year, and silently report zero
  current-period giving when they go stale. Worth deriving from the clock.
- `Example Family Fund` exists only as an AF **USA** account while carrying an AF India
  audited receipt — the same entity behind the unexplained `MAR` gap (₹1.26 cr MIS spend vs
  ₹48.6 L audited utilisation). Entity-straddling donors have no representation in this model
  yet, and the AF USA → AF India transfer is the general case of it.
