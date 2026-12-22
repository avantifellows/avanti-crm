# The Accounts view

Your master list of donors and prospects — every funder the team tracks. It's the starting point
for most work: find a funder, open it, act.

![The Accounts list](img/accounts.png)

## What it's for

One scannable list of accounts with their derived **Stage** (Committed / Pipeline / Cultivation / Renewals /
Lapsed / Contact), **Funder type**, owner (FR POC), engagement score, lifetime received, location, and
the next action. The **Institutional / Individual** tabs split organisations from individual donors.

## How to use it

1. **Search** — the box matches the account name.
2. **Filter** — the **Filters** popover narrows by **Stage**, **Funder type**, **Account type**,
   entity, owner, location, **giving to date**, and more. Active filters show as chips; click a chip
   to clear it. *(Example: Stage = Cultivation + Owner = you → your live chases.)*
3. **Sort** — click a column header (e.g. Engagement, Next gift, **Lifetime received**).
4. **Lifetime received** — cash that has actually *arrived* from this account, all time. It is not a
   grant's promise: received, committed and lifetime are kept apart deliberately and are never added
   together. Sorting uses the USD figure so one order holds across currencies, while the cell shows
   the donor's own. *(This column was dropped once, when only about 1 account in 10 had a figure and
   it pushed the table sideways. That is no longer true — **349 of 597 accounts** carry one — so it
   is back, on the list where you pick who to approach.)*
5. **Open** — click a row for the account's detail page.
6. **Edit inline** — many cells (priority, etc.) edit straight from the row; see
   [edit inline](page:how-inline-edit).
7. **Add** — **+ Account** (top right) or the **+** quick-add.
   An account name can't contain a comma: a contact's accounts are stored as a comma-separated
   list, so "Sample Consumer (Foundation, GCPL)" would read as two accounts and never show its contacts. Use
   "·" or "/" instead, e.g. "Sample Consumer (Foundation · GCPL)".
   Two accounts can't share a name either, archived ones included and ignoring case: contacts,
   grants and tasks link to an account by its name, so a second account with the same name splits
   one donor's gifts in two. If the name is taken, open the existing account, or merge the two on
   [Duplicates](page:view-duplicates).
8. **Export** — **CSV** downloads the current filtered list.

## When to use it

- "Who do I owe a follow-up?" → filter Stage = Pipeline/Cultivation, Owner = you.
- "Which donors have lapsed?" → Stage = Lapsed; re-cultivate them.
- Pulling a list for a meeting → filter, then CSV.

## Funder type vs account type

Two columns/filters that sound alike and answer different questions:

- **Account type** — what the funder **is**: *Corporate / Foundation / Individual / Other*. Set on
  the account (inline in the page header), and it drives **receipt classification** — a Foundation
  account gets the confirmation letter, not a tax receipt.
- **Funder type** — what the **money** is: *CSR / Foundation / Individual / Award*. It is the
  **grant type**, rolled up from the account's grants, and it is the same value the
  [Giving](page:view-giving) page columns on. A **Corporate** account's grants are **CSR**.

A grant created without a type inherits it from the account type, so the two normally agree.
**Mixed** means the account's grants genuinely carry different types (a foundation that also made
a personal gift) — Giving lists that account once per type. A **—** means the account type implies
nothing (*Other*, or unset): set the type on the grant, or fix the account type.

## Watch out

- **Stage is derived** — you can't set it here; change the underlying ask (see
  [the pipeline](page:pipeline)). An account stuck at *Contact* just has no ask yet — use
  [Mark for outreach](page:how-mark-outreach).
- A funder appearing twice is probably a duplicate (a hand-added one + an email-discovered one) —
  merge them in [Duplicates](page:view-duplicates).

## What links here

The top **search (⌘K)** jumps to an account; [Bank Recon](page:view-bank-recon),
[Cost Centres](page:view-cost-centres), and grant pages all point back here.

## Related

- [The account page](page:view-account-detail) · [The pipeline & funnel](page:pipeline)
