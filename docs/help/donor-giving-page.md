# The donor giving page

A **public, no-login page** a donor can open to see **their own giving**, to AF USA, to AF India
or both, and **download their receipts** anytime. It's the same link embedded in every AF USA
receipt email.

## How to open it

On the [account page](page:view-account-detail), click **🔗 Giving page** in the header.
It opens the donor's giving page in a new tab. The button shows on **every account, for every
user** — no editor rights needed to open one.

The link is also baked into the receipt emails and PDFs the CRM sends ("View all your giving &
download your receipts anytime"), so donors reach it without you sending anything.

## What the donor sees

- A branded page with their **name** and **total giving**, carrying the branding of the
  organisation they gave to: **Avanti Fellows USA** (501(c)(3), EIN) or **Avanti Fellows (India)**
  (registered under Sections 12A and 80G).
- Each gift: date, amount, and — where a receipt has been filed — a **download** link for the
  receipt / acknowledgement / confirmation PDF. For an AF India gift that is its **80G receipt**,
  and the method line names the receipt number ("NEFT · 80G receipt AF027/26-27").
- **Employer matches** sit directly under the gift they matched ("↳ Matched by Google"), and the
  total notes how much of it was matched.
- **Money on its way** — a cheque not yet deposited or a bank transfer still clearing — shows at
  the top as **Processing**. It is left out of the total and has no receipt until it reaches the
  bank, then becomes an ordinary gift.
- No login, read-only. They can only ever see **their own** account (the link is keyed to a
  random token, never the account id).

## AF USA and AF India

- **AF India donors** get the same page: their AF India gifts (80G receipts and Razorpay gifts),
  a total in rupees (₹1,52,500), a download for every gift whose 80G receipt has been filed, and
  the AF India footer instead of the US 501(c)(3) / EIN line. See
  [AF India 80G receipts](page:india-80g-receipts) for how those receipts get into the CRM.
- **A donor who gave to both** sees one page with two sections, **Avanti Fellows USA** first and
  **Avanti Fellows (India)** second, each with its own total in its own currency. The two are
  never added together: they are different organisations with separate receipts, and a dollar
  and a rupee total can't be summed honestly. The footer carries both registration lines.
- **An account with no gifts yet** shows an empty page for the organisation its grants belong to.
- Click **🔗 Giving page** on any account, US or India, to open it. The CRM does not email the
  link to AF India donors on its own (equant send India's receipts); share it yourself if useful.

## The link is private + revocable

- The URL is `…/donor/<token>` where `<token>` is a long random string — **not** the account id,
  so the link can't be guessed from an account.
- To **revoke** a link that was shared in error (or regenerate a fresh one), an editor uses
  **Regenerate** — the old link stops working (404) and a new token is minted.
- The page is rate-limited and served with no-store caching.

## Watch out

- If an AF USA gift shows on the page **without** a receipt download, the receipt hasn't been generated
  yet — generate it from [Bank Recon](page:view-bank-recon) (see [Donor receipts](page:receipts)).
- Only **received** AF USA and AF India donations appear — money not yet in the bank (undeposited
  checks, bank transfers still clearing) and non-donation rows are excluded.
- An AF India gift with no download has no 80G receipt filed yet. The nightly receipts job picks it
  up once equant issue it.
- The PAN and address printed on an 80G receipt are inside the PDF only. The page itself never
  shows them, and the CRM never copies them out.

## Related

- [Donor receipts](page:receipts) · [The account page](page:view-account-detail) ·
  [Bank Recon](page:view-bank-recon)
