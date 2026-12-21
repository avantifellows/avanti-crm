# Numbers, status colours and tables on a phone

The CRM writes every amount the same way, gives every grant status one colour for its stage, and
turns its tables into cards on a phone. This page sets out those three rules.

## How amounts are written

| Amount | Written | Example |
|---|---|---|
| ₹1 crore and more | crore, two decimals | **₹4.27Cr** |
| ₹1 lakh up to ₹1 crore | lakh, one decimal | **₹42.7L** |
| Under ₹1 lakh | in full, Indian commas | **₹45,000** |
| Approximate (converted from another currency) | **≈** and one decimal | **≈₹4.3Cr** |
| Dollars | millions and thousands, as before | **$1.25M**, **$280K**, **$1.3K**, **$950** |

- Rupees are never written in **K**. ₹45K is now ₹45,000.
- An amount just short of a crore is written in crore, not as 100 lakh: ₹99.97L becomes **₹1.00Cr**.
- A table of rupee amounts uses one unit throughout. If any amount in it is a crore or more, every
  amount of a lakh and up is in crore (**₹0.45Cr** beside **₹4.27Cr**), so you never compare a
  Cr figure with an L one. The grant page's **Line items** table works this way.
- **Money you edit in place** (a year's budget, carry forward, the utilised amount) shows the same
  way, **₹4.27Cr**, not 42706750. Click it and the field opens with the plain number, ready to
  change. What you save is the number you type. Copying a cell or exporting a CSV gives the plain
  number too.
- Percentages are whole numbers, and red over 100%.
- Flag sentences (*Budget mismatch: the Budget app commits ₹6.6L more than the grant holds*) and the
  Discord digests follow the same rule, so a figure reads identically everywhere.

## Status colours

Every grant status belongs to one of six stages, and each stage has one colour wherever the status
appears: the grant page, the account page, Giving and search.

| Stage | Colour | Statuses |
|---|---|---|
| **Cultivation** | grey | Qualified lead, Outreach made, In conversation, Concept note |
| **Pipeline** | blue | Sent, Renewal due, Final stages of approval |
| **Committed** | green | Approved, Signed |
| **Ended** | purple | Grant Complete / Ended |
| **Rejected** | red | Rejected, Deprioritized (and an award's *Not selected*) |
| **Paused** | amber | On hold |

A status added under **Settings → Lists** takes the colour of the funnel stage it is given there.
The colour for Paused is not final yet.

### Changing a grant's status

On the grant page, under **Details → Status**, the status is a menu in the colour of the grant's
stage. The menu lists every status under its stage's heading. Choose one and it saves at once.

Choosing **Rejected** or **Deprioritized** first asks why. Type the reason (*why they said no*, or
*why we are not pursuing it*) and press **Save**: the reason and the status are saved together, and
the reason appears under the status. Nothing is saved without a reason. **Cancel** leaves the status
as it was.

## Tables on a phone

On a screen narrower than 700 px, the grant page's tables (**Committed and received**, **Line
items**, **Documents**) turn each row into a card. The row's title comes first (a payout's due date,
a line item's or document's name), then its status, then one *label · value* line for each column,
with the row's buttons at the bottom. Nothing scrolls sideways. On a wider screen they are ordinary
tables.
