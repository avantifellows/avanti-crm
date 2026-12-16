# Bank Recon

Match money that actually landed in the bank to the donor who sent it. Until a credit is tagged,
the CRM doesn't know whose gift it is.

![The Bank Recon view](img/bank-recon.png)

## What it's for

Every deposit — Chase, BoA, ICICI, Kotak, and platform credits — in one place. Untagged credits
need a human to say *which account this is*. Once tagged, the gift counts toward that donor's
giving-to-date and shows on their account.

## Organised around the work

Four cards sit at the top of **every** Bank Recon view and are the main way round. Each opens
its worklist:

- **No donor yet** — bank credits with no donor: untagged credits, and platform payouts with no
  gifts under them yet.
- **Doesn't add up** — platform payouts whose gifts don't add up to the deposit.
- **On its way** — money not in the bank yet: a cheque scanned before it was deposited, a bank
  transfer still clearing, or a credit Chase itself still shows as **pending** ("Pending at Chase").
  A Chase-pending credit comes into the CRM, ready to tag, on the first pull after it posts; until
  then it's listed here so the bank never shows money the CRM seems to have missed.
- **Receipts to send** (AF USA) — gifts whose receipt hasn't been emailed. See
  [Donor receipts](page:receipts).

Beside them, three grey boxes open the full tables to look things up in, each with its count and
dollar total:

- **Bank credits** (AF USA): one row per Chase credit, with the gifts it holds underneath. Click a row to see
  its gifts and how they add up. It opens on **Needs you** (the first three cards together);
  **All** shows every credit.
- **All transactions**: one row per gift, wherever the CRM learned about it. Pick a platform from
  the dropdown; each gift links to the deposit it landed in. Payments out of the bank (payroll,
  fees) show as **Money out**. A gift tagged by mistake (a reimbursement, a refund) has **Not a gift**
  beside its donor; see [Donor receipts](page:receipts).
- **Receipts sent** (AF USA): receipts already emailed, with whether each was found in our
  mailboxes.

Lists show 50 rows, then **Show more**. Hover any status to see what it means.

## The words, the same on every view

| Status | Means |
|---|---|
| **No donor yet** | No donor tagged yet → + Tag account |
| **Gifts missing** | A platform payout with no gifts under it yet → import the platform's file, or tag it |
| **Doesn't add up** | A payout whose gifts don't add up to the deposit, even after fees (more than $50 or 5% apart). Platform fees are booked automatically, so what's left here is a gift on the wrong deposit or one missing |
| **Half matched** | A gift whose donor is known but isn't linked to its deposit yet, or the other way round |
| **On its way** | Not in the bank yet; counted, and receipted, once it lands |
| **Matched** | Donor known and linked to its deposit; for a payout, its gifts add up |
| **Direct gift** | A wire, cheque or Zelle from a named donor: the credit is the gift |
| **Not a gift** | A transfer, refund or revenue, listed so every credit is accounted for |
| **Money out** | A payment out of the bank |

## How to use it

1. Click **No donor yet**. It shows a **+ Tag account** button.
   Use the search to filter by donor, bank reference or amount.
2. Click **+ Tag account**, search for the account, and select it.
3. The credit is now attributed.

## Pulling the latest money

New money arrives on its own every six hours. To pull it now, admins open **⟳ Pull latest** at
the top of Bank Recon and pick **Bank, Stripe, Razorpay, Fidelity & Chariot**. It runs the same steps as the six-hourly run, in
order: the latest Chase credits from the bank feed, Razorpay payments (AF India), Stripe gifts
(AF USA, including bank transfers still clearing), Fidelity grant reports, Chariot DAF gifts, then reconcile, which links gifts to
their bank deposits. A message says how many new transactions each source brought in. If one source fails
(say, a Razorpay key has expired), the others still run and the message names the one that failed.

The same menu has **Import a file…** (Chase CSV or PDF, Benevity, Fidelity, Bonterra, Give
Freely) and **Cheque scans**, which reads newly scanned cheques and matches them to gifts.

**Fidelity grants come in by themselves.** For every batch of donor-advised-fund grants, Fidelity
Charitable emails a Grant Details Report to owner@example.org. The email is encrypted, so the
CRM opens it the way you would: it asks Microsoft for a one-time passcode, reads the passcode from the
same inbox, and downloads the report. Each grant becomes a gift under the Fidelity credit it paid, as a
DAF gift that gets an acknowledgement rather than a tax receipt. You'll see a "Your one-time passcode
to view the message" email in that inbox each time a new report is read; that's the CRM, not someone
else. A grant you already uploaded by hand isn't added twice. If you already tagged the Fidelity credit to
the donor with + Tag account, the grant takes over from your tag: it becomes the gift under the
credit, with your donor and any receipt you already made. If your tag names someone else, the credit
is left as you tagged it. If a report can't be opened, ⟳ Pull latest
names it and **Import a file…** still takes the CSV. It reads one new report at a time; if two arrived
together, the message says one more is waiting, and the next pull (or the next six-hourly run) takes it.

Some donors ask Fidelity not to share their name. Those gifts sit under *Anonymous (AF USA)*. If Fidelity
shares the fund's name, the gift's notes say "Donor name withheld; fund: …": if you know whose fund it
is, tag the gift to them.

An employer match sometimes arrives as its own bank credit that names nobody (Fidelity's Giving
Marketplace does this). Tag the credit to the employee as **Workplace-Match**, with the employer's name; it
stays a gift on their page and is not treated as a bundle of other gifts.

**Chariot gifts come in by themselves.** Chariot collects donor-advised-fund grants (Daffy and other
DAF sponsors) and some workplace giving for AF USA. The money waits in AF USA's Chariot account
until someone moves it to Chase, and one transfer can carry several gifts, so the Chase credit names
no donor. The CRM asks Chariot for each gift once the money has reached Chariot: the donor, their
fund, the DAF sponsor and the amount. Each becomes a gift on the **Chariot** tab, with its own
donor account, and gets a DAF acknowledgement rather than a tax receipt. A gift Chariot still shows as
incoming waits until it arrives. A gift Chariot marks as paid some other way (a cheque straight to
Chase, say) is left out, because the bank already brought that money in. When the transfer reaches
Chase, the reconcile puts the gifts under it: whole Chariot deposits, oldest first, that add up to
the credit to the cent. If they don't add up, the credit shows as missing its gifts instead of a
wrong match. Don't tag a Chariot credit to a donor with + Tag account; the gifts arrive on their own.
If Chariot cancels a gift the CRM already counts, ⟳ Pull latest says so until you tag that gift
Reimbursement.

**Benevity statements.** Upload each Benevity report as downloaded. Every gift on it names the
bank payment that paid it, so the CRM puts each gift under that exact deposit, even when one
statement is paid in several payments. If a statement lists a gift that's already in the CRM from
another statement, it isn't added twice: the import result names the gifts it skipped. The file
you upload is kept as sent.

**Every Chase credit is listed** — nothing is hidden. A credit with no tag yet shows as
**No donor yet** (action: + Tag account). Credits explicitly tagged as non-donations
(Reconciliation, Reimbursement, Revenue, internal CD transfers) show with a grey
**Not a gift** status so the line is still accounted for — there's nothing to tag, but you
can re-tag one from **All transactions** if it turns out to be a real gift.

## Pending checks (not yet deposited)

When the outsourced-finance team scans a **check** into the Virtual Office before it clears the
bank, the CRM reads it and shows it under **On its way**. A pending row is a real, taggable transaction — you
can **attribute it to a donor now**, before the money lands, so nothing waits on the bank.

- Pending checks **don't count** toward giving totals and **can't be receipted** yet (the money
  isn't in the bank). Both happen automatically once it's deposited.
- When the matching bank deposit arrives, the CRM **moves your tag onto the deposited gift and
  removes the pending row** — so the gift is counted **once**, never twice. No action needed.

## Bank transfers still clearing (Stripe)

A donor who gives through Donorbox (or any Stripe form) **from a US bank account** pays by ACH, which
takes about **4 business days** to clear. The gift appears on the **Stripe** tab as soon as the donor
pays, with the **pending** status, so you can see it and tag it to the donor straight away. The CRM
checks Stripe every six hours, or straight away with **⟳ Pull latest → Bank, Stripe, Razorpay, Fidelity & Chariot**.

- Like a pending check, it **doesn't count** toward giving totals and **can't be receipted** yet, and
  it isn't on the donor's own page.
- When the transfer clears, the **same row** becomes an ordinary gift, with your tag kept. Then it
  counts and can be receipted as usual.
- If the bank debit **fails** (insufficient funds, a closed account), the row stays as a record,
  tagged **Not a donation**, and never counts. Follow up with the donor.

## Receipts

The **Receipt** column on the deposits view shows, for each credit, whether the donor's tax
receipt is on file:

- **📄 receipt** — a link to the AF-issued donor receipt in Drive (bank wires/checks, where AF
  issues the receipt itself). Click to open it.
- **platform** — the gift came through Stripe / Benevity / Fidelity / a DAF, which issue the
  donor receipt themselves, so AF doesn't file one. Not a gap.
- **⚠ missing** — a bank gift with **no receipt filed yet**. A real gap: AF still owes this donor
  a receipt (or it hasn't been filed in Drive).

Receipts are matched to gifts on **amount + donor + date**. The link points at the Drive file by
its ID, so renaming never breaks it. Filed receipts follow the standard name
`YYYY-MM-DD_<donor>_$<amount>` so the match stays reliable as new receipts are added.

## Splits & adjustments

- **Split** a single deposit across multiple accounts (e.g. a pooled transfer covering two
  donors).
- Record a **fee adjustment** on a deposit (platform/processing fees) so the net matches.

## When to use it

- Whenever the bank shows new credits — tag them promptly so giving figures stay current.
- If a donor's giving-to-date looks wrong, their latest deposit is probably sitting untagged here.

## Watch out

- Tag to the **right entity's** account — a USD platform credit belongs to the AF USA donor, not a
  same-named India account.
- Don't guess: match on the bank reference / amount / date before tagging.

## Tip

There's a step-by-step **Guided tour** — "Tag a Chase bank credit" — in the Learn index.

## Related

- [Accounts](page:view-accounts) — where tagged giving appears.
