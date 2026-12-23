# Donor receipts (AF USA)

Generate and email a donor's tax receipt (or acknowledgement) from the **Receipts** view of
**[Bank Recon](page:view-bank-recon)** — no more manual letters.

## The right document, chosen automatically

The CRM picks the right document per gift (AF USA only):

- **Tax receipt** — for gifts AF received directly: **Stripe** (online card) and
  **direct deposits** (bank wires / checks). Carries the EIN and the IRS "no goods or
  services were provided" statement.
- **Acknowledgement (Benevity)** — for **Benevity** gifts. Benevity already issued the
  donor's tax receipt, so AF sends a thank-you only (no tax-deductible language) —
  issuing a second tax receipt would be incorrect.
- **Acknowledgement (DAF)** — for a grant recommended through a **donor-advised fund**
  (Fidelity Charitable, Vanguard Charitable, Schwab, Daffy, etc.). Not a tax receipt — the
  donor deducted their gift to the fund sponsor, not this grant. If you tag a Chariot bank
  credit by hand, check the type: **Auto** can pick a tax receipt, so set it to **DAF acknowledgement**.
- **Confirmation (Foundation)** — for a gift whose tagged donor **account type is
  Foundation**. A plain confirmation of the grant + thank-you. **No** tax-receipt
  language, no "goods or services", no deductibility statement — foundations don't need
  a receipt. Shows a green **CONFIRMATION** badge.
- **Nothing** — for aggregator bank deposits, AF India gifts, and platforms that issue
  their own receipt (Fidelity / other processors). These show no receipt action.

**The type is inherited but editable per gift.** Each gift's Receipt cell has a **type
dropdown** — it defaults to **Auto (inherit)**, which reads the type from the bank record
and the donor account (a *Foundation* account → confirmation; a DAF-routed gift → DAF
acknowledgement; and so on). Override it per gift for the edge cases: a foundation that
gave **through a DAF** (set *DAF acknowledgement*), a foundation you'd rather send a formal
*Tax receipt*, or a gift that should issue *No receipt*. After changing the type, hit
**Regenerate** to rebuild the PDF with the right template. Changing the type does not touch
an already-issued receipt until you regenerate, and a regenerate mints a fresh number in
the new series.

Both are signed **the AF USA director**.

## How to use it

Open Bank Recon → **Receipts** (AF USA). It lists every gift that gets a document from us,
whether or not it has been matched to a bank deposit yet. **Receipts are generated
automatically**: every six hours, after the money comes in and is matched, the CRM files the PDF
for every gift that has a donor and is in the bank, so sending is the only step left. It reaches
back to January 2025; every gift from 2020 to 2024 already had one. A gift marked
**platform-issued** (Benevity or Give Freely already receipted the donor) gets nothing from us
and isn't listed. **Donorbox and other Stripe gifts get our own receipt**: they are charged
through AF USA's Stripe, so AF is the donee, and Donorbox's own email isn't a proper receipt.

**Gifts on our own giving pages are receipted automatically (Dec 2026).** A gift made on
[the public giving pages](page:give-page) (/give, the $ general donate page, any $ fundraiser
page) gets its tax receipt by email within seconds of the card charge going through, each
monthly charge included, with the usual team copies. A **bank transfer** first gets a
**provisional receipt** (no copies): the gift, that it is clearing, and that the tax receipt
follows. The tax receipt then goes the moment the transfer clears. Nobody presses Send, and
they appear under **Sent**. A gift that isn't tied to a donor account (one made with an
@avantifellows.org address) gets nothing and isn't listed, as before. Skip a gift before it
clears and it isn't sent. If an email fails, the six-hourly money run tries again.

Three tabs:

- **Ready to send** — not yet emailed. (A gift tagged since the last run gets its PDF the moment
  you send it.)
- **On its way** — not in the bank yet (a cheque awaiting deposit, a bank transfer still
  clearing). It moves to the other tabs once the money lands.
- **Skipped** — not emailed, by choice (**Skip** on a row, or tick several and **Skip selected**;
  an optional reason is kept). The receipt is still made and filed, and stays on the donor's
  Giving page; it just isn't sent, and Verify sends doesn't look for it. **Unskip** puts it back.
- **Sent** — emailed from the CRM, or found in sent mail (below).
- **Void** — receipts that no longer stand: the gift was refunded, or re-tagged as not a gift
  (Reimbursement). This happens on its own: the receipt number stays on the gift so the
  sequence is accounted for, a PDF the CRM made is renamed **VOID …** in the receipts folder, and
  the donor's account log records the number and whether it had been emailed. **The donor is not
  told automatically**: if the receipt had gone out, finance decides whether to write to them. A
  receipt the team filed by hand is not renamed; the account log asks you to rename it. A partial
  refund stays a gift and keeps its receipt. **If a Stripe or Razorpay refund then fails** (a donor's bank can send
  one back up to 30 days later), the money is ours again: the gift goes back to the tag it had, the
  receipt stands again under the same number, and the account log says the donor **has not been
  repaid**, so someone can arrange it another way. Retagging a re-tagged row as a gift brings its
  receipt back too, on the next money run (every six hours).

**Not a gift: untag money that was tagged as a donation by mistake.** Some credits are matched to
a donor but aren't donations: a reimbursement paid back to us, a refund, a transfer. (In December
2026 a $16,888 credit from Acme Opportunity Foundation was a reimbursement and was sitting on
Ready to send.) Click **Not a gift** on its row (here, or on the row in Bank Recon → **All
transactions**, which is where a gift's link from Giving lands), pick **Reimbursement / refund** or **Not a
donation**, and say why; the reason is kept on the record and in the row's edit history. The
credit leaves the receipts list and stops counting toward that donor's giving. Your choice sticks:
the bank and platform pulls don't re-attach the donor. It works on every tab; on **Sent** it warns
you that the donor already has a receipt, which untagging doesn't recall. Any editor can do it. To
undo, open Bank Recon → **All transactions** and change the row's status (or **+ Tag account** to give
it a donor again).

Each row shows the document it gets, who it goes to, and **✉ Send** / **View**; **⋯** opens the
rest (Regenerate, the payment-method line, the receipt type). The receipt number is given when
the PDF is generated. If a gift's donor or payment line is corrected afterwards, **Regenerate**
under **⋯** rebuilds the PDF with the same number. Tick several and **✉ Send
selected** to send them in one go. The period picker (this year, since last year, all time) sets
which gifts are listed.

Sending emails the PDF **from `crm@avantifellowsusa.org`**, reply-to
`contact@avantifellowsusa.org`, to and cc as the row shows (below), and marks the gift **sent**.
Unless changed for an account, the copies go to the **Avanti team**: `grants@avantifellowsusa.org`,
`director@example.org`, `finance@example.org`, `ops@example.org`,
`owner@example.org` and `ceo@example.org`. An account whose copies were edited
under **Recipients…** keeps its own list.

**Both partners, by the name they go by.** When the donor's contact has a **partner** linked in the
CRM with an email, the partner is copied too, so a couple are thanked together. The email opens
with the name the donor **goes by** ("Dear Charu"), else their first name; the PDF itself keeps the
full name, as it is a formal document. An organisation, a family fund or a joint account ("Ramesh
Srinivasan & Mira Gill") is addressed by its full name and gets no partner copy.

**Who it goes to, and who is copied.** The **Goes to** column names the person and their
address, then who is copied ("cc Uday Iyengar, Avanti team") and where the To came from:

- **from the payment**: the address Stripe, Benevity or Donorbox gave with the gift;
- **automatic**: no address came with the gift, so the CRM used a contact on the account, the
  first one with an email;
- **set on the contacts**: someone chose it in **Recipients…** (below).

An account with more than one contact with an email (a couple, a family foundation, a company)
says **N contacts on this account** until someone has chosen. Click **Recipients…** to open the
popup for that **account**: each of its contacts gets **To**, **Cc** or **—**, and the **Also copy**
box holds the other copies, starting as the Avanti team; add or remove addresses for this account,
or **Reset to the Avanti team**. Save applies to **every receipt for that account**, now and later:
the To / Cc is stored on each contact and the copies on the account. Several people can be on To.

Until anyone sets a role on an account, its receipts copy the donor's linked partner
automatically (above); once roles are set, the popup's choices are the whole answer. The Send
confirmation lists who it goes to and who is copied. On a workplace match the roles apply to the
employee's account; the employer's document still goes to the employer. If there is **no email on
file**, add one on the contact first.

**✓ Verify sends** (admins only) confirms what actually went out. It searches every connected mailbox for an
email from an Avanti address carrying each filed receipt's PDF (by its exact file name). A
receipt someone sent from their own Gmail is found there and marked sent; one marked sent that no
mailbox has is flagged. It takes a minute or two and runs in the background.

It also finds receipts **sent by hand**, the ones someone wrote from their own mailbox (for
example ops@example.org) with their own PDF or none. For a gift still on Ready to send,
it looks for an email from an Avanti address **to that donor**, within 120 days after the gift,
whose subject reads like a receipt or a donation thank-you ("receipt", "acknowledgement", "Thank
you for your…"). A PDF on its own doesn't count: board papers and updates go to donors too. A match moves the gift to **Sent**; hover
its ✓ to see which mailbox, date and subject it found.

It runs only when an admin presses it, so a receipt sent by hand stays on **Ready to send** until then. On the **Sent** tab the
date shows what it found: green **✓** = the email is in a mailbox (hover to see which), amber
**⚠** = marked sent but no connected mailbox has it (worth resending), grey **✓** = not checked
yet. A receipt once found isn't searched again. If a mailbox can't be read, nothing
is marked missing.

**Payment-method line (editable).** The receipt shows how the gift arrived — e.g.
*Wire — Vanguard Charitable*, *Check #1042*, *ACH — <originator>* — derived from the
bank record. Bank memos are messy, so a **✎** next to the receipt action lets you tidy
that line before sending; **Regenerate** to bake your edit into the PDF. Leave it blank
to fall back to the auto-derived line.

## Where receipts are filed

Every AF USA receipt lives in the shared **"Donation Receipts"** drive, under a
`<year>` folder — the same place the team's older manual receipts already sat. (AF
India's 80G receipts have their own folder wired for later.) The CRM knows these
locations from one canonical reference, so a receipt always lands in the right place.

## Existing (manual) receipts are linked too

The older receipts that were made by hand are **back-linked** to their gifts: on the
[Giving](page:view-giving) / Bank Recon views those gifts show a **📄 receipt** with a
receipt number, and each Drive file is renamed to start with its number
(`AFU-2025-0031_2025-…`), so the filename itself records **receipt number → donor →
gift**. A handful that aren't a clean one-to-one match (annual/grant totals, or
platform-batch files where the platform issues the donor's receipt) are deliberately
left unlinked.

## Workplace matches — two documents

A **workplace-match** gift (a company or its DAF matching an employee's donation) issues **two**
documents, because the giving credit and the legal payer are different people:

- **Employer receipt** — to the **employer / DAF that actually paid the match** (the legal payer). It's
  a tax receipt or a DAF acknowledgement, chosen the same way as any other gift.
- **Employee acknowledgement** — a non-deductible thank-you to the **employee** whose gift triggered the
  match, naming the employer and the match amount. It's **not** a tax receipt (the employee didn't pay
  the match; their own gift is receipted separately). Number series `AFU-WMACK-2026-0001`.

On a match row (Receipts view, under **⋯**) there are **two labelled receipt actions — Employer and
Employee** — each with its own Generate / Send / View, tracked independently. The match itself is credited to the employee (so their
giving total is right) and shown as *soft credit* on the employer's account.

## Good to know

- **Receipt numbers** are sequential per year and never repeat, one series per type:
  `AFU-2026-0001` (tax), `AFU-ACK-2026-0001` (Benevity ack), `AFU-DAF-2026-0001` (DAF
  ack), `AFU-FDN-2026-0001` (Foundation confirmation), `AFU-WMACK-2026-0001` (employee
  match acknowledgement). The number is fixed once
  assigned, and new ones continue past the back-filled historical numbers.
- The PDF is stored in Drive (`donations.receipt_link`) as AF's archive; the donor gets
  it as an email attachment.
- Sending uses the `crm@avantifellowsusa.org` mailbox's own authorization, so it works
  any time — it doesn't depend on a specific person being signed in.
- Donors can also see all their giving and re-download every receipt themselves on their
  [giving page](page:donor-giving-page) — the link is baked into every receipt email.
