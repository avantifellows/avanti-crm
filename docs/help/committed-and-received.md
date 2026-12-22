# Committed and received (the grant's money)

The first box in the grant page's **Money** group, **Committed and received**, shows in one place
what a grant promised, what has arrived, what is still to come and when the funder agreed to pay
it. It replaces two older boxes: **Budget by year** (now *Amounts by year* in this one) and the separate **Disbursement schedule** (its rows are now in this box's table).

## The four figures

| Figure | Means |
|---|---|
| **Committed** | Every year's budgeted amount on the grant, over its whole term. A year's carry forward counts only when no earlier year holds an amount: otherwise it is that earlier year's money already, and counting it again would double it. |
| **Received to date** | The gifts linked to this grant that are in the bank, 80G-receipted ones included. A gift in another currency is converted at the CRM's fixed rate and the figure gets **≈**. Gifts still clearing show under it as *clearing*, not in the total. |
| **Pending** | Committed minus received. Beneath it, in red, how much of a payout whose date has passed is still not in. |
| **Scheduled** | The payouts in the schedule below, added up. When it falls short of Committed, a payout is missing from the schedule. |

Every figure here is worked out by the CRM; the page adds nothing up.

## Amounts by year

One row for each year that has money, with its **Budgeted** amount and its **Carry forward** as open
boxes. Type in a box and press **Tab** to go to the next one, or **Enter**: each box saves as you
leave it, and **Esc** puts the old amount back. Empty a box to clear that year.

- **+ Add FY** lists every year from FY21 to FY32 (**+ Add CY** on an AF USA grant). Pick one, before or
  after the years shown, and its row appears in order with the cursor in it. Years already shown are
  greyed out. A year you add and leave empty is gone the next time you open the page.
- A year before FY26 takes a budgeted amount only: the CRM keeps carry forwards from FY26 on, so that
  box reads *not kept*.
- **Available that year** is the figure **Giving** shows for the grant in that year.

The four figures, the total in the page header and the **Budget and utilisation** box update as soon as
an amount saves. If the CRM refuses a value (letters, say), it tells you why and the old amount comes
back. A flag that depends on the amount is checked again the next time the page opens.

## Payouts and gifts

The line under the heading says how much of the committed amount **has no payout yet**, or that the
payouts add up to more than was committed.

Payouts and gifts in one table, in date order (payouts with no date come last):

- **A payout row** is one payment the funder agreed to make: its date, amount, condition (*on
  signing*, *after the Q2 report*) and status (**Received**, **Part received**, **Due**,
  **Upcoming**). The date, amount and condition are open boxes: type, then **Tab** on or press
  **Enter** to save, or **Esc** to put the old value back. **×** removes the payout. How the status is worked out is on
  [Disbursement schedule](page:disbursement-schedule).
- **A gift row** (shaded) is a gift linked to this grant, with how it came in and its receipt.
- **+ Add payout**, under the table, opens a new row with the amount that has no payout yet filled
  in. Change it if this payout is only part of that, add the date and the condition, and press
  **Enter** or **Save**. Nothing is saved until you do; **Cancel** or **Esc** drops the row.

## Link a gift

A payout reads **Due** until a gift covers it, and most older gifts are not linked to their grant
yet. **Link a gift ▾** lists this account's gifts that are tied to no grant. It is above the table
whenever there is a gift to link, whether or not the grant has payouts, and on each unpaid payout
row, where the gift matching the payout's amount comes first. Picking one links it to the grant: it then counts as received
here, and stops counting as the account's own giving on the account page and on Giving.

To undo a link, click **×** on the gift's row: the gift stays on the account.

You can do the same from the [account page](page:view-account-detail): the **Donations** table has a
**Grant** column, with **Link to a grant ▾** on a gift tied to none and **change** on a linked one. A
gift can only pay a grant of the same account and the same entity.

**Gifts not linked to a grant →**, under the table, opens a list for finance of every gift that
could belong to a committed grant: from an account with a committed grant of the same entity, dated
inside the grant's term, and tied to no grant. Each row names the grants it could pay, with a
**Link** button. Not every gift belongs to a grant (an account's own giving stays unlinked on
purpose), so the list is a worklist, not a rule.

## Link a receipt

A gift with no receipt shows **Link a receipt ▾**:

- **Pick a scanned receipt** lists the receipts in the archive that no gift links to yet, from the
  gift's year and the next. The ones whose file name or 80G record names the gift's amount or the
  account come first, with what matched; the rest are under *Show the other N*. Pick one and click
  **Link this receipt**.
- **Upload a receipt** takes a PDF or a photo (up to 15 MB), files it in the archive's folder for
  the gift's year, and links it.

Which folders count as the archive:

| Entity | Archive |
|---|---|
| AF India | The 80G receipts folder on the Finance drive, its year folders (*FY 2026-27*) and their *Unmatched* subfolder |
| AF USA | The donation receipts folder on the AF USA drive, its year folders (*2026*) |

A gift that already has a receipt shows **Receipt ↗**, which opens it. Linking or uploading never
creates or changes a gift: gifts are recorded on [Bank Recon](page:view-bank-recon).

## Related

- [The grant page](page:view-grant-detail) · [Disbursement schedule](page:disbursement-schedule) ·
  [Received, Committed and Outstanding](page:received-vs-committed) · [Receipts](page:receipts) ·
  [Bank Recon](page:view-bank-recon)
