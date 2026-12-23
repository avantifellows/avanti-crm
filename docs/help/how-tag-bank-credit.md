# Tag a bank deposit to a donor

Money that lands in the bank arrives as an untagged credit. Tag it to the right account so it
counts toward that donor's giving — until you do, the CRM doesn't know whose gift it is.

![Bank Recon](img/bank-recon.png)

## Steps

1. Open [Bank Recon](page:view-bank-recon) → the **deposits** view (one row per credit).
2. Find an **untagged** deposit — it shows a **+ Tag account** button. Filter by amount or bank
   reference to locate it.
3. Click **+ Tag account**, search the account, select it.
4. Done — the credit shows on that account's giving-to-date.

## Adjustments

- A credit can't be divided between donors here. If one covers several, leave it untagged and tell a
  CRM admin who gave what.
- Record a **fee adjustment** (platform/processing fees) so the net attributed matches the budget
  expectation.

## Set a transaction's status (incl. "not a donation")

Every bank credit has a **status** — you just change it. Each row has a small **status dropdown**:
Untagged · Individual · Workplace-Match · Institution · Reimbursement · Reconciliation · Revenue ·
**Not a donation**.

- Pick a **non-donation** status (Reimbursement / Reconciliation / Revenue / Not a donation) — saves
  in place, no donor needed. Use **Not a donation** for noise like a refund or a $0 Gusto ACCTVERIFY.
- Pick a **donation type** (Individual / Workplace-Match / Institution) — the Tag dialog opens so you
  attribute the donor (or use the **+ Tag account** button directly).
- Changed your mind? Just pick a different status. Non-donation statuses never count toward giving or
  get a receipt. (Editors only.)

## "Likely: …" — a suggested donor (AF USA)

An untagged AF USA bank credit may show a blue **Likely: <name>** chip beside it, in both
Transactions and Bank deposits. The CRM looks for who sent it in two places:

- **the accountant's weekly donation report** (the Monday "Donation receipt report" email from
  Numera), which lists each credit with the donor's name. It is read when an admin runs
  [the search](page:search-email-paperwork), and
- **the Virtual Office cheque scans**, which give the cheque's payer and, for a DAF cheque, the
  person who recommended the gift. These are read twice a day.

It needs the same amount, to the cent, and a date close to the credit's. It then looks the name up
among your accounts, so a fund named "The Meera Shah Family Fund", or a DAF cheque recommended by
Meera Shah, points to Meera Shah's account. A DAF sponsor or giving platform (Fidelity Charitable, Schwab,
PayPal) is never suggested as the donor.

- **Click the name** to open the Tag dialog with that account already picked and the evidence
  written in the reason. Check it, change it if it's wrong, and press Tag. Nothing is tagged
  until you do.
- **Click ↗** to open the evidence: the report email or the cheque scan.
- **(no account yet)** means the evidence names someone who has no account. Search for them, or
  create the account, before tagging.
- **Amber with ⚠** means the report and the cheque scan name different people. Open both before
  you choose.
- **✕** is for a suggestion that names a sponsor, community foundation, bank or platform instead
  of the person. It opens the **never-a-donor names** list with that name ready to add; save,
  and that name is never suggested again. The list is also on **Settings & cleanup →
  Never-a-donor names**, where any editor can add or remove names. A name matches when its words
  appear in the report or cheque name ("Example Charitable Foundation" also catches "The
  Example Charitable Foundation Inc"). The list only affects these suggestions, never a
  receipt.

The suggestion names who sent the money, not what it is: a reimbursement that the report lists as
a donation will still get a suggestion. Use the status dropdown for those as usual. In tests on
the past year, about half of the untagged credits got a right suggestion and one in 57 got a wrong
one, so always check.

## Match before you tag

Confirm it's really that donor — check the **bank reference**, **amount**, and **date** against
what you expect. A wrong tag misstates a donor's giving.

## Watch out

- Tag to the **right entity** — a USD platform credit belongs to the AF USA account, not a
  same-named India one.
- If a donor's giving looks low, their latest deposit is probably still sitting untagged here.

## Tip

Prefer to be walked through it? Run the **"Tag a Chase bank credit"** Guided tour in the Learn
index.
