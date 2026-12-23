# Search email for receipts, cheques and grant documents

Some paperwork reaches us only by email. These searches find it and file it. **None of them runs by
itself:** an admin presses Run.

## How to run one

1. Open **Bank Recon** and press **⟳ Pull latest**, then **Search email…**.
2. Press **Run** next to the one you need. You can close the box and come back.
3. The line under it says when it last ran and what it found.

One search runs at a time. The cheque search takes several minutes.

## The searches

| Search | What it looks for | Whose mail |
|---|---|---|
| **India 80G receipts** | PDFs on emails from our own domain with "80G" in the subject | The one mailbox copied on every receipt |
| **US cheque scans** | Attachments on threads with Numera or the MyStartupCFO virtual office | Every connected mailbox, because scans reach different people |
| **Fidelity grant reports** | Fidelity Charitable's "Grant Details Report", one per run | The AF USA mailbox |
| **Weekly US donation report** | The accountant's "Donation receipt report" | The mailboxes it is sent to |
| **Grant documents** | Attachments to or from a donor whose grant is missing its agreement, proposal, budget or reports | Every connected mailbox |

**✓ Verify sends** on the Receipts view is separate: any editor can press it, and it reads only the mailbox
the CRM sends receipts from.

## What to expect

- **Until someone runs a search, that paperwork isn't in the CRM.** A Fidelity credit waits under *Gifts
  missing*, and a new cheque scan isn't in Drive.
- **A long gap is fine.** Cheques, Fidelity reports and grant documents are searched back to the last run that worked.
- **Failed** names the mailbox it couldn't read. What it found in the others is kept.

## Still automatic

Bank, Stripe, Razorpay and Chariot money, reading cheque scans and receipts already in Drive, and the
nightly read of donor emails for [Activity](page:how-link-email).
