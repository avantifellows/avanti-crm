# Virtual Office: auto-filed checks & documents

AF USA's outsourced virtual office (**Numera**, any `numerafinance.com` address; it was **MyStartupCFO** until
October 2026, and that virtual-office address still counts) emails scanned donor
**checks** and supporting **documents** (grant letters, payout notices, W-9s, donor
guidelines) to the AF USA leads. Those attachments used to live only in people's inboxes.
Now an admin presses **Run** next to **US cheque scans** ([Search email](page:search-email-paperwork)), and
every one is filed into a single shared Drive folder. My Tax Filer's mail is no longer searched (December 2026);
what it sent before is already filed.

## Where things land

In the AF USA shared drive, folder **"11 - Virtual Office"**:

- **Checks/** — the scanned or photographed checks.
- **Documents/** — letters, payout summaries, forms, guidelines — anything that isn't a check.
- **virtual_office_attachments.csv** — an index of everything filed. One row per file, with:
  the file name, which folder it's in, the email date, who sent it, the subject, a **link that
  opens the original email thread**, the **Drive link** to the file, and the **full email body**.

File names are cleaned up and start with the date, e.g.
`2026-04-17 - Avanti Fellows USA SVCF Check #199372 amount $ 18,000.00.pdf`.

## How it decides Check vs Document

The file name usually settles it — a name with
"check" or "cheque" goes to **Checks/**, and names mentioning a letter, payout summary, W-9,
form, guideline, receipt, or notice go to **Documents/**. When a file has an unhelpful name
(like `noname` or `scan`), it peeks inside the PDF: an image-only scan with no real text is
treated as a check; a text-heavy page is treated as a document. The CSV records **how** each
file was classified (`Classified by`: filename / content / override), so you can spot-check the
rare guess and move a file if it landed in the wrong folder.

## It never duplicates

Each filed attachment carries a fingerprint (a content hash) saved on the Drive file. Every
run reads those fingerprints, and skips any attachment it has already filed — even if
the same check shows up in five different people's inboxes, or the job runs again. So re-running
is always safe: nothing already there is copied again.

It also skips junk that isn't a real attachment — like the sender's email-footer logo.

## What it reads

It sweeps **every inbox that's been [connected to the CRM](page:how-link-email)** for mail to or
from those senders (both directions, so replies that carry attachments are caught too). It
reads mail only; the only thing it writes is that one Drive folder — no CRM record is touched.
It runs only when an admin presses it.

**If it can't read a mailbox, it says so.** A mailbox it couldn't read (say, an expired Gmail
sign-in) used to be skipped without a word, and no new cheque was filed after 24 October 2026
without anything flagging it. Now the
run shows as **Failed** with the mailbox's name, while what it found in the others is kept. The fix is to sign in to the
CRM again with the mailbox named in the error.

It also rides out a dropped connection to Google: it retries, and a file that still fails is
reported while the rest are filed. A scan that was filed but left out of the index by an
interrupted run is added to the index on the next run, so it still gets read.

## Enriching receipts from these checks

A Chase *"REMOTE ONLINE DEPOSIT"* doesn't say who a mailed check was from — that detail is
only on the scanned check. So the CRM can read the Checks archive and put the detail on the
gift and its [receipt](page:receipts):

- For each check scan it reads (with AI, once) the **payer/fund**, the **DAF recommender**
  named in a cover letter, the amount, and the **check number**, then **matches** it to a gift
  by amount + date.
- It sets the gift's payment-method line to *"Check #&lt;no&gt; — &lt;payer&gt;"* (e.g.
  *"Check #1918947 — Vanguard Charitable"*) and adds a **📄 check** link on the Bank Recon row
  that opens the scan.

Run it as an admin action (dry-run to review the matches, then apply). It's **idempotent** —
re-run after new checks are filed; matched gifts are skipped, it **never overwrites** a
payment-method line you edited by hand (the **✎** wins), and an unmatchable check is reported,
never guessed onto the wrong donor.
