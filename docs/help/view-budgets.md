# Budgets

The donor budgets Fundraising authored for FY2026-27, shown as **a card per grant** (with a "By line
item" tree as the alternate view). You **tag each line item to a canonical expense head** right in
this view, and it flags where the Budget-Dashboard projection disagrees with a grant's cost-centre tag.

> 🔒 **This page is a frozen snapshot.** The amounts are the team's "Consolidated Budgets" sheet tab
> **as it was locked on 31 March 2026**. Since 16 September 2026 the CRM no longer re-reads that tab,
> and no longer sends these lines to the Budget app. What a donor is **committed** to *today* lives in
> the Budget app — read it on the grant page's **Line-item budget** card.

## What it's for

Every grant's budget is a set of **line items** ("Centre teachers (6)", "Chromebooks", "Auditors
fee…") with a total and a quarter split. Those raw lines are messy and donor-specific, so each is
mapped to one of **24 canonical expense heads** (Salaries - Teachers, Books and Materials, Travel &
Accommodation…). That lets you answer "how much are we spending on teachers across all grants?" —
which the raw lines alone can't.

## Two views

Use the **By grant / By line item** toggle:

- **By grant** *(default)* — a **grid of grant cards**. Each card shows the grant name + code, the
  donor and owner, the **budget total** and a Q1–Q4 split, and a ⚠ flag if the projection disagrees.
  **Click a card** to open that grant's budget in a **drawer**: a table of its line items with the
  **head-tag** dropdown, Total · Q1–Q4, P/NP and owner. The card grid stays behind it — close the
  drawer to pick another grant.
- **By line item** — the **expense head → grant → line items** tree. Start from a canonical head's
  total across *all* grants, click to open which grants make it up, then the individual lines. Use
  this to answer "how much on teachers across every grant?".

## Tagging a line to an expense head

On every **line-item** row there's a **head tag** dropdown. Pick the canonical head the line belongs
to; it saves immediately and the line re-groups under that head. An **amber ●** marks a line that's
**unmapped** or was only auto-guessed — those are the ones worth checking.

- The tag is seeded by a keyword guess and is **editable** — your choice sticks and is never
  overwritten by a re-guess.
- The tag keys on the **line-item text**, so tagging "Centre teachers (6)" sets it for every grant
  that uses that exact line.

## How to use it

1. Open **Finance → Budgets**.
2. **By grant** shows the cards — click one to open its lines in the drawer. **By line item** is the tree.
3. **Search** filters across donor / grant / line / head (it filters the cards too); the
   **reconciliation** dropdown isolates flagged lines.
4. Fix any **amber ●** line by picking its expense head from the dropdown.
5. **CSV** exports every budget line (flat).

## Reconciliation against the Budget-Dashboard projection

The Budget Dashboard exports a **projection** — one row per *cost centre × expense head × line item ×
employee × grant*, already tagged with the grant it funds and one of **24 canonical expense heads**.
The CRM ingests it (see [below](#where-the-numbers-come-from)) and uses it to **cross-check** each
grant against its CRM cost-centre tag. **The CRM is the source of truth** for which cost centres a
grant funds — the projection is an import that should *agree* with it, so any disagreement is flagged,
never silently adopted.

A **⚠** next to a grant in the Budgets list means one of:

- **Absent from projection** — the grant has a donor budget here but **no allocation** anywhere in the
  projection. Tag its spend in the Budget app so it can be reconciled.
- **Cost-centre mismatch (forward)** — the projection spends the grant's money on a **physical centre**
  (a JNV/EMRS CoE, a Nodal, a PMU, a city foundation) that the grant is **not tagged to** in the CRM.
  Fix the grant's cost-centre tag or the Budget-app allocation.
- **Cost-centre mismatch (inverse)** — the grant **is** tagged to a physical centre that has **zero**
  projection spend.

Only *physical / program* centres are reconciled: the projection legitimately spreads **shared-service**
cost (Finance, HR, Tech, CEO Office, Academic Product…) across every grant, so checking those would
flag almost everything. Hover the ⚠ for the specifics, or use the **Reconciliation** filter
(**Flagged only / Absent from projection / Cost-centre mismatch**) to isolate them.

The same breakdown appears per grant on the [grant page](page:view-grant-detail) as a
**Budget-Dashboard projection** card (allocation by expense head and by cost centre, with the flags).
**↻ Refresh projection** (top of the view) pulls the latest projection and rebuilds the flags.

### How fresh are the projection numbers?

Under the heading, the Budgets view (and the projection card on each grant) says where the numbers
came from:

- **"Live pull from the Budget app · 2h ago"** — fetched straight from the budget app. Current.
- **"⚠ Hand-exported dump · 28 days old"** — someone downloaded a CSV from the Budget Dashboard on
  that date, and nothing has changed since. Cost centres created after that export are simply
  **missing** from the CRM's view of the projection — not mis-matched, absent — so a grant can look
  clean or flagged for no better reason than the dump's age. When you see the ⚠, re-export before
  acting on a flag.

**↻ Refresh projection** tries the live pull first and falls back to re-reading the dump, and the
toast tells you which one it got — so "No live pull — re-read the hand-exported dump" means the
numbers are as old as they were. If the pull can't be reached, the previous numbers stay exactly as
they were; a failed refresh never blanks the projection.

Since **8 September 2026** the Budget app serves both of these live, so the projection and the
cost-centre budgets refresh themselves nightly. Two consequences worth knowing:

- **"⚠ Hand-exported dump" now means the live pull failed** — a wrong API key, or the Budget app
  unreachable — rather than "not built yet". It's worth telling someone.
- **The live numbers are bigger than the old dump's, and they move.** The projection is around
  ₹55 Cr where the last hand-export said ₹52.5 Cr, and it changes whenever finance edits a budget.
  That is the feed working. Check the source line before reading anything into a change.

## Where the numbers come from

The data is the **"Consolidated Budgets"** tab of the FY26-27 cash-flow Google Sheet **as it stood
when that tab was locked, 31 March 2026**. It was pulled nightly until 16 September 2026; it is not
pulled any more, and the rows are stamped `sheet-fy27-lock` to say so. Amounts are in **INR**. The
**cost head** is the sheet's *Avanti Line Items* column. The **owner** is the budget owner of the
grant's **cost centre(s)** (from the cost-centre budget), resolved to the team member; a grant that
spans several cost centres lists each owner.

The **projection** behind the reconciliation is a separate export — the Budget Dashboard's cost-centre
**Download CSV** (`export.csv`), a *monthly* per-line allocation (≈₹44M for FY26-27, vs the ≈₹532M
annual cost-centre budget) that is already grant- and expense-head-tagged. It loads into the
`budget_projection` table. The CRM can now fetch it **directly from the budget app** over a shared
token — live since 8 September 2026, which is what removed the manual step. A hand-exported CSV dump
in `data/sources/` remains as the fallback if the pull ever fails, hence the freshness line above,
which always says which of the two you're looking at. The **cost-centre annual budgets** behind
[Cost Centres](page:view-cost-centres) come the same way.

## This is the March plan, not what the donor is committed to now

The amounts on this page are the FR team's **Consolidated Budgets** sheet, frozen. The Budget app
keeps its *own* line-item budget per grant, and the two do not always agree: on the September 2026
export, 26 of the 38 grant codes they share matched to the rupee and **12 did not**, and the Budget
app carried **8 grant codes the sheet has never had** (₹8.5 cr of line-item budget, Citadel alone
₹6.0 cr). The Budget app's version is on each [grant page](page:view-grant-detail) as the
**Line-item budget** card.

**Which one is right?** For what a donor is committed to today, the Budget app — it is where budgets
are edited, and since 16 September it is the only side that changes. This page answers a different
question: what Fundraising planned for the year when the budget was set. Read it as history.

One consequence worth knowing. Until 16 September the CRM pushed these frozen lines into the Budget
app as each grant's *Committed*, and 13 grants ended up carrying **₹3.81 cr more Committed than the
CRM has funds for** — old FY26 carry-forward figures typed into the sheet. Cutting the feed stops it
getting worse, but it does **not** clean those 13 up: that has to be done in the Budget app.

**Editing** happens in the dedicated **Budget app** ([budget.avantifellows.org](https://budget.avantifellows.org)),
the single source of truth for line-item budgets, projections and actuals — this CRM view is read-only.
Use the **Edit in Budget app ↗** link here or on a grant page.

## The budget tool now pulls grants from the CRM

There's also an **outbound** link, the other direction from everything above. The Budget app's
**"Refresh Donors"** used to read the donor/grant list from a Google Sheet; it now pulls **live from
the CRM** instead. The CRM exposes a read-only feed of every **AF-India, Approved or Signed** grant —
account, grant code, amounts, cost centres, and the FR-authored budget line items — and the budget
tool imports from it. One direction only: the **CRM owns donor/grant identity and the grant budget**;
the budget tool owns finance's tagging and utilization.

What this means for **Fundraising**: keep grants accurate in the CRM, because the budget tool now
depends on them. In particular, set a real **[grant code](page:view-grant-detail)** on each grant
(e.g. `SMC-ALM`) — that's the stable key the budget side joins on. A grant with no code, or one still
in a pre-Approved status, won't appear in the budget tool. The feed is machine-to-machine (a shared
token, no UI); it doesn't change anything you click here.
