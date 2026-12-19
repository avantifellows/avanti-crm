# MoU status and utilised amount

Two fields on every grant that used to live only in the fundraising team's sheets (the *Donor MoU
FY 26-27* sheet and the *Donor Utilisation Dashboard*). Both sit on [the grant page](page:view-grant-detail),
both are in the grant's **Edit** form, and both can be changed from Claude.

## MoU status

Where the grant's agreement stands, in one word:

- **Attached** — the signed MoU or grant letter is on file (put its link under Documents).
- **Draft** — a draft is going back and forth with the donor.
- **WIP** — expected but not drafted yet, or stuck somewhere (say where in the MoU summary).
- **No MoU** — there will not be one: the donor approved by email, does not need one, or the money
  is an AF USA → AF India transfer.
- **Blank** — nobody has said yet.

It is on the **MoU summary** card, top right: click and pick. The summary below it is for what the
MoU *says* (terms, restrictions, the reason there is no MoU); the status is just the state.

On [Giving](page:view-giving), **More filters → MoU status** finds, say, every committed grant still
on **Draft** or **WIP**.

## Utilised amount

How much of the grant has been **spent**, as of a date. Since 18 Dec 2026 the grant page's
**Budget and utilisation** section reads this from the Budget app (actuals from Tally, up to the last
closed month), so for most grants there is nothing to type. The hand-entered figure below is kept for
a grant the Budget app does not carry (no grant code, or an AF USA grant): there the section shows
**Utilised** (an amount, typed the way you type budgets: commas and ₹ are fine) and **as of** (the
date the figure is true on). Below them the CRM shows the percentage:

> **75%** of FY27 funds available

The percentage is the utilised amount divided by the **funds available** (budgeted + carry forward)
of the year the **as-of date** falls in, on the grant's own calendar: AF India's fiscal year
(April–March), AF USA's calendar year. Example: an AF India grant with ₹50 L budgeted and ₹10 L
carried into FY27 has ₹60 L available; ₹45 L utilised as of 30 Nov 2026 is **75% of FY27**. The same
₹45 L dated 15 Apr 2027 would be read against FY28 instead.

There is one figure per grant. When a new year starts, type the new figure and date over the old
ones; the change log keeps the history.

No percentage shows when the date is missing, or when nothing is budgeted for that year.

On [Giving](page:view-giving), hover a grant's name for its utilised percentage. Since 19 Dec 2026
it is the grant page's figure: the Budget app's actuals for a grant the daily pull carries, and the
hand-entered amount above only for a grant it does not, marked *entered by hand*. So Giving and the
grant page always show the same spend for a grant.

## Not the same as "Utilisation rule"

Under Classification, **Utilisation rule** (Full utilisation / Carry forward allowed) is the donor's
**spend policy**: must the money be used up in the period, or may it roll forward? It goes to the
Budget app. The utilised amount is what has actually been spent. A grant has both.
