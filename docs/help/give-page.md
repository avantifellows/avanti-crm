# The public giving pages (/give and /give/india)

A **public page where anyone can give to AF USA**, one-time, monthly or annually, by US bank
account or card. Gifts land in the CRM by themselves: there is nothing to import or type in.

**Where donors see it:** inside the **Donate page on avantifellowsusa.org**, in place of the old
Donorbox form, above wire transfer. Zelle is only a small link at the foot of that page: banks
usually cap a first Zelle payment to a new recipient at about $500. The page is the site's own; only the payment
box comes from the CRM (one script tag). A stand-alone copy,
`https://crm.avantifellows.org/give`, is the fallback and works in emails. Add `?f=month` or
`?f=year` to open it on Monthly or Annual, for example in an email asking for a monthly gift.

## What the donor sees


1. They choose **One-time**, **Monthly** or **Annual** and a preset amount, or type their own
   ($5 to $25,000).
2. **Give** opens **Stripe's** secure payment form right there on the page (Avanti never
   sees card or bank details). Paying from a **US bank account** is listed first, because its fee is 0.8%
   capped at $5, against about 2.2% + 30¢ for a card.
3. They land on a thank-you page. A bank-account payment takes about four business days
   to clear, and the page says so.

Monthly and annual gifts repeat automatically, billed by Stripe. **The donor stops one
themselves** from their [donor page](page:donor-giving-page) (the link in every receipt
email): a **Recurring gifts** section lists what's running, each with **Cancel**. A gift
cancelled in the Stripe or Razorpay dashboard drops off that list too.

Over $25,000, or for a wire with no fee at all, the page asks the donor to email for bank
details.

## How a gift reaches the CRM

- Each gift becomes a **donation** on [Giving](page:view-giving): platform **Stripe**, entity
  **AF USA**, method `Stripe (us_bank_account)` or `Stripe (card)`, with Stripe's fee and the
  net amount. It is attached to the donor's **Individual account**, matched by email, then by
  name, or a new account if they are new.
- Its **Notes** say `giving page: monthly · sub_…` (or one-time / annual), so you can tell
  page gifts and recurring donors apart from Donorbox ones.
- It arrives **within seconds** once Stripe confirms the payment. A bank-account gift shows
  as **on its way** (not yet counted) until it clears about four business days later. The
  six-hourly money run also pulls Stripe, so a gift still arrives if the instant notice was missed.
- A gift from a company or foundation arrives tagged **Individual**. Retag it as usual.
- The [receipt](page:receipts) is the normal AF USA tax receipt, and **it goes out by itself**:
  for a card, seconds after the gift (and after every monthly charge); for a bank transfer, a
  provisional receipt at once and the tax receipt when the money clears. Its method line reads
  "Online (bank transfer)" or "Online (card)".

## The India page: /give/india

The same three choices in **rupees**, for **AF India**, paid by UPI, card or netbanking in
**Razorpay's** payment window, which opens over the page. Monthly and annual gifts are set up as an autopay mandate (UPI Autopay,
card or bank), which the donor approves once.

**Where donors see it:** inside the **Donate page on avantifellows.org**. Stand-alone fallback:
`https://crm.avantifellows.org/give/india` (`?f=month` / `?f=year` work here too).

- **Indian citizens only.** Avanti Fellows is FCRA-registered, so money from a foreign source
  may only go into the FCRA account, and Razorpay pays into the domestic one. The donor must tick
  "I am an Indian citizen, and this gift is from my own Indian funds". Anyone else is pointed
  to the AF USA page.
- **The donor's details:** name, email, **PAN** and **address** are required (mobile is
  optional). Indian tax rules need the PAN and address for the 80G receipt and for the
  Form 10BD report of donations. The name field asks for **your full name, as on your PAN**, since
  that is whose name the 80G receipt carries. A parent giving in a child's name puts the child in
  the optional **Giving for someone?** field: it shows on the provisional receipt ("Given for") and
  in the gift's Notes (`giving page: one-time · given for …`), while the receipt stays in the
  payer's name. Razorpay itself does not tell us the payer's name (card holder names come back
  blank and UPI gives only the UPI ID), so this field is the only way to know.
- **In the CRM** each gift is a donation with platform **Razorpay**, entity **AF India**,
  attached to the donor's Individual account. **Notes** read `giving page: monthly · sub_…`.
- **The PAN and address are stored in the CRM, admins only.** They are kept apart from the
  donation (so they never show in lists, exports or the change log). An admin can read one
  gift's PAN, or list every gift with a PAN for a date range (for 80G receipts and Form 10BD),
  with the `getDonationPan` / `listDonationPans` tools.
- Gifts arrive within seconds of payment. The twice-daily money run's Razorpay pull is the
  backstop, as for Stripe.
- Amounts: ₹100 to ₹5,00,000 one-time, up to ₹1,00,000 a debit for monthly or annual.
  Donors stop a monthly or annual gift from their donor page, as above.
- **₹ monthly and annual are switched off for now (7 Dec 2026).** They run on Razorpay
  Subscriptions, which Razorpay has not yet turned on for our account, so every attempt failed.
  Until it does, the ₹ page, its embedded form, `/give/home/india` and India fundraiser pages offer
  one-time gifts only. The $ pages are unchanged.
