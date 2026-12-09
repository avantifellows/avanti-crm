# Received, Committed and Outstanding

Three numbers, and they mean different things. The short version:

- **Received** — money that **arrived**. It comes from donations.
- **Committed** — money a grant **promises** for this period. It comes from grants.
- **Outstanding** — Committed minus Received: what is still to come.

They are never added together. Adding them counts the same money twice, because a grant's
amount for a year and a gift that arrives in that year are usually the *same money* at two
different moments — first as a promise, then as cash.

## Which one do I want?

| You want to know | Look at |
|---|---|
| What has this funder actually given us, ever? | **Total received** |
| Has their money for this year landed? | **Received** |
| What did they agree to give this year? | **Committed** |
| How much of it are we still waiting for? | **Outstanding** |

An individual donor normally has **no Committed figure at all** — individuals don't have
grants. That is correct, not missing data: for them, Received is the whole story.

## Why the columns changed

The Contacts list used to show one column called *This year*, which quietly added Received
and Committed together. On an account with both, the figure was too high — for the
AF USA → AF India transfer it showed roughly **$913,739** when $250,000 had actually arrived
against a ₹5,50,90,350 promise.

It went unnoticed for a long time because AF India had no donations recorded at all, so
almost no account had both halves. Now that AF India's receipt history is loaded and India
gifts are being logged, the two halves meet all the time — so they are shown separately.

*This year* is now two columns, **Received** and **Committed**, and the filter formerly
called *Giving to date* is **Received to date** (it always counted donations only).

## Past years versus this year

For a year that is **closed**, Received is the honest answer — it is what the audited
accounts say arrived.

For the year **in progress**, Committed is the better headline (it is what you expect for the
full year), with Received showing how much has landed so far and Outstanding the rest.

A closed year where Received came in **below** Committed is worth a look: that is a shortfall,
money that was promised and never arrived.

## Funds available = Budgeted + Carry forward

A funder sometimes commits more than gets used, and what is left over is real money still in
hand. A grant's money for the year is therefore two figures and one total:

- **Budgeted** — what the funder committed for this year.
- **Carry forward** — unspent money the grant brought in from last year.
- **Funds available** — the two added together. This is the number to plan against, and it is
  what the Giving page's year column, the grant page and the donor page all lead with.

The two halves are stored separately, so you can always see where a total came from — but
they are one total. You never add anything to Funds available.

**Put a carry forward on the grant that is still spending the money, never on the new
agreement that replaced it.** This is the one thing to get right. When a funder's money rolls
onto a fresh grant, the finance schedule shows the leftover against that new grant — but the
old grant is what carries on spending it, and the CRM has usually already recorded that spend
as the old grant's amount for the year. Putting the balance on the new grant then counts the
same rupees twice. The Sample Hardware Foundation was exactly this: ₹1.78 cr showing against the new
FY27–30 grant while the grant actually holding the money showed ₹1.71 cr of the same rupees.

Two follow-ons from that rule:

- **If the year's amount IS the leftover, move it — don't add to it.** A grant with no new
  money coming in this year has no budget: put the whole figure in Carry forward and leave
  Budgeted empty.
- **Reopen a grant that still holds money.** A grant marked Grant Complete / Ended doesn't
  reach any total, so its money disappears from the page. Money left over means the grant has
  not run its course — set it back to Approved.

**Each carry forward belongs to a named year**, the same way each budget does, so it can never
be counted against the wrong one. On the grant page, *Edit all years* opens a grid with a
Budgeted row and a Carry forward row running out to FY32 — which means you can enter next
year's carry before next year arrives, and this year's figure will not follow you into it.

## A note on grants

A grant is the *document* the money comes under — the agreement, the MoU. It is not a record
that money moved. A grant marked complete with nothing received against it means the paperwork
is filed and the cash was never logged, not that nothing was given.
