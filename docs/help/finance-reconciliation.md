# Reconciliation & where financial data lives

How money is modelled in the CRM, and where the source records live.

## Where the data is
- **Bank statements** (Chase acct …2194, BoA): stored locally and mirrored to Google Cloud Storage
  (`gs://avantifellows-avanti-crm/bank_statements/…`) so they're never lost. Chase PDFs are ingested by
  `chase_pdf_import`; recent activity comes in via **Import transactions** or the Stripe bank feed.
- **QuickBooks general ledger** (the accountant's books, 2021→): `qb/gl`, mirrored to GCS `qb/`.
- **Accounts' donor tracker** ("Chase Bank Credits" sheet): a manual cross-check, **not authoritative** —
  when it disagrees with the bank/QBO, trust the bank and QBO.

## How money is modelled
- **Aggregator deposits** (Benevity, Stripe payouts, Fidelity DAF, Chariot, GiveFreely/Merlin, Bonterra): the bank
  shows one lump (a **Bank-Deposit** parent, excluded from giving); the individual gifts are its **children**.
  The children are the donations. A deposit with no children is **un-split** (money not yet attributed).
- **Give Freely payouts** (bank descriptor *Our Change Foundation*) have one donor: the account set in the private
  config as `givefreely_account_id`, or **Give Freely** when none is set. They are credited to it on arrival.
- **Fees:** each deposit gets one auto adjustment so gross gifts net to the amount that actually landed.
- **Two dates:** the *gift* date (when the donor gave) vs the *credit* date (when it hit the bank). Both show
  in Bank Recon — the gift sits under its deposit.
- **Tag types:** donations are *Individual / Workplace-Match / Institution*. *Bank-Deposit, Reimbursement,
  Reconciliation, Revenue, Platform-Payout* are non-donations, kept off the giving totals.
- **Anonymous donors:** aggregated platform gifts with no per-donor detail are tagged to **Anonymous (AF USA)**.
- **DAF gifts:** credited to the individual donor even though the bank shows the sponsoring fund — that name
  difference is expected, not an error.

## Common questions
- *"Is a donation missing?"* — check the bank statement and QBO before the tracker; the tracker has had
  phantom/duplicate rows.
- *"Why isn't this in giving totals?"* — it's probably tagged Bank-Deposit or Platform-Payout (a non-donation),
  or it's an un-split aggregator deposit.
- *"Where's the statement?"* — local statement folder + GCS `bank_statements/`.

The full engineering reference is the internal FINANCE-DATA-MAP doc (kept outside this repo).
