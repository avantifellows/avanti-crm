# Disbursement schedule

When a grant's funder is due to pay us, and how much. Every grant has its own schedule, one row per
expected payout. Until December 2026 this lived only in the wording of the agreement ("50% on
signing, the balance after the half-yearly report"). The schedule puts those payouts where the team
can see them and act on them.

## Where it is

On [the grant page](page:view-grant-detail), in the **Committed and received** box at the top of
the Money group. Since 21 Dec 2026 the payouts share one table with the gifts linked to the grant,
in date order, under four figures: committed, received, pending and scheduled (see
[Committed and received](page:committed-and-received)). Each payout row shows:

- **Due**: the date the payout is due. It can be blank when the agreement ties the payout to an
  event and not a date (*on signing*, *after the Q2 report*). The condition then goes in the note.
- **Amount**: in the grant's currency.
- **Condition / note**: what has to happen first, or anything else worth knowing.
- **Status**: worked out by the CRM, never typed in (see below).
- **Received on**: set this by hand when the money came in and no gift linked to the grant shows it.

The table's **Total** row sets the payouts scheduled against what the grant has committed over its
whole term. When they don't match, a payout is usually missing or the yearly amounts need fixing.

Hover a row to see where it came from (for example *MoU 2026-27, cl. 5*) and who changed it last.

## Status

| Status | Means |
|---|---|
| **Received** | The money is in. Either the gifts linked to this grant cover this payout, or someone set *Received on*. |
| **Part received** | The linked gifts cover some of this payout, not all of it. |
| **Due** | The due date has passed and the money is not in. |
| **Upcoming** | The due date is still ahead, or there is no date. |
| — | Due before 1 April 2026 (FY27). Older payouts are not reconciled, so they carry no status and no gift is counted against them. Set *Received on* if you want one marked. |

Each linked gift first pays the payout of the same amount, the one due nearest the gift's date, so an 80% *on signing* payment lands on the *on signing* row even though that row has no date. A gift that matches no payout's amount is counted against the remaining payouts in order, oldest first. A gift is *linked* to a
grant when it is tagged to it on the account page, the grant page or Bank Recon (or through Claude). Most older gifts are not linked yet,
so a payout can read **Due** when the money has in fact arrived: link the gift with **Link a gift ▾**
on the payout's row, or set *Received on*.
A gift in another currency is converted at the CRM's fixed rate, and the line under the table says
*approx.*

## How to use it

- **Add a payout**: click **+ Add payout** under the table. The new row starts with the amount that has
  no payout yet; change it if need be, add the date and the condition, then press **Enter** or
  **Save**.
- **Change a payout**: type in its date, amount or condition box, and press **Tab** or **Enter** (or
  click away). **Esc** puts the old value back.
- **Remove a payout**: the **×** at the end of the row. It is kept in the change log.

Amounts accept commas and currency signs: *5,00,000*, *₹5,00,000* and *500000* are the same.

## From Claude

Claude can read a grant's schedule and change it through the CRM connector. Because these are
amounts of money, Claude first shows you the exact change with a confirmation phrase, and makes the
change only once you have confirmed that exact phrase, the same way it changes a grant's yearly
amounts. Filling an empty schedule from the agreement is one confirmation for the whole schedule.

## Watch out

- The schedule is what the funder agreed to pay, not what the bank shows. What came in is on
  [Bank Recon](page:view-bank-recon) and in the grant's linked gifts.
- Take a schedule from the signed agreement or grant letter, not the proposal.

## Related

- [Committed and received](page:committed-and-received) · [The grant page](page:view-grant-detail) · [Received vs committed](page:received-vs-committed) ·
  [MoU status and utilised](page:mou-status-and-utilised) · [Bank Recon](page:view-bank-recon)
