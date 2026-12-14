# Fundraiser pages

A **fundraiser page** is a public page for one fundraiser: someone's birthday, a run, an office
drive, an alumni chapter. Each page has its **own goal**, an optional **match**, and live
**raised** and **matched** totals. Gifts go to Avanti Fellows, never to the organiser, and
arrive in the CRM like any other online gift.

Open them from **Fundraisers** in the left rail.

## Where the pages live

- The page for a fundraiser: `https://crm.avantifellows.org/give/f/<address>`. The address is
  made from the title (for example `/give/f/ananyas-30th-birthday`).
- Anyone can propose a page at `https://crm.avantifellows.org/give/start`. They sign in with Google
  first (any Google account; we see only their name and email), and that email is where we write to
  them about the page. Signing in there never opens the CRM.
- **General donate pages** in the same design: `https://crm.avantifellows.org/give/home/india` (₹) and
  `/give/home/usa` ($). Each has the give form, the Avanti story and a **Start a fundraiser** button,
  but no totals or match: a gift there is an ordinary gift to the charity. The older `/give` and
  `/give/india` pages stay as they were (`/give`, in $, also takes monthly gifts).
- They are not on avantifellows.org or avantifellowsusa.org yet. Share the link directly.

## One charity per fundraiser

Each fundraiser is for **one** charity, picked when it is created (it can't change once the page has gifts):

- **Avanti Fellows (India)** in rupees: Razorpay (UPI, cards, netbanking), an 80G receipt, and the
  donor's PAN and address. The page carries the AF India logo and links to avantifellows.org.
- **Avanti Fellows USA** in dollars: Stripe (US bank account, card, Apple Pay) and a 501(c)(3) receipt.
  The page carries the AF USA logo and links to avantifellowsusa.org.

**India pages are for Indian citizens only.** The form's first question is "I am an Indian citizen" or
"I am not an Indian citizen". FCRA goes by citizenship, not where someone lives: an Indian passport holder
living abroad may give from their own savings, but an OCI or PIO card holder is a foreigner. Choosing "not
an Indian citizen" hides the form and points the donor to **Avanti Fellows USA's donate page**; a gift made
there does not count toward the fundraiser.

The wording is careful on purpose (check any change with whoever handles FCRA): Avanti Fellows USA is
described as **a separate US nonprofit that decides for itself how its funds are used**, never as a channel
for gifts to Avanti Fellows (India), and nothing says a gift there "supports the same students". AF USA
gifts never count toward an India fundraiser. US pages say AF USA *supports* education in India and has full
discretion and control over its grants; the programmes themselves are Avanti Fellows'.

The give form sits right under the totals, with the tax details for that charity below it.

## Setting the match

The match is set per currency on the fundraiser's page in the CRM:

- **Matching donor**: the name shown on the page ("matched 1:1 by …"). Needed whenever there is a match.
- **Matching donor's account** (optional): their account id (ACC-…). Set it when the matching donor
  pays the match by giving on the page themselves. Their own gifts there then **pay the match**: they
  are not counted as raised, not matched again, and not listed as supporters. The CRM's totals card
  shows how much of the match they have paid, and the gift list marks those gifts **Pays the match**.
  Without it, a matcher's gift on the page is counted twice: once as a gift and again as the match.
- **Match ratio**, picked from a list: **No match**, **1:2** (half of each gift), **1:1** (each gift
  doubled), **2:1** (tripled) or **3:1** (×4).
- **Total match cap**: the most the matching donor will give. Blank = no cap.
- **Per-gift cap**: each gift is matched only up to this amount. Blank = no cap. It can't be more than the total cap.

The form checks what you enter and says what to fix: a goal is required, amounts are whole numbers, the
last day to give can't be in the past, and a match needs a donor name.

## The Avanti story under every page

Below the organiser's own story, every page shows the Avanti story. It opens with **What your gift
supports** and one line on what a gift pays for ("₹1,15,000 supports one low-income student… through a year of
Avanti's residential coaching"; $1,300 on US pages; its first amount is shown bold), then what a graduate goes on
to earn, with links to the two public papers the figures come from ("What an Avanti graduate earns" and
"Non-Linear Returns" on docs.avantifellows.org). Then a student (Kajal, for now), the odds she faced,
what our Centre of Excellence did, where she ended up, our results and reach, taken from the master deck
(seats won since 2013, the 2026 placement rate, our centres and students this year), and links to her film,
our deck PDF, the annual report and our financials.

It is edited in one place, **Fundraisers › Page content** (admins and the fundraising team), separately
for India pages and US pages. Every heading, paragraph, number, source line and link is a field:

- leave a field alone and it keeps the default;
- **Use default** puts an edited field back;
- clear a field to hide that piece; clear a heading to hide its whole section.

The three photos and the **deck PDF** are uploaded on the same screen. Keep the deck under about 6 MB so it
opens quickly on a phone; the "Download our deck" link only shows once a deck is uploaded. Changes show on
every live page straight away. To leave the story off one fundraiser, untick **Show the Avanti story** on it.

## Photo and last day to give

- **Photo:** add one when creating the page (also on `/give/start`). It is shown at the top of the page,
  resized, with the phone's location data removed. It stays private until the page is approved.
- **Last day to give:** the page says when gifts close and stops taking them after that day ends
  (India time). The page and its totals stay up.

Matched = the gifts on the page (each counted up to the per-gift cap) × the ratio, up to the
total cap. It is worked out every time the page loads, so a refund lowers it straight away. Gifts
from the matching donor's own account (when it is set) are the match being paid, so they are left
out of both raised and matched.

## Emails to the organiser

When a page has an organiser email, the organiser hears about gifts as they come in:

- **One email per gift**, as soon as it is paid: who gave, how much, what the match adds, and the
  page's running total. It is their copy of the gift. They never see the donor's email, phone, PAN
  or address, and they are not copied on AF India's 80G receipts, which the accountants issue later
  and which carry the donor's PAN.
- **An evening summary** (about 6:30 pm India time) on days with new gifts: the day's gifts and where
  the page stands.

The give form tells donors "*Organiser* is told your name and the amount, so they can thank you."
Both emails are sent from the mailbox of whoever approved the page, and replies go to them. A page
with no organiser email sends nothing; add one on the fundraiser to switch the emails on.

## Gift amounts and monthly giving

The give form shows a row of amount buttons (one row for up to four, rows of three beyond that),
with a small **Other amount** link under them for any amount. The second button is picked when the
form opens. Choosing Monthly swaps in the monthly buttons and the Give button reads "Give $100 a month".

- **Each fundraiser** can set its own buttons under **Gift amounts** on its CRM page: one-time
  amounts and monthly amounts, separated by commas (for example `1000, 2500, 5000`). Write each
  amount without commas inside it: `2,500` is read as 2 and 500. Up to six amounts, each within
  what the form takes (₹100 to ₹5,00,000 one-time and ₹1,00,000 a month; $5 to $25,000).
- **Left blank**, a page uses its charity's amounts, set on **Fundraisers › Page content** under
  *Gift amounts*. Those are also the buttons on the general donate pages (`/give/home/india`,
  `/give/home/usa`).
- **Offer monthly giving** (ticked on new pages) adds a **Once / Monthly** switch to the form,
  each with its own buttons. A monthly gift is a Razorpay subscription (₹) or a Stripe subscription
  ($) and comes in every month until the donor stops it. On Page content, leaving the monthly
  amounts blank turns Monthly off on that charity's donate page. **₹ pages show no Monthly switch
  for now (7 Dec 2026)**, even when ticked: Razorpay hasn't turned on Subscriptions for our account
  yet. $ pages are unaffected.

Pages made before 5 Dec 2026 take one-time gifts until someone ticks **Offer monthly giving**.

## Which gifts count

Only **gifts made on that page**. A monthly gift counts every month as its payment arrives, up to the
page's last day to give; later months still reach Avanti but no longer add to the page or its match.
The organiser is emailed for the first month only, and the supporters list shows a monthly giver once,
as "₹1,000 a month". A refund, a failed bank transfer, or a US bank
transfer still clearing (about four business days) does not count. Gifts made on `/give` or
`/give/india`, or by bank transfer, are not counted toward a page.

The gifts are ordinary donations in the CRM, on the donor's Individual account. The CRM page of
a fundraiser lists them under **Gifts on this page**.

## Supporters list

Givers can leave a message (optional, up to 250 characters). The organiser always sees it in their gift
email; the page shows it under the giver's first name only when they ticked "Show my first name".

If **List supporters on the page** is ticked, the page shows recent supporters: **first name
and amount only**, and only for donors who ticked "Show my first name and amount on this page"
when they gave.

On a ₹ page the name field asks for the giver's **full name, as on their PAN** (the 80G receipt is
in that name), and an optional **Giving for your child or someone else?** field takes the name of
whom the gift is for. When it is filled in, the supporters list shows that person's first name
instead of the giver's, the organiser's email says "Priya Sharma (for Ravi)", and the CRM's gift
list shows "for …" beside the donor.

## Reviewing a page

1. A page proposed on `/give/start`, or made with **New fundraiser**, starts as **Waiting for
   review**. Its public link shows "This fundraiser isn't open yet".
   **Preview page ↗** on its CRM page opens it as it will look once live, with a "Preview" banner
   and the Give button switched off. The preview link has a secret key in it: anyone you send it to
   can see the page, so you can share it with the organiser to check. Once the page is approved, the
   button goes back to **Open public page ↗**.
2. **Admins and the fundraising team** (editors in Fundraising) approve pages; anyone can propose
   one. Open it from the **Waiting for review** tab. Check the title, story and goal, and set the match if there is one.
3. **Approve and publish** puts it live. **Reject** hides it.
4. **Close** stops it taking gifts; the page stays up with its totals. **Reopen** puts it back.

Once a page is approved, only admins and the fundraising team can edit it or change its status.

**Approving emails the organiser** their page's link, from your own mailbox (the one you authorised for
Gmail in the CRM). If your mailbox can't send, the approval still goes through and the CRM tells you to send
the link by hand.
