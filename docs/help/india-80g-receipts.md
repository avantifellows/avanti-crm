# AF India 80G receipts

Every gift to AF India that has an 80G receipt now shows in the CRM, including gifts paid by bank transfer, which the CRM could not see before.

## Why

AF India has no bank feed into the CRM. Razorpay gifts arrive by themselves, but a gift paid by NEFT, RTGS, IMPS or cheque did not, until the audited financials came in a year later. In FY27 that hid donors: two individuals had 80G receipts issued and filed, but no grant and no gift in the CRM, so they were left off the donor list and missed the Diwali thank-you.

An 80G receipt is issued only once the money is in the bank, so it is the record we use.

## How receipts come in

The CRM collects AF India 80G receipts from two places:

- the receipts equant send by email (the "80G Receipts FY …" thread, which the CRM owner is copied on). These are read only when an admin runs [the search](page:search-email-paperwork), and
- any receipt PDF filed on the Fundraising or Finance shared drive. These are read four times a day.

The two are combined by receipt number (AF027/26-27 and so on), so a receipt in both places counts once. Then, for each receipt:

- **Razorpay gifts** (receipts numbered AF-RP…) are already in the CRM from Razorpay. The receipt number and link are added to that gift. No second gift is created.
- **Every other receipt** becomes a gift on the **80G Receipts** tab of Bank Recon (AF India), on the donor's account. The donor is matched by name: an account with exactly that name first, then the remembered aliases and contacts, then a careful company-name match ("Example Analytics Analytics Limited" → Example Analytics). A receipt it can't place is still added, with no account, for someone to tag.
- **The PDF is filed** in the Finance drive, under **05. 80G Receipts › FY 2026-27**, as "AF027 2026-27.pdf", unless it's already there. A receipt not yet matched to a donor goes in that year's **Unmatched** folder instead, and is moved up once someone tags it. Copies kept in donor folders are left where they are.

Only the receipt number, dates, donor name, amount, payment mode and purpose are read. The PAN and address on the receipt are never copied into the CRM.

## Where you can open a receipt

- **On the account page.** In the Giving box, every AF India gift with a filed receipt has an **80G ↗** link in the Donations table. It opens the PDF in a new tab through the CRM, so you don't need access to the Finance drive. See [The account page](page:view-account-detail).
- **On the donor's Giving page.** Click **🔗 Giving page** on the account. The donor sees their AF India gifts, a total in rupees and a **Download** link for each 80G receipt, under AF India branding. Share that link with the donor if they ask for their receipts. See [The donor giving page](page:donor-giving-page).

Either way the PDF streams from the Finance drive; it is never made public, and a Giving page link can only download that donor's own receipts.

## What you need to do

- **Tag a receipt with no account.** On Bank Recon, choose AF India. The **No donor yet** card counts every AF India gift with no donor, receipts and Razorpay gifts alike; click it for the list. Tag each gift to the right account and tick "remember this name", so that donor's later receipts match on their own. This is how a receipt in a spouse's or a company's name ends up on the right donor.
- **Add the grant.** If a receipted donor has no grant for that year, add one (see [Grant codes](page:grant-codes)). The nightly report lists these.

## Things to know

- It covers FY 2026-27 onwards. Earlier years come from the audited financials, one row per donor per year, shown on the account page as **Year total (audited accounts)**. When those are loaded for a year that already has receipts, that account's receipted year is skipped, so nothing is counted twice.
- A receipt counts as money received. A grant is still the commitment. See [Received vs committed](page:received-vs-committed).
